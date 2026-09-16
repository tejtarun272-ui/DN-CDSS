"""Care search service: provider selection, validation, and honest failure.

This layer owns three responsibilities the route should not:

* choosing and constructing the configured provider, and failing loudly at
  construction if it cannot be used (a missing key is a configuration error, not a
  runtime surprise on a user's first search);
* clamping the request to configured bounds, so a crafted radius cannot turn this
  endpoint into an expensive proxy for someone else's API;
* translating provider faults into two distinct outcomes, because the UI needs to
  tell them apart: *unavailable* invites a retry, *not configured* does not.

Deliberately absent: any database access. Search coordinates arrive as arguments
and leave with the function. Nothing about a user's location is persisted, which is
what lets the UI promise that truthfully.
"""

from __future__ import annotations

import datetime as dt

from app.care.models import CareSearchOutcome, CareSpecialty
from app.care.providers import (
    CareProvider,
    CareProviderError,
    GooglePlacesProvider,
    OpenStreetMapProvider,
)
from app.core.config import CareSearchProvider, Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class CareSearchDisabled(RuntimeError):
    """``CARE_SEARCH_ENABLED`` is false."""


class CareSearchNotConfigured(RuntimeError):
    """The selected provider cannot run - typically a missing API key."""


class CareSearchUnavailable(RuntimeError):
    """The provider was configured but could not be reached."""


def _build_provider(settings: Settings) -> CareProvider:
    """Construct the configured provider, or explain why it cannot run."""
    if settings.care_search_provider is CareSearchProvider.GOOGLE_PLACES:
        key = (settings.care_google_places_api_key or "").strip()
        if not key:
            raise CareSearchNotConfigured(
                "CARE_SEARCH_PROVIDER is 'google_places' but "
                "CARE_GOOGLE_PLACES_API_KEY is not set."
            )
        return GooglePlacesProvider(key)
    # OpenStreetMap needs no credential, which is why it is the default.
    return OpenStreetMapProvider(settings.care_overpass_url)


class CareSearchService:
    """Finds nearby facilities through the configured provider."""

    def __init__(self, settings: Settings | None = None, provider: CareProvider | None = None) -> None:
        self._settings = settings or get_settings()
        # Injectable so tests can exercise the service without network access.
        self._provider = provider or _build_provider(self._settings)

    @property
    def provider_name(self) -> str:
        return self._provider.name

    async def search(
        self,
        *,
        latitude: float,
        longitude: float,
        radius_m: int | None = None,
        specialty: CareSpecialty = CareSpecialty.ANY,
    ) -> CareSearchOutcome:
        """Search around a point.

        Raises :class:`CareSearchDisabled` or :class:`CareSearchUnavailable`; an
        empty result list is a success, not an error.
        """
        settings = self._settings
        if not settings.care_search_enabled:
            raise CareSearchDisabled("Care navigation is disabled by configuration.")

        # Clamp rather than reject: a user asking for 100 km should get the
        # configured maximum with the radius reported back, not an error.
        effective_radius = min(
            radius_m or settings.care_search_radius_default_m,
            settings.care_search_radius_max_m,
        )

        try:
            facilities, notes = await self._provider.search(
                latitude=latitude,
                longitude=longitude,
                radius_m=effective_radius,
                specialty=specialty,
                limit=settings.care_search_max_results,
                timeout_seconds=settings.care_search_timeout_seconds,
            )
        except CareProviderError as error:
            # Logged without coordinates: a search location is sensitive and has no
            # place in an operational log.
            logger.warning(
                "care provider unavailable",
                extra={"provider": self._provider.name, "error": str(error)},
            )
            raise CareSearchUnavailable(str(error)) from error

        # Sorted here, not only in the providers. The UI presents this list as
        # "nearest first", and that promise should not depend on every current and
        # future adapter remembering to sort. Cheap, and it makes the guarantee
        # hold at the boundary that states it.
        facilities.sort(key=lambda item: item.distance_m)

        if effective_radius != (radius_m or effective_radius):
            notes.append(
                f"Search radius was limited to {effective_radius // 1000} km by server configuration."
            )

        return CareSearchOutcome(
            facilities=facilities,
            provider=self._provider.name,
            attribution=self._provider.attribution,
            radius_m=effective_radius,
            specialty=specialty,
            searched_at=dt.datetime.now(dt.UTC).isoformat(),
            notes=notes,
        )


def get_care_search_service(settings: Settings | None = None) -> CareSearchService:
    """Build a service instance.

    Not cached: the provider holds no expensive state, and constructing per request
    means a configuration change takes effect on reload without a restart.
    """
    return CareSearchService(settings)


__all__ = [
    "CareSearchDisabled",
    "CareSearchNotConfigured",
    "CareSearchService",
    "CareSearchUnavailable",
    "get_care_search_service",
]
