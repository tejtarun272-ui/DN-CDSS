"""The two outside worlds: SMS delivery and Google's token check.

Both sit behind small interfaces so the service can be tested without network
access, and so an operator can swap an SMS vendor without touching the state
machine. `httpx` is used directly rather than a vendor SDK: both APIs are a single
HTTP call, and an SDK per provider would add dependencies, release cadences and
transitive surface for no functional gain.
"""

from __future__ import annotations

import abc
import datetime as dt
from typing import Any

import httpx

from app.auth.models import VerifiedIdentity, AuthProvider, mask_phone
from app.core.logging import get_logger

logger = get_logger(__name__)

#: Google's issuer claim, in the two spellings it uses.
_GOOGLE_ISSUERS = frozenset({"accounts.google.com", "https://accounts.google.com"})


class OtpDeliveryError(RuntimeError):
    """The code could not be handed to a delivery channel."""


class IdentityVerificationError(RuntimeError):
    """An identity token was rejected, or the verifier was unreachable."""


# ---------------------------------------------------------------------------
# SMS transports
# ---------------------------------------------------------------------------
class OtpTransportBase(abc.ABC):
    """Something that can deliver a one-time code."""

    #: Stable identifier recorded on the challenge row.
    name: str
    #: Whether a code actually reaches the user's handset through this transport.
    delivers_to_handset: bool

    @abc.abstractmethod
    async def send(self, *, phone_e164: str, code: str, ttl_seconds: int) -> None:
        """Deliver ``code``, or raise :class:`OtpDeliveryError`."""


class LogOtpTransport(OtpTransportBase):
    """Writes the code to the server log.

    This is a development transport, and it is honest about being one: the code is
    genuinely random, genuinely hashed and genuinely verified, and the only thing
    that is local is the delivery. That makes the whole phone flow exercisable
    without a paid SMS account, which is the difference between a feature a reviewer
    can try and a feature they have to take on trust.

    It refuses to be constructed in production, because a code sitting in a log file
    has not been delivered to anybody, and a login screen that appears to work but
    cannot is worse than one that says it is unconfigured.
    """

    name = "log"
    delivers_to_handset = False

    def __init__(self, *, is_production: bool) -> None:
        if is_production:
            raise OtpDeliveryError(
                "AUTH_OTP_TRANSPORT=log writes codes to the server log and cannot be "
                "used in production. Configure AUTH_OTP_TRANSPORT=twilio with "
                "credentials, or leave AUTH_ENABLED=false."
            )

    async def send(self, *, phone_e164: str, code: str, ttl_seconds: int) -> None:
        # WARNING level so it is visible at the default log level, and tagged so
        # nobody mistakes this line for a delivered message. The number is masked;
        # the code is not, because the entire purpose of this transport is to make
        # it readable to a local developer.
        logger.warning(
            "development OTP transport: code written to log, not sent",
            extra={
                "phone": mask_phone(phone_e164),
                "code": code,
                "expires_in_seconds": ttl_seconds,
            },
        )


class TwilioOtpTransport(OtpTransportBase):
    """Sends a real SMS through Twilio's REST API."""

    name = "twilio"
    delivers_to_handset = True
    _ENDPOINT = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"

    def __init__(
        self,
        *,
        account_sid: str,
        auth_token: str,
        from_number: str,
        timeout_seconds: float = 12.0,
        app_name: str = "DN-CDSS",
    ) -> None:
        self._account_sid = account_sid
        self._auth_token = auth_token
        self._from_number = from_number
        self._timeout_seconds = timeout_seconds
        self._app_name = app_name

    async def send(self, *, phone_e164: str, code: str, ttl_seconds: int) -> None:
        minutes = max(1, ttl_seconds // 60)
        body = (
            f"{self._app_name} verification code: {code}. "
            f"It expires in {minutes} minute{'s' if minutes != 1 else ''}. "
            "If you did not request this, ignore this message."
        )
        url = self._ENDPOINT.format(sid=self._account_sid)
        try:
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                response = await client.post(
                    url,
                    auth=(self._account_sid, self._auth_token),
                    data={"To": phone_e164, "From": self._from_number, "Body": body},
                )
                response.raise_for_status()
        except httpx.HTTPStatusError as error:
            # Twilio's message is useful to an operator (bad number, unverified
            # sender, insufficient funds) but must not reach the user unchanged, and
            # must never be logged next to the code.
            detail = ""
            try:
                detail = str(error.response.json().get("message", ""))
            except Exception:  # noqa: BLE001 - diagnostics only
                detail = error.response.text[:200]
            logger.warning(
                "twilio rejected an OTP send",
                extra={
                    "phone": mask_phone(phone_e164),
                    "status": error.response.status_code,
                    "provider_message": detail,
                },
            )
            raise OtpDeliveryError(f"SMS provider rejected the request: {detail}") from error
        except httpx.HTTPError as error:
            logger.warning(
                "twilio unreachable", extra={"phone": mask_phone(phone_e164), "cause": str(error)}
            )
            raise OtpDeliveryError(f"SMS provider unreachable: {error}") from error


# ---------------------------------------------------------------------------
# Google
# ---------------------------------------------------------------------------
class IdentityTokenVerifier(abc.ABC):
    """Turns a provider's identity token into a :class:`VerifiedIdentity`."""

    name: str

    @abc.abstractmethod
    async def verify(self, token: str) -> VerifiedIdentity:
        """Verify ``token``, or raise :class:`IdentityVerificationError`."""


class GoogleTokenVerifier(IdentityTokenVerifier):
    """Verifies a Google ID token, then checks its claims.

    Verification is delegated to Google's ``tokeninfo`` endpoint, which validates the
    signature server-side. The alternative is to fetch Google's JWKS and check the
    RS256 signature locally, which is faster and works offline.

    The tradeoff, stated plainly because it is a real one: ``tokeninfo`` costs a
    network round trip per sign-in and makes Google an availability dependency of
    logging in, and Google documents local validation as the production-grade path.
    It is used here because local RS256 validation needs a JWT/JWKS implementation,
    and hand-rolling signature verification is a considerably worse risk than a
    network hop. ``docs/AUTHENTICATION.md`` records local validation as the
    hardening step.

    What is emphatically **not** done: trusting the token's payload without
    verification. Decoding a JWT is not the same as validating it, and an unverified
    ID token is a string the user chose.
    """

    name = "google"
    _TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"

    def __init__(self, *, client_id: str, timeout_seconds: float = 12.0) -> None:
        self._client_id = client_id
        self._timeout_seconds = timeout_seconds

    async def verify(self, token: str) -> VerifiedIdentity:
        if not token or not token.strip():
            raise IdentityVerificationError("No Google credential was supplied.")

        try:
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                response = await client.get(
                    self._TOKENINFO_URL, params={"id_token": token.strip()}
                )
        except httpx.HTTPError as error:
            raise IdentityVerificationError(f"Could not reach Google: {error}") from error

        if response.status_code != 200:
            # A rejected token and a malformed one are the same outcome to the user.
            raise IdentityVerificationError("Google did not accept that sign-in token.")

        try:
            claims: dict[str, Any] = response.json()
        except ValueError as error:
            raise IdentityVerificationError("Google returned an unreadable response.") from error

        return self._identity_from_claims(claims)

    def _identity_from_claims(self, claims: dict[str, Any]) -> VerifiedIdentity:
        """Check every claim that matters. Split out so tests can drive it directly."""
        # Audience: the token must have been minted for *this* application. Skipping
        # this is the classic ID-token bug - it lets a token issued for any other
        # Google client be replayed here.
        audience = str(claims.get("aud", ""))
        if audience != self._client_id:
            raise IdentityVerificationError("That sign-in token was issued for another application.")

        issuer = str(claims.get("iss", ""))
        if issuer not in _GOOGLE_ISSUERS:
            raise IdentityVerificationError("That sign-in token was not issued by Google.")

        # tokeninfo already rejects expired tokens, but the claim is checked anyway:
        # relying on a remote service to enforce expiry means a change in its
        # behaviour becomes a silent authentication bypass here.
        try:
            expires_at = int(claims.get("exp", 0))
        except (TypeError, ValueError):
            expires_at = 0
        if expires_at <= int(dt.datetime.now(dt.UTC).timestamp()):
            raise IdentityVerificationError("That sign-in token has expired.")

        subject = str(claims.get("sub", "")).strip()
        if not subject:
            raise IdentityVerificationError("Google did not return an account identifier.")

        # tokeninfo reports booleans as the strings "true"/"false".
        raw_verified = claims.get("email_verified")
        email_verified = str(raw_verified).lower() == "true"
        email = str(claims.get("email", "")).strip() or None
        display_name = str(claims.get("name", "")).strip() or None

        return VerifiedIdentity(
            provider=AuthProvider.GOOGLE,
            subject=subject,
            # Recorded only when Google says it verified the address. An unverified
            # email is not evidence of anything.
            email=email if email_verified else None,
            email_verified=email_verified,
            display_name=display_name,
        )


__all__ = [
    "GoogleTokenVerifier",
    "IdentityTokenVerifier",
    "IdentityVerificationError",
    "LogOtpTransport",
    "OtpDeliveryError",
    "OtpTransportBase",
    "TwilioOtpTransport",
]
