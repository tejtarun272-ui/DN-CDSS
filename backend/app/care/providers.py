"""Places providers behind one interface.

Adding a provider means implementing :class:`CareProvider` and registering it in
``service.py``. Nothing outside this module knows which provider answered.

Both adapters follow the same three rules:

1. translate the coarse :class:`CareSpecialty` into whatever the provider actually
   understands, and say in ``match_reasons`` what was matched;
2. copy fields across only when present - never default a rating to 0, a phone to
   an empty string, or "open" to True;
3. compute distance locally with the haversine formula, so results from different
   providers are directly comparable and independently checkable.
"""

from __future__ import annotations

import abc
from typing import Any

import httpx

from app.care.models import CareFacility, CareSpecialty, haversine_metres
from app.core.logging import get_logger

logger = get_logger(__name__)


class CareProviderError(RuntimeError):
    """The provider could not be reached or returned something unusable."""


class CareProvider(abc.ABC):
    """A source of nearby-facility data."""

    #: Stable identifier reported in the response.
    name: str
    #: Licence attribution the UI must display.
    attribution: str

    @abc.abstractmethod
    async def search(
        self,
        *,
        latitude: float,
        longitude: float,
        radius_m: int,
        specialty: CareSpecialty,
        limit: int,
        timeout_seconds: float,
    ) -> tuple[list[CareFacility], list[str]]:
        """Return ``(facilities, notes)``, sorted by distance.

        ``notes`` carries honest caveats about the result set, e.g. that the
        provider does not publish ratings.
        """


# ---------------------------------------------------------------------------
# OpenStreetMap / Overpass
# ---------------------------------------------------------------------------
#: Overpass tag filters per specialty.
#:
#: OSM has no "diabetology" amenity, so intent is expressed through the tags the
#: community actually uses: `healthcare:speciality` for declared specialities, and
#: `amenity` for facility class. A specialty with no reliable tag falls back to
#: hospitals and clinics *and says so in the notes*, rather than returning nothing
#: or pretending the filter was applied.
_OVERPASS_FILTERS: dict[CareSpecialty, tuple[tuple[str, ...], str | None]] = {
    CareSpecialty.ANY: (
        ('node["amenity"~"^(hospital|clinic|doctors)$"]',
         'way["amenity"~"^(hospital|clinic|doctors)$"]'),
        None,
    ),
    CareSpecialty.HOSPITAL: (
        ('node["amenity"="hospital"]', 'way["amenity"="hospital"]'),
        None,
    ),
    CareSpecialty.EMERGENCY: (
        ('node["emergency"="yes"]["amenity"="hospital"]',
         'way["emergency"="yes"]["amenity"="hospital"]'),
        "Only facilities explicitly tagged as having an emergency department are shown. "
        "A hospital missing that tag may still have one.",
    ),
    CareSpecialty.DIABETOLOGY: (
        ('node["healthcare:speciality"~"diabet",i]', 'way["healthcare:speciality"~"diabet",i]'),
        None,
    ),
    CareSpecialty.ENDOCRINOLOGY: (
        ('node["healthcare:speciality"~"endocrin",i]', 'way["healthcare:speciality"~"endocrin",i]'),
        None,
    ),
    CareSpecialty.NEUROLOGY: (
        ('node["healthcare:speciality"~"neurolog",i]', 'way["healthcare:speciality"~"neurolog",i]'),
        None,
    ),
    CareSpecialty.DIABETIC_FOOT: (
        ('node["healthcare:speciality"~"(diabet|podiat)",i]',
         'way["healthcare:speciality"~"(diabet|podiat)",i]'),
        "OpenStreetMap has no dedicated tag for diabetic foot care, so this matches "
        "facilities tagged for diabetes or podiatry.",
    ),
}


class OpenStreetMapProvider(CareProvider):
    """Overpass API adapter. No API key, no account, no user identifier sent.

    Overpass returns raw OSM elements, so coverage varies by region and many
    facilities carry only a name and location. That is surfaced through ``notes``
    instead of being hidden behind blank fields.
    """

    name = "openstreetmap"
    attribution = "Facility data \u00a9 OpenStreetMap contributors, ODbL"

    def __init__(self, endpoint: str) -> None:
        self._endpoint = endpoint

    def _build_query(
        self, latitude: float, longitude: float, radius_m: int, specialty: CareSpecialty
    ) -> str:
        clauses, _ = _OVERPASS_FILTERS.get(specialty, _OVERPASS_FILTERS[CareSpecialty.ANY])
        around = f"(around:{radius_m},{latitude},{longitude})"
        body = "".join(f"{clause}{around};" for clause in clauses)
        # `out center` gives a representative point for ways (building outlines),
        # so a hospital mapped as a polygon still yields usable coordinates.
        return f"[out:json][timeout:25];({body});out center tags;"

    async def search(
        self,
        *,
        latitude: float,
        longitude: float,
        radius_m: int,
        specialty: CareSpecialty,
        limit: int,
        timeout_seconds: float,
    ) -> tuple[list[CareFacility], list[str]]:
        query = self._build_query(latitude, longitude, radius_m, specialty)
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.post(
                    self._endpoint,
                    content=query.encode("utf-8"),
                    headers={
                        "Content-Type": "text/plain; charset=utf-8",
                        # Overpass asks clients to identify themselves so abuse can
                        # be traced to software rather than to a user.
                        "User-Agent": "DN-CDSS research prototype (care navigation)",
                    },
                )
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as error:
            raise CareProviderError(f"Overpass request failed: {error}") from error
        except ValueError as error:
            raise CareProviderError("Overpass returned a non-JSON response") from error

        notes: list[str] = []
        _, specialty_note = _OVERPASS_FILTERS.get(
            specialty, _OVERPASS_FILTERS[CareSpecialty.ANY]
        )
        if specialty_note:
            notes.append(specialty_note)

        facilities: list[CareFacility] = []
        for element in payload.get("elements") or []:
            facility = self._to_facility(element, latitude, longitude, specialty)
            if facility is not None:
                facilities.append(facility)

        facilities.sort(key=lambda item: item.distance_m)
        facilities = facilities[:limit]

        if facilities and not any(item.phone for item in facilities):
            notes.append(
                "No contact number is published in OpenStreetMap for these facilities."
            )
        notes.append(
            "OpenStreetMap does not publish facility ratings, so none are shown."
        )
        return facilities, notes

    @staticmethod
    def _to_facility(
        element: dict[str, Any],
        origin_lat: float,
        origin_lon: float,
        specialty: CareSpecialty,
    ) -> CareFacility | None:
        tags = element.get("tags") or {}
        name = (tags.get("name") or "").strip()
        if not name:
            # An unnamed point is useless to a patient trying to find a place, and
            # inventing "Unnamed clinic" would be fabrication.
            return None

        # Nodes carry lat/lon directly; ways carry a computed `center`.
        centre = element.get("center") or {}
        latitude = element.get("lat", centre.get("lat"))
        longitude = element.get("lon", centre.get("lon"))
        if latitude is None or longitude is None:
            return None

        address = _osm_address(tags)
        categories = tuple(
            value
            for value in (tags.get("amenity"), tags.get("healthcare"))
            if value
        )
        specialities = tuple(
            part.strip()
            for part in (tags.get("healthcare:speciality") or "").split(";")
            if part.strip()
        )

        reasons: list[str] = []
        if tags.get("amenity"):
            reasons.append(f"Tagged in OpenStreetMap as {tags['amenity']}")
        if specialities:
            reasons.append(f"Listed speciality: {', '.join(specialities)}")
        if specialty is CareSpecialty.EMERGENCY and tags.get("emergency") == "yes":
            reasons.append("Tagged as having an emergency department")

        return CareFacility(
            provider_id=f"{element.get('type', 'node')}/{element.get('id')}",
            name=name,
            latitude=float(latitude),
            longitude=float(longitude),
            distance_m=haversine_metres(origin_lat, origin_lon, float(latitude), float(longitude)),
            categories=categories,
            address=address,
            phone=(tags.get("phone") or tags.get("contact:phone") or None),
            website=(tags.get("website") or tags.get("contact:website") or None),
            # Overpass supplies no rating and no live open/closed state.
            rating=None,
            rating_count=None,
            rating_scale=None,
            is_open_now=None,
            opening_hours=tags.get("opening_hours"),
            specialties=specialities,
            match_reasons=tuple(reasons),
        )


def _osm_address(tags: dict[str, Any]) -> str | None:
    """Assemble an address from OSM ``addr:*`` tags, or return None.

    Returns None rather than a partial fragment like ", Chennai" when the useful
    components are missing.
    """
    parts = [
        " ".join(
            piece
            for piece in (tags.get("addr:housenumber"), tags.get("addr:street"))
            if piece
        ),
        tags.get("addr:suburb"),
        tags.get("addr:city"),
        tags.get("addr:state"),
        tags.get("addr:postcode"),
    ]
    joined = ", ".join(part for part in parts if part and part.strip())
    return joined or None


# ---------------------------------------------------------------------------
# Google Places
# ---------------------------------------------------------------------------
#: Text query per specialty. Places has no speciality filter, so intent is
#: expressed through the search text alongside the `type` restriction.
_GOOGLE_QUERIES: dict[CareSpecialty, str] = {
    CareSpecialty.ANY: "diabetes care",
    CareSpecialty.DIABETOLOGY: "diabetology clinic",
    CareSpecialty.ENDOCRINOLOGY: "endocrinologist",
    CareSpecialty.NEUROLOGY: "neurologist",
    CareSpecialty.DIABETIC_FOOT: "diabetic foot clinic podiatrist",
    CareSpecialty.HOSPITAL: "hospital",
    CareSpecialty.EMERGENCY: "emergency hospital",
}


class GooglePlacesProvider(CareProvider):
    """Google Places (Nearby/Text Search) adapter.

    Used only when a key is configured. Richer than OSM - ratings and live opening
    state - but billed, so it is opt-in rather than the default.
    """

    name = "google_places"
    attribution = "Facility data from Google Places"
    _ENDPOINT = "https://places.googleapis.com/v1/places:searchText"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    async def search(
        self,
        *,
        latitude: float,
        longitude: float,
        radius_m: int,
        specialty: CareSpecialty,
        limit: int,
        timeout_seconds: float,
    ) -> tuple[list[CareFacility], list[str]]:
        body = {
            "textQuery": _GOOGLE_QUERIES.get(specialty, _GOOGLE_QUERIES[CareSpecialty.ANY]),
            "maxResultCount": min(limit, 20),
            "locationBias": {
                "circle": {
                    "center": {"latitude": latitude, "longitude": longitude},
                    "radius": float(radius_m),
                }
            },
        }
        # A field mask is mandatory on the v1 API and also keeps the request
        # cheap: only the fields actually rendered are requested.
        field_mask = ",".join(
            (
                "places.id",
                "places.displayName",
                "places.formattedAddress",
                "places.location",
                "places.rating",
                "places.userRatingCount",
                "places.nationalPhoneNumber",
                "places.websiteUri",
                "places.currentOpeningHours.openNow",
                "places.types",
            )
        )
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.post(
                    self._ENDPOINT,
                    json=body,
                    headers={
                        "X-Goog-Api-Key": self._api_key,
                        "X-Goog-FieldMask": field_mask,
                    },
                )
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as error:
            raise CareProviderError(f"Google Places request failed: {error}") from error
        except ValueError as error:
            raise CareProviderError("Google Places returned a non-JSON response") from error

        facilities: list[CareFacility] = []
        for place in payload.get("places") or []:
            location = place.get("location") or {}
            place_lat, place_lon = location.get("latitude"), location.get("longitude")
            name = ((place.get("displayName") or {}).get("text") or "").strip()
            if not name or place_lat is None or place_lon is None:
                continue

            types = tuple(place.get("types") or ())
            reasons = [f"Matched the search \u201c{body['textQuery']}\u201d near your location"]
            if "hospital" in types:
                reasons.append("Listed as a hospital")

            facilities.append(
                CareFacility(
                    provider_id=str(place.get("id") or name),
                    name=name,
                    latitude=float(place_lat),
                    longitude=float(place_lon),
                    distance_m=haversine_metres(
                        latitude, longitude, float(place_lat), float(place_lon)
                    ),
                    categories=types,
                    address=place.get("formattedAddress"),
                    phone=place.get("nationalPhoneNumber"),
                    website=place.get("websiteUri"),
                    rating=place.get("rating"),
                    rating_count=place.get("userRatingCount"),
                    # Stated explicitly so a 4.2 is never rendered as a percentage.
                    rating_scale=5.0 if place.get("rating") is not None else None,
                    is_open_now=(place.get("currentOpeningHours") or {}).get("openNow"),
                    opening_hours=None,
                    specialties=(),
                    match_reasons=tuple(reasons),
                )
            )

        facilities.sort(key=lambda item: item.distance_m)
        notes = [
            "Ratings are supplied by Google and reflect public reviews, not clinical quality."
        ]
        return facilities[:limit], notes


__all__ = [
    "CareProvider",
    "CareProviderError",
    "GooglePlacesProvider",
    "OpenStreetMapProvider",
]
