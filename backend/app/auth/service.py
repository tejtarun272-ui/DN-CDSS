"""The authentication state machine.

Owns the database work, the rate limits and the ordering rules. The route layer
translates the exceptions raised here into HTTP codes and does nothing else.

Two invariants worth stating because the rest of the file exists to keep them:

1. **A code is single-use and attempt-limited.** A challenge is consumed on success
   and burned after ``AUTH_OTP_MAX_ATTEMPTS`` failures. Nothing about this depends
   on the client behaving.
2. **Nothing here touches clinical tables.** This module imports ``User``,
   ``UserIdentity``, ``AuthSession`` and ``OtpChallenge``, and no other model. A test
   asserts the import list, because the value of keeping assessments unlinked is
   easy to erode one convenient join at a time.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.models import (
    OTP_PBKDF2_ITERATIONS,
    AuthProvider,
    IssuedSession,
    MethodStatus,
    PhoneNumberInvalid,
    VerifiedIdentity,
    generate_otp,
    hash_otp,
    hash_session_token,
    mask_phone,
    new_salt,
    new_session_token,
    normalise_phone,
    verify_otp,
)
from app.auth.providers import (
    GoogleTokenVerifier,
    IdentityTokenVerifier,
    IdentityVerificationError,
    LogOtpTransport,
    OtpDeliveryError,
    OtpTransportBase,
    TwilioOtpTransport,
)
from app.core.config import OtpTransport, Settings, get_settings
from app.core.logging import get_logger
from app.db.models import AuthSession, OtpChallenge, User, UserIdentity

logger = get_logger(__name__)


class AuthDisabled(RuntimeError):
    """``AUTH_ENABLED`` is false."""


class AuthNotConfigured(RuntimeError):
    """A method is missing the configuration it needs."""


class AuthUnavailable(RuntimeError):
    """An external provider could not be reached."""


class AuthRateLimited(RuntimeError):
    """Too many code requests, or too many wrong guesses."""


class AuthInvalidCredential(RuntimeError):
    """A one-time code or identity token did not verify."""


class AuthSessionInvalid(RuntimeError):
    """The presented session token is unknown, expired or revoked."""


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _aware(value: dt.datetime | None) -> dt.datetime | None:
    """Attach UTC to a naive timestamp.

    SQLite - which the test suite uses - returns naive datetimes even from a
    ``DateTime(timezone=True)`` column, and comparing naive to aware raises. Doing
    this once here keeps the expiry checks free of database-dialect trivia.
    """
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.UTC)


def _build_otp_transport(settings: Settings) -> OtpTransportBase:
    """Construct the configured SMS transport, or explain why it cannot run."""
    if settings.auth_otp_transport is OtpTransport.TWILIO:
        sid = (settings.auth_twilio_account_sid or "").strip()
        token = (settings.auth_twilio_auth_token or "").strip()
        sender = (settings.auth_twilio_from_number or "").strip()
        missing = [
            name
            for name, value in (
                ("AUTH_TWILIO_ACCOUNT_SID", sid),
                ("AUTH_TWILIO_AUTH_TOKEN", token),
                ("AUTH_TWILIO_FROM_NUMBER", sender),
            )
            if not value
        ]
        if missing:
            raise AuthNotConfigured(
                "Phone sign-in is set to Twilio but these settings are missing: "
                + ", ".join(missing)
                + "."
            )
        return TwilioOtpTransport(
            account_sid=sid,
            auth_token=token,
            from_number=sender,
            app_name=settings.app_short_name,
        )

    try:
        return LogOtpTransport(is_production=settings.is_production)
    except OtpDeliveryError as error:
        raise AuthNotConfigured(str(error)) from error


def _build_google_verifier(settings: Settings) -> IdentityTokenVerifier:
    client_id = (settings.auth_google_client_id or "").strip()
    if not client_id:
        raise AuthNotConfigured(
            "Google sign-in needs AUTH_GOOGLE_CLIENT_ID. Create an OAuth 2.0 Web "
            "client in Google Cloud Console and set it."
        )
    return GoogleTokenVerifier(client_id=client_id)


class AuthService:
    """Issues and verifies credentials, and manages sessions.

    Both providers are injectable so the tests exercise every rule offline. That is
    not a convenience: the rate limits and the attempt counting are the parts most
    worth testing, and they must be testable without an SMS bill.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        otp_transport: OtpTransportBase | None = None,
        google_verifier: IdentityTokenVerifier | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._otp_transport_override = otp_transport
        self._google_verifier_override = google_verifier

    # -- capability reporting ------------------------------------------------
    def methods(self) -> list[MethodStatus]:
        """Which sign-in methods this server can actually complete.

        Resolved by attempting to construct each provider, so a missing credential
        is discovered here rather than by a user pressing a button. The UI renders
        from this, which is why an unconfigured method must arrive as
        ``available: false`` with a sentence, not as an absence.
        """
        statuses: list[MethodStatus] = []

        try:
            transport = self._resolve_otp_transport()
            note = None
            if not transport.delivers_to_handset:
                note = (
                    "Development transport: the code is written to the server log "
                    "instead of being sent by SMS."
                )
            statuses.append(
                MethodStatus(
                    method="phone",
                    available=True,
                    note=note,
                    parameters={
                        "otp_length": self._settings.auth_otp_length,
                        "otp_ttl_seconds": self._settings.auth_otp_ttl_seconds,
                        "resend_after_seconds": self._settings.auth_otp_resend_seconds,
                        "delivers_to_handset": transport.delivers_to_handset,
                        "default_country_code": self._settings.auth_default_country_code,
                    },
                )
            )
        except AuthNotConfigured as error:
            statuses.append(MethodStatus(method="phone", available=False, note=str(error)))

        try:
            self._resolve_google_verifier()
            statuses.append(
                MethodStatus(
                    method="google",
                    available=True,
                    # The client id is public by design: it is embedded in the page
                    # that starts the flow. The client *secret* is a different value
                    # and this flow never needs one.
                    parameters={"client_id": self._settings.auth_google_client_id},
                )
            )
        except AuthNotConfigured as error:
            statuses.append(MethodStatus(method="google", available=False, note=str(error)))

        return statuses

    # -- phone --------------------------------------------------------------
    async def request_code(self, session: Session, raw_phone: str) -> dict[str, object]:
        """Create and deliver a one-time code.

        Returns non-secret facts the UI needs to render the next step. It never
        returns the code, and it does not reveal whether the number already has an
        account - that would turn this endpoint into an account-existence oracle.
        """
        self._require_enabled()
        phone = self._normalise(raw_phone)
        transport = self._resolve_otp_transport()
        settings = self._settings
        now = _now()

        # Hourly ceiling per number. Protects the operator's SMS spend and stops the
        # endpoint being used to repeatedly message someone else's phone.
        window_start = now - dt.timedelta(hours=1)
        recent = session.execute(
            select(func.count())
            .select_from(OtpChallenge)
            .where(OtpChallenge.phone_e164 == phone)
            .where(OtpChallenge.created_at >= window_start)
        ).scalar_one()
        if recent >= settings.auth_otp_max_per_hour:
            raise AuthRateLimited(
                "Too many codes requested for this number. Please try again later."
            )

        # Resend cooldown, so a held-down button does not send a burst.
        latest = session.execute(
            select(OtpChallenge)
            .where(OtpChallenge.phone_e164 == phone)
            .order_by(OtpChallenge.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if latest is not None and settings.auth_otp_resend_seconds:
            created = _aware(latest.created_at)
            if created is not None:
                elapsed = (now - created).total_seconds()
                if elapsed < settings.auth_otp_resend_seconds:
                    wait = int(settings.auth_otp_resend_seconds - elapsed)
                    raise AuthRateLimited(
                        f"A code was just sent. Please wait {wait} seconds before "
                        "requesting another."
                    )

        # Any earlier live challenge for this number is retired, so exactly one code
        # is valid at a time. Otherwise a user who requests twice has two working
        # codes and the attempt limit applies to each separately.
        for stale in session.execute(
            select(OtpChallenge)
            .where(OtpChallenge.phone_e164 == phone)
            .where(OtpChallenge.consumed_at.is_(None))
        ).scalars():
            stale.consumed_at = now

        code = generate_otp(settings.auth_otp_length)
        salt = new_salt()
        expires_at = now + dt.timedelta(seconds=settings.auth_otp_ttl_seconds)
        challenge = OtpChallenge(
            phone_e164=phone,
            code_hash=hash_otp(code, salt, OTP_PBKDF2_ITERATIONS),
            code_salt=salt,
            iterations=OTP_PBKDF2_ITERATIONS,
            expires_at=expires_at,
            transport=transport.name,
        )
        session.add(challenge)
        session.flush()

        try:
            await transport.send(
                phone_e164=phone,
                code=code,
                ttl_seconds=settings.auth_otp_ttl_seconds,
            )
        except OtpDeliveryError as error:
            # The challenge is discarded: leaving an undeliverable code live would
            # consume the user's hourly allowance for a code they never received.
            session.delete(challenge)
            session.flush()
            raise AuthUnavailable(str(error)) from error

        session.commit()
        logger.info(
            "otp challenge issued",
            extra={"phone": mask_phone(phone), "transport": transport.name},
        )
        return {
            "phone_masked": mask_phone(phone),
            "expires_at": expires_at.isoformat(),
            "otp_length": settings.auth_otp_length,
            "resend_after_seconds": settings.auth_otp_resend_seconds,
            "delivers_to_handset": transport.delivers_to_handset,
        }

    def verify_code(self, session: Session, raw_phone: str, code: str) -> IssuedSession:
        """Check a code and, on success, sign the user in.

        Deliberately synchronous: no network is involved, only a slow hash.
        """
        self._require_enabled()
        phone = self._normalise(raw_phone)
        now = _now()

        challenge = session.execute(
            select(OtpChallenge)
            .where(OtpChallenge.phone_e164 == phone)
            .where(OtpChallenge.consumed_at.is_(None))
            .order_by(OtpChallenge.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()

        # No live challenge, or an expired one, is reported the same way as a wrong
        # code. Saying "that number has no pending code" confirms which numbers are
        # mid-flow.
        if challenge is None:
            raise AuthInvalidCredential("No pending verification for this number.")

        expires_at = _aware(challenge.expires_at)
        if expires_at is not None and expires_at <= now:
            challenge.consumed_at = now
            session.commit()
            raise AuthInvalidCredential("That code has expired.")

        if challenge.attempts >= self._settings.auth_otp_max_attempts:
            challenge.consumed_at = now
            session.commit()
            raise AuthRateLimited("Too many incorrect attempts. Request a new code.")

        if not verify_otp(
            (code or "").strip(),
            code_hash=challenge.code_hash,
            salt=challenge.code_salt,
            iterations=challenge.iterations,
        ):
            challenge.attempts += 1
            # Burn the challenge on the final failure rather than leaving a row that
            # rejects everything: the next request should start cleanly.
            if challenge.attempts >= self._settings.auth_otp_max_attempts:
                challenge.consumed_at = now
            session.commit()
            logger.info(
                "otp verification failed",
                extra={"phone": mask_phone(phone), "attempts": challenge.attempts},
            )
            raise AuthInvalidCredential("That code is not correct.")

        challenge.consumed_at = now
        identity = VerifiedIdentity(provider=AuthProvider.PHONE, subject=phone)
        issued = self._sign_in(session, identity)
        session.commit()
        logger.info("phone sign-in completed", extra={"phone": mask_phone(phone)})
        return issued

    # -- google -------------------------------------------------------------
    async def sign_in_with_google(self, session: Session, credential: str) -> IssuedSession:
        """Verify a Google ID token and sign the user in."""
        self._require_enabled()
        verifier = self._resolve_google_verifier()
        try:
            identity = await verifier.verify(credential)
        except IdentityVerificationError as error:
            message = str(error)
            # An unreachable verifier is an outage, not a bad credential, and the UI
            # should invite a retry rather than blame the user.
            if "reach" in message.lower() or "unreadable" in message.lower():
                raise AuthUnavailable(message) from error
            raise AuthInvalidCredential(message) from error

        issued = self._sign_in(session, identity)
        session.commit()
        logger.info("google sign-in completed", extra={"subject_present": bool(identity.subject)})
        return issued

    # -- sessions -----------------------------------------------------------
    def resolve_session(self, session: Session, token: str) -> User:
        """Return the user behind a bearer token, or raise.

        Also refreshes ``last_seen_at``, which is the only write an authenticated
        read performs.
        """
        self._require_enabled()
        if not token or not token.strip():
            raise AuthSessionInvalid("No session token supplied.")

        row = session.execute(
            select(AuthSession).where(
                AuthSession.token_sha256 == hash_session_token(token.strip())
            )
        ).scalar_one_or_none()
        if row is None:
            raise AuthSessionInvalid("Unknown session.")
        if row.revoked_at is not None:
            raise AuthSessionInvalid("Session has been signed out.")

        now = _now()
        expires_at = _aware(row.expires_at)
        if expires_at is not None and expires_at <= now:
            raise AuthSessionInvalid("Session has expired.")

        row.last_seen_at = now
        row.user.last_seen_at = now
        session.commit()
        return row.user

    def revoke_session(self, session: Session, token: str) -> None:
        """Sign out. Idempotent: an unknown token is not an error.

        Logout that fails is worse than logout that over-succeeds, and refusing to
        clear an already-invalid session would leave a user stuck with a token the
        browser still holds.
        """
        if not token or not token.strip():
            return
        row = session.execute(
            select(AuthSession).where(
                AuthSession.token_sha256 == hash_session_token(token.strip())
            )
        ).scalar_one_or_none()
        if row is None or row.revoked_at is not None:
            return
        row.revoked_at = _now()
        session.commit()

    # -- internals ----------------------------------------------------------
    def _require_enabled(self) -> None:
        if not self._settings.auth_enabled:
            raise AuthDisabled("Authentication is disabled by configuration.")

    def _normalise(self, raw_phone: str) -> str:
        try:
            return normalise_phone(raw_phone, self._settings.auth_default_country_code)
        except PhoneNumberInvalid as error:
            # Surfaced as an invalid credential rather than a 422, so the login form
            # shows it beside the field like any other rejected entry.
            raise AuthInvalidCredential(str(error)) from error

    def _resolve_otp_transport(self) -> OtpTransportBase:
        return self._otp_transport_override or _build_otp_transport(self._settings)

    def _resolve_google_verifier(self) -> IdentityTokenVerifier:
        return self._google_verifier_override or _build_google_verifier(self._settings)

    def _sign_in(self, session: Session, identity: VerifiedIdentity) -> IssuedSession:
        """Find or create the account for a proven identity, then mint a session."""
        now = _now()
        existing = session.execute(
            select(UserIdentity)
            .where(UserIdentity.provider == str(identity.provider))
            .where(UserIdentity.subject == identity.subject)
        ).scalar_one_or_none()

        if existing is None:
            user = User(display_name=identity.display_name, last_seen_at=now)
            session.add(user)
            session.flush()
            existing = UserIdentity(
                user_id=user.id,
                provider=str(identity.provider),
                subject=identity.subject,
                email=identity.email,
                email_verified=identity.email_verified,
                last_used_at=now,
            )
            session.add(existing)
        else:
            user = existing.user
            existing.last_used_at = now
            # Refresh only what the provider actually reported, so a later sign-in
            # with a narrower scope cannot blank out a name already on file.
            if identity.email is not None:
                existing.email = identity.email
                existing.email_verified = identity.email_verified
            if identity.display_name:
                user.display_name = identity.display_name
            user.last_seen_at = now

        if not user.is_active:
            raise AuthInvalidCredential("This account is not active.")

        token = new_session_token()
        expires_at = now + dt.timedelta(hours=self._settings.auth_session_ttl_hours)
        session.add(
            AuthSession(
                user_id=user.id,
                token_sha256=hash_session_token(token),
                issued_via=str(identity.provider),
                expires_at=expires_at,
                last_seen_at=now,
            )
        )
        session.flush()
        return IssuedSession(
            token=token, expires_at=expires_at.isoformat(), provider=identity.provider
        )


def get_auth_service(settings: Settings | None = None) -> AuthService:
    """Build a service instance.

    Not cached, for the same reason the care service is not: it holds no expensive
    state, and constructing per request means a configuration change takes effect on
    reload rather than needing a restart.
    """
    return AuthService(settings)


__all__ = [
    "AuthDisabled",
    "AuthInvalidCredential",
    "AuthNotConfigured",
    "AuthRateLimited",
    "AuthService",
    "AuthSessionInvalid",
    "AuthUnavailable",
    "get_auth_service",
]
