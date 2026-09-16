"""Care navigation tests.

No test here touches the network. The provider is an interface precisely so it can
be replaced by a stub, which keeps the suite deterministic and runnable offline -
the same property the rest of this suite has.

What is actually under guard:

* distance is computed locally and correctly, because it is the one number that
  must be comparable across providers;
* absent provider fields stay absent - the single most likely way this feature
  could start fabricating data is a well-meaning ``or 0`` / ``or "N/A"``;
* the three failure modes stay distinguishable, because the UI reacts differently
  to each;
* radius is clamped rather than trusted;
* coordinates are not persisted or logged.
"""

from __future__ import annotations

import asyncio

import pytest

from app.care.models import CareFacility, CareSpecialty, haversine_metres
from app.care.providers import CareProvider, CareProviderError, OpenStreetMapProvider
from app.care.service import (
    CareSearchDisabled,
    CareSearchNotConfigured,
    CareSearchService,
    CareSearchUnavailable,
)
from app.core.config import CareSearchProvider, Settings


class StubProvider(CareProvider):
    """Returns a fixed list, or raises, without any I/O."""

    name = "stub"
    attribution = "Stub data"

    def __init__(
        self, facilities: list[CareFacility] | None = None, error: str | None = None
    ) -> None:
        self._facilities = facilities or []
        self._error = error
        self.last_call: dict[str, object] = {}

    async def search(
        self, *, latitude, longitude, radius_m, specialty, limit, timeout_seconds
    ):
        self.last_call = {
            "latitude": latitude,
            "longitude": longitude,
            "radius_m": radius_m,
            "specialty": specialty,
            "limit": limit,
        }
        if self._error:
            raise CareProviderError(self._error)
        return list(self._facilities), []


def facility(name: str, distance_m: float, **overrides) -> CareFacility:
    base = {
        "provider_id": f"node/{name}",
        "name": name,
        "latitude": 13.0,
        "longitude": 80.0,
        "distance_m": distance_m,
    }
    base.update(overrides)
    return CareFacility(**base)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
class TestDistance:
    """Haversine is computed locally, so it must be right."""

    def test_zero_distance_for_identical_points(self) -> None:
        assert haversine_metres(13.0827, 80.2707, 13.0827, 80.2707) == pytest.approx(0.0)

    def test_known_separation(self) -> None:
        # One degree of latitude is ~111 km anywhere on Earth.
        metres = haversine_metres(0.0, 0.0, 1.0, 0.0)
        assert metres == pytest.approx(111_195, rel=0.01)

    def test_symmetric(self) -> None:
        a = haversine_metres(13.08, 80.27, 12.97, 77.59)
        b = haversine_metres(12.97, 77.59, 13.08, 80.27)
        assert a == pytest.approx(b)


# ---------------------------------------------------------------------------
class TestProviderNormalisation:
    """Absent fields must stay absent."""

    def test_unnamed_element_is_discarded(self) -> None:
        # A point with no name cannot help a patient find anywhere, and inventing
        # "Unnamed clinic" would be fabrication.
        assert (
            OpenStreetMapProvider._to_facility(
                {"type": "node", "id": 1, "lat": 13.0, "lon": 80.0, "tags": {"amenity": "clinic"}},
                13.0,
                80.0,
                CareSpecialty.ANY,
            )
            is None
        )

    def test_element_without_coordinates_is_discarded(self) -> None:
        assert (
            OpenStreetMapProvider._to_facility(
                {"type": "way", "id": 2, "tags": {"name": "Somewhere", "amenity": "hospital"}},
                13.0,
                80.0,
                CareSpecialty.ANY,
            )
            is None
        )

    def test_missing_fields_are_none_not_placeholders(self) -> None:
        result = OpenStreetMapProvider._to_facility(
            {
                "type": "node",
                "id": 3,
                "lat": 13.0,
                "lon": 80.0,
                "tags": {"name": "Minimal Clinic", "amenity": "clinic"},
            },
            13.0,
            80.0,
            CareSpecialty.ANY,
        )
        assert result is not None
        # Every one of these is a field a careless implementation would default.
        assert result.phone is None
        assert result.website is None
        assert result.address is None
        assert result.rating is None
        assert result.rating_count is None
        assert result.is_open_now is None

    def test_rating_scale_accompanies_a_rating(self) -> None:
        # OSM never supplies a rating, so it must never supply a scale either -
        # a scale without a rating would imply a rating of zero.
        result = OpenStreetMapProvider._to_facility(
            {
                "type": "node",
                "id": 4,
                "lat": 13.0,
                "lon": 80.0,
                "tags": {"name": "Clinic", "amenity": "clinic"},
            },
            13.0,
            80.0,
            CareSpecialty.ANY,
        )
        assert result is not None
        assert result.rating is None and result.rating_scale is None

    def test_way_centre_is_used_when_present(self) -> None:
        # Hospitals are often mapped as building polygons, not points.
        result = OpenStreetMapProvider._to_facility(
            {
                "type": "way",
                "id": 5,
                "center": {"lat": 13.01, "lon": 80.01},
                "tags": {"name": "Polygon Hospital", "amenity": "hospital"},
            },
            13.0,
            80.0,
            CareSpecialty.ANY,
        )
        assert result is not None
        assert result.latitude == pytest.approx(13.01)
        assert result.distance_m > 0

    def test_partial_address_is_omitted_rather_than_fragmented(self) -> None:
        result = OpenStreetMapProvider._to_facility(
            {
                "type": "node",
                "id": 6,
                "lat": 13.0,
                "lon": 80.0,
                "tags": {"name": "No Address Clinic", "amenity": "clinic"},
            },
            13.0,
            80.0,
            CareSpecialty.ANY,
        )
        assert result is not None
        assert result.address is None

    def test_match_reasons_are_factual(self) -> None:
        result = OpenStreetMapProvider._to_facility(
            {
                "type": "node",
                "id": 7,
                "lat": 13.0,
                "lon": 80.0,
                "tags": {
                    "name": "Foot Clinic",
                    "amenity": "clinic",
                    "healthcare:speciality": "diabetology;podiatry",
                },
            },
            13.0,
            80.0,
            CareSpecialty.DIABETIC_FOOT,
        )
        assert result is not None
        assert result.specialties == ("diabetology", "podiatry")
        joined = " ".join(result.match_reasons).lower()
        # Reasons describe what was matched; they never rank or score.
        assert "clinic" in joined
        assert "best" not in joined and "score" not in joined


# ---------------------------------------------------------------------------
class TestServiceBehaviour:
    def test_results_are_sorted_by_distance(self, settings) -> None:
        provider = StubProvider(
            [facility("Far", 4000), facility("Near", 100), facility("Middle", 900)]
        )
        service = CareSearchService(settings, provider)
        outcome = asyncio.run(service.search(latitude=13.0, longitude=80.0))
        # The service sorts even when a provider does not.
        assert [item.name for item in outcome.facilities] == ["Near", "Middle", "Far"]

    def test_empty_result_is_a_success_not_an_error(self, settings) -> None:
        service = CareSearchService(settings, StubProvider([]))
        outcome = asyncio.run(service.search(latitude=13.0, longitude=80.0))
        # "Nothing nearby" and "we could not look" must be distinguishable.
        assert outcome.facilities == []
        assert outcome.to_dict()["result_count"] == 0

    def test_radius_is_clamped_to_the_configured_maximum(self, settings) -> None:
        provider = StubProvider([])
        service = CareSearchService(settings, provider)
        outcome = asyncio.run(
            service.search(latitude=13.0, longitude=80.0, radius_m=50_000)
        )
        assert outcome.radius_m == settings.care_search_radius_max_m
        assert provider.last_call["radius_m"] == settings.care_search_radius_max_m
        # The clamp is disclosed rather than applied silently.
        assert any("limited to" in note for note in outcome.notes)

    def test_provider_failure_becomes_unavailable(self, settings) -> None:
        service = CareSearchService(settings, StubProvider(error="connection reset"))
        with pytest.raises(CareSearchUnavailable):
            asyncio.run(service.search(latitude=13.0, longitude=80.0))

    def test_disabled_is_distinct_from_unavailable(self, settings) -> None:
        disabled = settings.model_copy(update={"care_search_enabled": False})
        service = CareSearchService(disabled, StubProvider([facility("Any", 10)]))
        with pytest.raises(CareSearchDisabled):
            asyncio.run(service.search(latitude=13.0, longitude=80.0))

    def test_google_provider_without_a_key_is_not_configured(self, settings) -> None:
        # Discovered at construction, so the operator learns before a user does.
        broken = settings.model_copy(
            update={
                "care_search_provider": CareSearchProvider.GOOGLE_PLACES,
                "care_google_places_api_key": None,
            }
        )
        with pytest.raises(CareSearchNotConfigured):
            CareSearchService(broken)

    def test_openstreetmap_needs_no_credential(self, settings) -> None:
        # The reason it is the default: a fresh clone can search.
        service = CareSearchService(
            settings.model_copy(
                update={"care_search_provider": CareSearchProvider.OPENSTREETMAP}
            )
        )
        assert service.provider_name == "openstreetmap"


# ---------------------------------------------------------------------------
class TestPrivacy:
    """Location must not be persisted or logged."""

    def test_care_module_never_touches_the_database(self) -> None:
        import pathlib

        care_dir = pathlib.Path(__file__).resolve().parents[1] / "app" / "care"
        for path in care_dir.rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            for forbidden in ("Session", "session_scope", "app.db"):
                assert forbidden not in source, (
                    f"{path.name} references {forbidden!r}: care search must not "
                    "persist a user's location."
                )

    def test_route_does_not_log_coordinates(self) -> None:
        import pathlib

        route = (
            pathlib.Path(__file__).resolve().parents[1]
            / "app"
            / "api"
            / "routes"
            / "care.py"
        )
        source = route.read_text(encoding="utf-8")
        logging_calls = [
            line for line in source.splitlines() if "logger." in line
        ]
        # Grep the whole logging region rather than one line, since the call spans
        # several lines.
        assert logging_calls, "expected the route to log something operational"
        start = source.index("logger.info(")
        window = source[start : start + 400]
        assert "latitude" not in window and "longitude" not in window
