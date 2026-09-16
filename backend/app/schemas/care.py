"""Request and response schemas for care navigation.

The request model is the privacy boundary. It accepts exactly two coordinates, a
radius and a specialty - no user identifier, no session token, no free text - so
there is nothing here that could tie a search location to a person even if the
request were logged upstream.
"""

from __future__ import annotations

from pydantic import Field

from app.care.models import CareSpecialty
from app.schemas.common import ApiModel


class CareSearchRequest(ApiModel):
    """A nearby-care search around one point.

    Latitude and longitude are validated to real Earth bounds, which rejects the
    common `0,0` sentinel produced by a failed geolocation call rather than
    searching the Atlantic.
    """

    latitude: float = Field(ge=-90.0, le=90.0, description="WGS84 latitude of the search origin.")
    longitude: float = Field(
        ge=-180.0, le=180.0, description="WGS84 longitude of the search origin."
    )
    radius_m: int | None = Field(
        default=None,
        ge=500,
        le=50_000,
        description="Search radius in metres. Clamped to the server maximum; "
        "omit to use the server default.",
    )
    specialty: CareSpecialty = Field(
        default=CareSpecialty.ANY,
        description="Kind of facility being sought. Coarse by design - providers do "
        "not reliably tag fine-grained sub-specialities.",
    )


class CareFacilityOut(ApiModel):
    """One facility.

    Every optional field is optional because providers genuinely differ in what
    they publish. A null means "the provider did not supply this", never zero,
    never false, and the UI omits the field rather than rendering a placeholder.
    """

    provider_id: str
    name: str
    latitude: float
    longitude: float
    #: Straight-line distance, computed server-side with the haversine formula so
    #: results are comparable across providers. Not a routed travel distance.
    distance_m: float
    categories: list[str] = Field(default_factory=list)
    address: str | None = None
    phone: str | None = None
    website: str | None = None
    rating: float | None = None
    rating_count: int | None = None
    #: The scale the rating is on, e.g. 5.0. Present only when `rating` is, so a
    #: client can never render 4.2 as a percentage.
    rating_scale: float | None = None
    is_open_now: bool | None = None
    opening_hours: str | None = None
    specialties: list[str] = Field(default_factory=list)
    #: Factual reasons this facility is in the list. Never a computed score.
    match_reasons: list[str] = Field(default_factory=list)


class CareSearchResponse(ApiModel):
    """Search result, with the caveats needed to read it correctly."""

    facilities: list[CareFacilityOut] = Field(default_factory=list)
    provider: str = Field(description="Which provider answered: openstreetmap or google_places.")
    attribution: str = Field(description="Licence attribution that must be displayed.")
    radius_m: int = Field(description="Radius actually used, after server clamping.")
    specialty: str
    searched_at: str
    result_count: int
    #: Honest caveats about this result set, e.g. that the provider publishes no
    #: ratings, or that a specialty filter had to be approximated.
    notes: list[str] = Field(default_factory=list)


class CareCapabilitiesResponse(ApiModel):
    """What this server can do, so the UI can decide what to offer.

    Queried before showing the feature: a disabled or unconfigured server should
    not present a search box that is guaranteed to fail.
    """

    enabled: bool
    provider: str
    configured: bool = Field(
        description="False when the selected provider is missing a required credential."
    )
    radius_default_m: int
    radius_max_m: int
    max_results: int
    specialties: list[str]
    attribution: str
    #: Stated in the UI next to the location prompt.
    privacy_note: str


__all__ = [
    "CareCapabilitiesResponse",
    "CareFacilityOut",
    "CareSearchRequest",
    "CareSearchResponse",
]
