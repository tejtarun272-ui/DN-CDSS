"""Authentication endpoints.

Five endpoints and a capability probe. The probe exists for the same reason the
care feature has one: the UI must be able to find out what this server can actually
do before it offers a control. A sign-in button that cannot work is worse than no
button, and a "configure me" message is more useful than a failure on click.

The bearer-token choice, stated plainly because it is a tradeoff
----------------------------------------------------------------
Sessions are carried in an ``Authorization: Bearer`` header, and the browser keeps
the token in ``localStorage``. An ``HttpOnly`` cookie would be better against XSS,
because script could not read it. It is not used here because the frontend and API
are served from different origins in development, and a cross-site cookie needs
``SameSite=None; Secure``, which browsers refuse over plain HTTP on localhost. The
options were a token readable by script, or a login that only works in production.

What follows from that: the token is XSS-exposed, so sessions are revocable rows
rather than self-contained tokens, and logout actually invalidates server-side.
``docs/AUTHENTICATION.md`` records the cookie migration as the hardening step for a
single-origin deployment.
"""

from __future__ import annotations

from fastapi import APIRouter, Header, status

from app.api.deps import SessionDep, SettingsDep
from app.auth.service import (
    AuthDisabled,
    AuthInvalidCredential,
    AuthNotConfigured,
    AuthRateLimited,
    AuthSessionInvalid,
    AuthUnavailable,
    get_auth_service,
)
from app.core.errors import (
    AuthDisabledError,
    AuthInvalidCredentialError,
    AuthNotConfiguredError,
    AuthRateLimitedError,
    AuthSessionInvalidError,
    AuthUnavailableError,
)
from app.core.logging import get_logger
from app.db.models import User
from app.schemas.auth import (
    AuthCapabilitiesResponse,
    AuthMethodOut,
    CurrentSessionResponse,
    GoogleSignInRequest,
    PhoneCodeRequest,
    PhoneCodeResponse,
    PhoneVerifyRequest,
    SessionResponse,
    UserOut,
)
from app.schemas.common import ErrorResponse

logger = get_logger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

PRIVACY_NOTE = (
    "Signing in records only what is needed to recognise you again: a phone number "
    "or a Google account identifier. It is not attached to your symptom "
    "descriptions, which stay pseudonymous whether or not you sign in."
)

_UNAUTHORISED = {401: {"model": ErrorResponse, "description": "The credential did not verify."}}
_UNAVAILABLE = {
    503: {
        "model": ErrorResponse,
        "description": "Sign-in is disabled, unconfigured, or a provider is unreachable.",
    }
}


def _bearer(authorization: str | None) -> str:
    """Extract a bearer token, tolerating case and stray whitespace."""
    if not authorization:
        return ""
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return ""
    return parts[1].strip()


def _user_out(user: User) -> UserOut:
    """Map a user row to the public shape.

    Note what is *not* mapped: the phone number and the Google subject. The client
    knows which methods exist on the account without being handed the identifiers
    again.
    """
    return UserOut(
        id=str(user.id),
        display_name=user.display_name,
        methods=sorted({identity.provider for identity in user.identities}),
        created_at=user.created_at.isoformat(),
        last_seen_at=user.last_seen_at.isoformat() if user.last_seen_at else None,
    )


def _translate(error: Exception) -> Exception:
    """Service exception to HTTP error. One place, so codes stay consistent."""
    if isinstance(error, AuthDisabled):
        return AuthDisabledError(str(error))
    if isinstance(error, AuthNotConfigured):
        return AuthNotConfiguredError(str(error))
    if isinstance(error, AuthUnavailable):
        return AuthUnavailableError(str(error))
    if isinstance(error, AuthRateLimited):
        # The service composes a message with the actual wait, so it is passed
        # through as the user-facing text rather than replaced by a generic one.
        return AuthRateLimitedError(str(error), user_message=str(error))
    if isinstance(error, AuthInvalidCredential):
        return AuthInvalidCredentialError(str(error), user_message=str(error))
    if isinstance(error, AuthSessionInvalid):
        return AuthSessionInvalidError(str(error))
    return error


@router.get(
    "/capabilities",
    response_model=AuthCapabilitiesResponse,
    summary="Which sign-in methods work on this server",
)
def auth_capabilities(settings: SettingsDep) -> AuthCapabilitiesResponse:
    """Report configuration without attempting a sign-in.

    Always 200, even when authentication is switched off entirely: "disabled" is an
    answer the UI needs, not an error.
    """
    service = get_auth_service(settings)
    methods = (
        [AuthMethodOut.model_validate(status_.to_dict()) for status_ in service.methods()]
        if settings.auth_enabled
        else []
    )
    return AuthCapabilitiesResponse(
        enabled=settings.auth_enabled,
        methods=methods,
        session_ttl_hours=settings.auth_session_ttl_hours,
        privacy_note=PRIVACY_NOTE,
    )


@router.post(
    "/phone/request-code",
    response_model=PhoneCodeResponse,
    status_code=status.HTTP_200_OK,
    summary="Send a one-time code to a phone number",
    responses={**_UNAUTHORISED, **_UNAVAILABLE, 429: {"model": ErrorResponse}},
)
async def request_phone_code(
    payload: PhoneCodeRequest, session: SessionDep, settings: SettingsDep
) -> PhoneCodeResponse:
    """Issue a code.

    The response is identical whether or not the number already has an account. A
    different answer for a known number would make this endpoint a way to test
    whether a given person uses the service.
    """
    service = get_auth_service(settings)
    try:
        result = await service.request_code(session, payload.phone)
    except Exception as error:  # noqa: BLE001 - translated, not swallowed
        raise _translate(error) from error
    return PhoneCodeResponse.model_validate(result)


@router.post(
    "/phone/verify",
    response_model=SessionResponse,
    status_code=status.HTTP_200_OK,
    summary="Verify a one-time code and start a session",
    responses={**_UNAUTHORISED, **_UNAVAILABLE, 429: {"model": ErrorResponse}},
)
def verify_phone_code(
    payload: PhoneVerifyRequest, session: SessionDep, settings: SettingsDep
) -> SessionResponse:
    """Exchange a correct code for a session token."""
    service = get_auth_service(settings)
    try:
        issued = service.verify_code(session, payload.phone, payload.code)
        user = service.resolve_session(session, issued.token)
    except Exception as error:  # noqa: BLE001 - translated, not swallowed
        raise _translate(error) from error
    return SessionResponse(
        token=issued.token,
        expires_at=issued.expires_at,
        issued_via=str(issued.provider),
        user=_user_out(user),
    )


@router.post(
    "/google",
    response_model=SessionResponse,
    status_code=status.HTTP_200_OK,
    summary="Start a session from a Google ID token",
    responses={**_UNAUTHORISED, **_UNAVAILABLE},
)
async def sign_in_with_google(
    payload: GoogleSignInRequest, session: SessionDep, settings: SettingsDep
) -> SessionResponse:
    """Verify a Google credential and sign in.

    The token is verified against Google before anything is written. Decoding its
    payload without verification would accept any string a caller composed.
    """
    service = get_auth_service(settings)
    try:
        issued = await service.sign_in_with_google(session, payload.credential)
        user = service.resolve_session(session, issued.token)
    except Exception as error:  # noqa: BLE001 - translated, not swallowed
        raise _translate(error) from error
    return SessionResponse(
        token=issued.token,
        expires_at=issued.expires_at,
        issued_via=str(issued.provider),
        user=_user_out(user),
    )


@router.get(
    "/session",
    response_model=CurrentSessionResponse,
    summary="Who the caller currently is",
)
def current_session(
    session: SessionDep,
    settings: SettingsDep,
    authorization: str | None = Header(default=None),
) -> CurrentSessionResponse:
    """Resolve the bearer token, if there is one.

    Returns ``authenticated: false`` with 200 rather than 401 for a missing or stale
    token. This is the call the app makes on load to decide what to render, and a
    401 on every anonymous page load would be noise in the console and in the logs
    for a condition that is completely normal.
    """
    token = _bearer(authorization)
    if not token or not settings.auth_enabled:
        return CurrentSessionResponse(authenticated=False)

    service = get_auth_service(settings)
    try:
        user = service.resolve_session(session, token)
    except (AuthSessionInvalid, AuthDisabled):
        return CurrentSessionResponse(authenticated=False)
    return CurrentSessionResponse(authenticated=True, user=_user_out(user))


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="End the current session",
)
def logout(
    session: SessionDep,
    settings: SettingsDep,
    authorization: str | None = Header(default=None),
) -> None:
    """Revoke the presented token.

    Idempotent and always 204. A logout that can fail leaves a user holding a token
    they believe is dead, which is the worse outcome.
    """
    get_auth_service(settings).revoke_session(session, _bearer(authorization))
