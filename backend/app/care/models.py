"""Domain types for care navigation.

Every optional field here is optional for one reason: providers genuinely differ in
what they return. OpenStreetMap often has no phone number and rarely has a rating;
Google Places usually has both. Rather than filling gaps with plausible values, the
type system carries the absence through to the UI, which omits the field.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class CareSpecialty(StrEnum):
    """The kind of facility a user is looking for.

    These map onto provider-specific query terms in each adapter. They are
    deliberately coarse: a patient choosing "diabetic foot care" is expressing an
    intent, and pretending to filter on a precise sub-speciality that providers do
    not reliably tag would produce confidently wrong results.
    """

    ANY = "any"
    DIABETOLOGY = "diabetology"
    ENDOCRINOLOGY = "endocrinology"
    NEUROLOGY = "neurology"
    DIABETIC_FOOT = "diabetic_foot"
    HOSPITAL = "hospital"
    EMERGENCY = "emergency"


#: Mean Earth radius, for the haversine distance.
_EARTH_RADIUS_M = 6_371_008.8


def haversine_metres(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> float:
    """Great-circle distance in metres.

    Computed here rather than taken from a provider, because it is the one figure
    that must be consistent across providers and independently checkable. Overpass
    returns no distance at all, and a provider's own "distance" may be a routed
    driving distance rather than a straight line - mixing the two in one sorted
    list would be misleading. This is straight-line distance, and the UI says so.
    """
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_M * math.asin(math.sqrt(a))


@dataclass(frozen=True, slots=True)
class CareFacility:
    """One facility, normalised across providers.

    ``provider_id`` is the provider's own identifier, kept so a caller can request
    details later without re-searching. It is not a database key: nothing about a
    facility is stored by this application.
    """

    provider_id: str
    name: str
    latitude: float
    longitude: float
    #: Straight-line metres from the search origin, computed locally.
    distance_m: float
    #: Facility categories the provider tagged, e.g. {"hospital", "clinic"}.
    categories: tuple[str, ...] = ()
    address: str | None = None
    phone: str | None = None
    website: str | None = None
    #: Provider rating, on the provider's own scale. ``rating_scale`` records that
    #: scale so a 4.2 is never silently rendered as a percentage.
    rating: float | None = None
    rating_count: int | None = None
    rating_scale: float | None = None
    #: True/False only when the provider actually reports opening state.
    is_open_now: bool | None = None
    opening_hours: str | None = None
    #: Free-text speciality strings exactly as the provider supplied them.
    specialties: tuple[str, ...] = ()
    #: Human-readable, factual reasons this row is in the list. Never a score.
    match_reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "name": self.name,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "distance_m": round(self.distance_m, 1),
            "categories": list(self.categories),
            "address": self.address,
            "phone": self.phone,
            "website": self.website,
            "rating": self.rating,
            "rating_count": self.rating_count,
            "rating_scale": self.rating_scale,
            "is_open_now": self.is_open_now,
            "opening_hours": self.opening_hours,
            "specialties": list(self.specialties),
            "match_reasons": list(self.match_reasons),
        }


@dataclass(slots=True)
class CareSearchOutcome:
    """Result of one search, including what the provider could not tell us.

    ``notes`` exists so a thin result set can explain itself. "Three facilities
    found, none with a published phone number" is useful; three cards with blank
    fields and no explanation is not.
    """

    facilities: list[CareFacility]
    provider: str
    #: Attribution string the provider's licence requires us to display.
    attribution: str
    radius_m: int
    specialty: CareSpecialty
    searched_at: str
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "facilities": [facility.to_dict() for facility in self.facilities],
            "provider": self.provider,
            "attribution": self.attribution,
            "radius_m": self.radius_m,
            "specialty": str(self.specialty),
            "searched_at": self.searched_at,
            "result_count": len(self.facilities),
            "notes": self.notes,
        }


__all__ = [
    "CareFacility",
    "CareSearchOutcome",
    "CareSpecialty",
    "haversine_metres",
]
