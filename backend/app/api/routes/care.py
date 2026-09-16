"""Care navigation endpoints.

Two endpoints, and the split matters:

``GET /care/capabilities``
    What this server can actually do. The UI calls it before rendering the feature,
    so a server with the provider disabled or unconfigured never shows a search box
    that is guaranteed to fail.

``POST /care/nearby``
    The search itself. POST rather than GET for one specific reason: a query string
    ends up in access logs, browser history and referrer headers, and a search
    coordinate is a person's location. A request body does not.

Nothing here is persisted. The coordinates arrive, reach the provider, and are
discarded when the request ends - there is no table for them and no logging of
them, which is what allows the UI to state that plainly.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from app.api.deps import SettingsDep
from app.care.models import CareSpecialty
from app.care.service import (
    CareSearchDisabled,
    CareSearchNotConfigured,
    CareSearchUnavailable,
    get_care_search_service,
)
from app.core.errors import (
    CareSearchDisabledError,
    CareSearchNotConfiguredError,
    CareSearchUnavailableError,
)
from app.core.logging import get_logger
from app.schemas.care import (
    CareCapabilitiesResponse,
    CareSearchRequest,
    CareSearchResponse,
)
from app.schemas.common import ErrorResponse

logger = get_logger(__name__)

router = APIRouter(tags=["care"])

PRIVACY_NOTE = (
    "Your location is used only to run this search and is never stored. It is sent "
    "to the facility data provider to find places near you."
)


@router.get(
    "/care/capabilities",
    response_model=CareCapabilitiesResponse,
    summary="Whether nearby-care search is available on this server, and how",
)
def care_capabilities(settings: SettingsDep) -> CareCapabilitiesResponse:
    """Report configuration without performing a search.

    ``configured`` is resolved by actually attempting to construct the provider,
    so a missing key is discovered here rather than on the user's first search.
    """
    configured = True
    provider = str(settings.care_search_provider)
    attribution = ""
    try:
        service = get_care_search_service(settings)
        provider = service.provider_name
        attribution = service._provider.attribution  # noqa: SLF001 - reporting only
    except CareSearchNotConfigured as error:
        configured = False
        logger.info("care search not configured", extra={"reason": str(error)})

    return CareCapabilitiesResponse(
        enabled=settings.care_search_enabled,
        provider=provider,
        configured=configured,
        radius_default_m=settings.care_search_radius_default_m,
        radius_max_m=settings.care_search_radius_max_m,
        max_results=settings.care_search_max_results,
        specialties=[str(value) for value in CareSpecialty],
        attribution=attribution,
        privacy_note=PRIVACY_NOTE,
    )


@router.post(
    "/care/nearby",
    response_model=CareSearchResponse,
    status_code=status.HTTP_200_OK,
    summary="Find diabetes care near a coordinate",
    responses={
        503: {
            "model": ErrorResponse,
            "description": "Search is disabled, unconfigured, or the provider is unreachable.",
        }
    },
)
async def care_nearby(
    payload: CareSearchRequest, settings: SettingsDep
) -> CareSearchResponse:
    """Search for facilities around a point.

    An empty ``facilities`` list is a **success**: it means nothing matched within
    the radius. Only a genuine fault returns 503, so the client can distinguish
    "none nearby" from "we could not look".
    """
    try:
        service = get_care_search_service(settings)
    except CareSearchNotConfigured as error:
        raise CareSearchNotConfiguredError(str(error)) from error

    try:
        outcome = await service.search(
            latitude=payload.latitude,
            longitude=payload.longitude,
            radius_m=payload.radius_m,
            specialty=payload.specialty,
        )
    except CareSearchDisabled as error:
        raise CareSearchDisabledError(str(error)) from error
    except CareSearchUnavailable as error:
        raise CareSearchUnavailableError(str(error)) from error

    # Logged without coordinates: the result count is operationally useful, the
    # location is not, and recording it would contradict the privacy note.
    logger.info(
        "care search completed",
        extra={
            "provider": outcome.provider,
            "result_count": len(outcome.facilities),
            "radius_m": outcome.radius_m,
            "specialty": str(outcome.specialty),
        },
    )
    return CareSearchResponse.model_validate(outcome.to_dict())
