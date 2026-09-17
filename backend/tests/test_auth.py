"""Authentication tests.

No network. Both providers are injected as stubs, which is what makes the parts
worth testing - the attempt counting, the rate limits, the single-use rule -
testable at all.

Coroutines are driven with ``asyncio.run`` rather than an async marker: this project
pins no async pytest plugin, so ``@pytest.mark.asyncio`` would silently skip.

The two most important tests in this file are at the bottom. They assert that
``assessments`` has no ``user_id`` column and that the auth package imports no
clinical model. Everything else here is correctness; those two are the design
property, and it is the kind that erodes one convenient join at a time.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
from pathlib import Path

import pytest

from app.auth.models import (
    AuthProvider,
    PhoneNumberInvalid,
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
    IdentityVerificationError,
    LogOtpTransport,
    OtpDeliveryError,
    OtpTransportBase,
)
from app.auth.service import (
    AuthDisabled,
    AuthInvalidCredential,
    AuthNotConfigured,
    AuthRateLimited,
    AuthService,
    AuthSessionInvalid,
)
from app.db.models import AuthSession, OtpChallenge, User, UserIdentity

AUTH_DIR = Path(__file__).resolve().parents[1] / "app" / "auth"


# ---------------------------------------------------------------------------
# Stubs
# ---------------------------------------------------------------------------
class CapturingTransport(OtpTransportBase):
    """Records what would have been sent, so a test can read the code."""

    name = "capturing"
    delivers_to_handset = True

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send(self, *, phone_e164: str, code: str, ttl_seconds: int) -> None:
        self.sent.append((phone_e164, code))

    @property
    def last_code(self) -> str:
        return self.sent[-1][1]


class FailingTransport(OtpTransportBase):
    name = "failing"
    delivers_to_handset = True

    async def send(self, *, phone_e164: str, code: str, ttl_seconds: int) -> None:
        raise OtpDeliveryError("provider is down")


class StubGoogleVerifier:
    """Returns a fixed identity, or raises."""

    name = "google"

    def __init__(self, identity=None, error: Exception | None = None) -> None:
        self._identity = identity
        self._error = error

    async def verify(self, token: str):
        if self._error is not None:
            raise self._error
        return self._identity


@pytest.fixture
def auth_settings(settings):
    """Settings with authentication on and the injectable transports in play."""
    return settings.model_copy(
        update={
            "auth_enabled": True,
            "auth_otp_length": 6,
            "auth_otp_ttl_seconds": 300,
            "auth_otp_max_attempts": 3,
            "auth_otp_max_per_hour": 5,
            "auth_otp_resend_seconds": 0,
            "auth_default_country_code": None,
            "auth_google_client_id": None,
        }
    )


@pytest.fixture(autouse=True)
def _clean_auth_tables(db_session):
    """Drop identity rows between tests.

    The service commits, and the SQLite file is session-scoped, so without this a
    rate-limit counter from one test would fail the next one.
    """
    for model in (AuthSession, UserIdentity, OtpChallenge, User):
        db_session.query(model).delete()
    db_session.commit()
    yield
    for model in (AuthSession, UserIdentity, OtpChallenge, User):
        db_session.query(model).delete()
    db_session.commit()


def _service(auth_settings, transport=None, google=None) -> AuthService:
    return AuthService(auth_settings, otp_transport=transport, google_verifier=google)


# ---------------------------------------------------------------------------
# Phone normalisation
# ---------------------------------------------------------------------------
class TestPhoneNormalisation:
    def test_international_form_survives_human_spacing(self):
        # All four are the same number written the way people actually write it.
        for written in ("+919876543210", "+91 98765 43210", "+91-98765-43210", "+91 (98765) 43210"):
            assert normalise_phone(written) == "+919876543210"

    def test_double_zero_prefix_is_international(self):
        assert normalise_phone("0091 98765 43210") == "+919876543210"

    def test_local_number_is_rejected_when_no_country_code_is_configured(self):
        # Deliberate: guessing a country from a bare ten-digit number would be
        # inventing information about the user.
        with pytest.raises(PhoneNumberInvalid, match="international form"):
            normalise_phone("9876543210")

    def test_local_number_uses_the_configured_country_code(self):
        assert normalise_phone("9876543210", "+91") == "+919876543210"

    def test_trunk_zero_is_dropped_for_a_local_number(self):
        assert normalise_phone("09876543210", "+91") == "+919876543210"

    def test_too_short_and_too_long_are_rejected(self):
        with pytest.raises(PhoneNumberInvalid):
            normalise_phone("+1234")
        with pytest.raises(PhoneNumberInvalid):
            normalise_phone("+1234567890123456")

    def test_letters_are_rejected(self):
        with pytest.raises(PhoneNumberInvalid):
            normalise_phone("+91987654abcd")

    def test_empty_is_rejected(self):
        with pytest.raises(PhoneNumberInvalid):
            normalise_phone("   ")

    def test_mask_keeps_only_the_country_code_and_last_four(self):
        masked = mask_phone("+919876543210")
        assert masked == "+91******3210"
        # The point of masking: the full number must not be recoverable.
        assert "98765" not in masked


# ---------------------------------------------------------------------------
# Hashing primitives
# ---------------------------------------------------------------------------
class TestHashing:
    def test_generated_codes_are_the_requested_length_and_numeric(self):
        for _ in range(50):
            code = generate_otp(6)
            assert len(code) == 6
            assert code.isdigit()

    def test_codes_are_strings_so_a_leading_zero_survives(self):
        # An integer column would turn 012345 into a five-digit code.
        assert isinstance(generate_otp(6), str)

    def test_the_same_code_hashes_differently_under_different_salts(self):
        # Without per-row salt, one rainbow table covers every stored code.
        code = "123456"
        assert hash_otp(code, new_salt(), 1000) != hash_otp(code, new_salt(), 1000)

    def test_verify_accepts_the_right_code_and_rejects_the_wrong_one(self):
        salt = new_salt()
        stored = hash_otp("123456", salt, 1000)
        assert verify_otp("123456", code_hash=stored, salt=salt, iterations=1000)
        assert not verify_otp("123457", code_hash=stored, salt=salt, iterations=1000)

    def test_session_tokens_are_unique_and_stored_only_as_a_digest(self):
        first, second = new_session_token(), new_session_token()
        assert first != second
        digest = hash_session_token(first)
        assert digest != first
        assert len(digest) == 64
        assert hash_session_token(first) == digest


# ---------------------------------------------------------------------------
# The disabled default
# ---------------------------------------------------------------------------
class TestDisabledByDefault:
    def test_authentication_is_off_unless_switched_on(self, settings):
        # The safe default for a research prototype: no identifiers are collected
        # unless an operator deliberately opts in.
        assert settings.auth_enabled is False

    def test_every_entry_point_refuses_while_disabled(self, settings, db_session):
        service = AuthService(settings, otp_transport=CapturingTransport())
        with pytest.raises(AuthDisabled):
            asyncio.run(service.request_code(db_session, "+919876543210"))
        with pytest.raises(AuthDisabled):
            service.verify_code(db_session, "+919876543210", "123456")
        with pytest.raises(AuthDisabled):
            service.resolve_session(db_session, "anything")


# ---------------------------------------------------------------------------
# Phone sign-in
# ---------------------------------------------------------------------------
class TestPhoneSignIn:
    def test_request_code_never_returns_the_code(self, auth_settings, db_session):
        transport = CapturingTransport()
        result = asyncio.run(
            _service(auth_settings, transport).request_code(db_session, "+919876543210")
        )
        assert result["phone_masked"] == "+91******3210"
        # The code exists, but only on the handset and in the hash.
        rendered = str(result)
        assert transport.last_code not in rendered

    def test_the_code_is_not_stored_in_plaintext(self, auth_settings, db_session):
        transport = CapturingTransport()
        asyncio.run(_service(auth_settings, transport).request_code(db_session, "+919876543210"))
        row = db_session.query(OtpChallenge).one()
        code = transport.last_code
        assert code not in row.code_hash
        assert code not in row.code_salt
        assert row.iterations >= 100_000

    def test_a_correct_code_creates_an_account_and_a_session(self, auth_settings, db_session):
        transport = CapturingTransport()
        service = _service(auth_settings, transport)
        asyncio.run(service.request_code(db_session, "+919876543210"))

        issued = service.verify_code(db_session, "+919876543210", transport.last_code)
        assert issued.provider is AuthProvider.PHONE
        assert issued.token

        user = service.resolve_session(db_session, issued.token)
        assert user.is_active
        identity = db_session.query(UserIdentity).one()
        assert identity.provider == "phone"
        assert identity.subject == "+919876543210"
        # A phone identity carries no email; nothing invents one.
        assert identity.email is None

    def test_a_code_cannot_be_used_twice(self, auth_settings, db_session):
        transport = CapturingTransport()
        service = _service(auth_settings, transport)
        asyncio.run(service.request_code(db_session, "+919876543210"))
        code = transport.last_code

        service.verify_code(db_session, "+919876543210", code)
        with pytest.raises(AuthInvalidCredential):
            service.verify_code(db_session, "+919876543210", code)

    def test_wrong_codes_are_counted_and_the_challenge_burns_out(
        self, auth_settings, db_session
    ):
        transport = CapturingTransport()
        service = _service(auth_settings, transport)
        asyncio.run(service.request_code(db_session, "+919876543210"))
        correct = transport.last_code
        wrong = "000000" if correct != "000000" else "111111"

        for _ in range(auth_settings.auth_otp_max_attempts - 1):
            with pytest.raises(AuthInvalidCredential):
                service.verify_code(db_session, "+919876543210", wrong)

        # The final wrong guess burns the challenge...
        with pytest.raises(AuthInvalidCredential):
            service.verify_code(db_session, "+919876543210", wrong)
        # ...so even the correct code no longer works. A six-digit secret with
        # unlimited guesses is not a secret.
        with pytest.raises(AuthInvalidCredential):
            service.verify_code(db_session, "+919876543210", correct)

    def test_an_expired_code_is_refused(self, auth_settings, db_session):
        transport = CapturingTransport()
        service = _service(auth_settings, transport)
        asyncio.run(service.request_code(db_session, "+919876543210"))

        challenge = db_session.query(OtpChallenge).one()
        challenge.expires_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
        db_session.commit()

        with pytest.raises(AuthInvalidCredential):
            service.verify_code(db_session, "+919876543210", transport.last_code)

    def test_requesting_again_retires_the_previous_code(self, auth_settings, db_session):
        transport = CapturingTransport()
        service = _service(auth_settings, transport)
        asyncio.run(service.request_code(db_session, "+919876543210"))
        first = transport.last_code
        asyncio.run(service.request_code(db_session, "+919876543210"))

        # Exactly one code is live at a time, otherwise the attempt limit applies
        # per challenge instead of per number.
        with pytest.raises(AuthInvalidCredential):
            service.verify_code(db_session, "+919876543210", first)
        assert service.verify_code(db_session, "+919876543210", transport.last_code).token

    def test_resend_cooldown_is_enforced(self, auth_settings, db_session):
        cooled = auth_settings.model_copy(update={"auth_otp_resend_seconds": 60})
        transport = CapturingTransport()
        service = _service(cooled, transport)
        asyncio.run(service.request_code(db_session, "+919876543210"))
        with pytest.raises(AuthRateLimited, match="wait"):
            asyncio.run(service.request_code(db_session, "+919876543210"))

    def test_hourly_ceiling_is_enforced_per_number(self, auth_settings, db_session):
        transport = CapturingTransport()
        service = _service(auth_settings, transport)
        for _ in range(auth_settings.auth_otp_max_per_hour):
            asyncio.run(service.request_code(db_session, "+919876543210"))
        # Protects the operator's SMS spend, and stops the endpoint being used to
        # repeatedly message somebody else's phone.
        with pytest.raises(AuthRateLimited):
            asyncio.run(service.request_code(db_session, "+919876543210"))

    def test_an_undeliverable_code_does_not_consume_the_allowance(
        self, auth_settings, db_session
    ):
        service = _service(auth_settings, FailingTransport())
        with pytest.raises(Exception):
            asyncio.run(service.request_code(db_session, "+919876543210"))
        # No challenge row survives, so the user is not charged an attempt for a
        # code that was never sent.
        assert db_session.query(OtpChallenge).count() == 0

    def test_signing_in_twice_does_not_create_a_second_account(
        self, auth_settings, db_session
    ):
        transport = CapturingTransport()
        service = _service(auth_settings, transport)
        for _ in range(2):
            asyncio.run(service.request_code(db_session, "+919876543210"))
            service.verify_code(db_session, "+919876543210", transport.last_code)

        assert db_session.query(User).count() == 1
        assert db_session.query(UserIdentity).count() == 1
        assert db_session.query(AuthSession).count() == 2

    def test_differently_written_numbers_are_one_account(self, auth_settings, db_session):
        transport = CapturingTransport()
        service = _service(auth_settings, transport)
        asyncio.run(service.request_code(db_session, "+919876543210"))
        service.verify_code(db_session, "+919876543210", transport.last_code)
        # Same number, spaced. Normalisation is why this is not a second account.
        asyncio.run(service.request_code(db_session, "+91 98765 43210"))
        service.verify_code(db_session, "0091 98765 43210", transport.last_code)

        assert db_session.query(User).count() == 1


# ---------------------------------------------------------------------------
# The development transport
# ---------------------------------------------------------------------------
class TestLogTransport:
    def test_it_refuses_to_exist_in_production(self):
        # A code in a log file has not been delivered to anyone, so a login screen
        # backed by this transport would appear to work and not.
        with pytest.raises(OtpDeliveryError, match="production"):
            LogOtpTransport(is_production=True)

    def test_it_reports_that_it_does_not_reach_a_handset(self):
        assert LogOtpTransport(is_production=False).delivers_to_handset is False

    def test_it_masks_the_number_while_logging_the_code(self):
        # A handler attached straight to the module logger rather than `caplog`.
        # `configure_logging` clears the root handlers whenever the app is built, so
        # caplog's handler disappears partway through a full suite run and this test
        # passes alone but fails in company.
        captured: list[logging.LogRecord] = []

        class Collector(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                captured.append(record)

        logger = logging.getLogger("app.auth.providers")
        handler = Collector(level=logging.DEBUG)
        # Alembic's env.py calls logging.config.fileConfig, which disables every
        # logger that already existed and is not named in alembic.ini. The migration
        # fixture runs before this test, so this module's logger arrives disabled and
        # emits nothing. Harmless in the application, where migrations are a separate
        # process, but it silences this assertion.
        was_disabled = logger.disabled
        logger.disabled = False
        logger.setLevel(logging.DEBUG)
        logger.addHandler(handler)
        try:
            transport = LogOtpTransport(is_production=False)
            asyncio.run(
                transport.send(phone_e164="+919876543210", code="123456", ttl_seconds=300)
            )
        finally:
            logger.removeHandler(handler)
            logger.disabled = was_disabled
            logger.setLevel(logging.NOTSET)

        record = next(r for r in captured if "development OTP transport" in r.getMessage())
        # The code is readable on purpose - that is the whole feature. The contact
        # detail is not, because a log file is not the place for one.
        assert record.code == "123456"
        assert record.phone == "+91******3210"


# ---------------------------------------------------------------------------
# Google
# ---------------------------------------------------------------------------
class TestGoogleVerification:
    @staticmethod
    def _claims(**overrides):
        base = {
            "aud": "client-123.apps.googleusercontent.com",
            "iss": "https://accounts.google.com",
            "exp": int((dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5)).timestamp()),
            "sub": "google-subject-1",
            "email": "person@example.com",
            "email_verified": "true",
            "name": "A Person",
        }
        base.update(overrides)
        return base

    def _verifier(self):
        return GoogleTokenVerifier(client_id="client-123.apps.googleusercontent.com")

    def test_valid_claims_produce_an_identity(self):
        identity = self._verifier()._identity_from_claims(self._claims())
        assert identity.provider is AuthProvider.GOOGLE
        assert identity.subject == "google-subject-1"
        assert identity.email == "person@example.com"
        assert identity.display_name == "A Person"

    def test_a_token_for_another_application_is_rejected(self):
        # The classic ID-token bug: without an audience check, a token minted for
        # any other Google client can be replayed here.
        with pytest.raises(IdentityVerificationError, match="another application"):
            self._verifier()._identity_from_claims(self._claims(aud="someone-else"))

    def test_a_token_from_another_issuer_is_rejected(self):
        with pytest.raises(IdentityVerificationError, match="not issued by Google"):
            self._verifier()._identity_from_claims(self._claims(iss="https://evil.example"))

    def test_an_expired_token_is_rejected_locally(self):
        # Checked here as well as by Google, so a change in their endpoint's
        # behaviour cannot become a silent bypass.
        stale = int((dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)).timestamp())
        with pytest.raises(IdentityVerificationError, match="expired"):
            self._verifier()._identity_from_claims(self._claims(exp=stale))

    def test_a_token_without_a_subject_is_rejected(self):
        with pytest.raises(IdentityVerificationError, match="account identifier"):
            self._verifier()._identity_from_claims(self._claims(sub=""))

    def test_an_unverified_email_is_not_recorded(self):
        identity = self._verifier()._identity_from_claims(
            self._claims(email_verified="false")
        )
        # An unverified address is not an identity claim; storing it would let
        # anyone register somebody else's email.
        assert identity.email is None
        assert identity.email_verified is False

    def test_google_sign_in_creates_one_account_per_subject(self, auth_settings, db_session):
        from app.auth.models import VerifiedIdentity

        identity = VerifiedIdentity(
            provider=AuthProvider.GOOGLE,
            subject="google-subject-1",
            email="person@example.com",
            email_verified=True,
            display_name="A Person",
        )
        service = _service(auth_settings, google=StubGoogleVerifier(identity))

        first = asyncio.run(service.sign_in_with_google(db_session, "token"))
        second = asyncio.run(service.sign_in_with_google(db_session, "token"))

        assert first.token != second.token
        assert db_session.query(User).count() == 1
        assert db_session.query(User).one().display_name == "A Person"

    def test_google_is_reported_unavailable_without_a_client_id(self, auth_settings):
        statuses = {status.method: status for status in _service(auth_settings).methods()}
        google = statuses["google"]
        assert google.available is False
        # The UI shows this sentence instead of a button that fails on click.
        assert "AUTH_GOOGLE_CLIENT_ID" in (google.note or "")

    def test_a_configured_client_id_is_reported_to_the_browser(self, auth_settings):
        configured = auth_settings.model_copy(
            update={"auth_google_client_id": "client-123.apps.googleusercontent.com"}
        )
        statuses = {status.method: status for status in _service(configured).methods()}
        assert statuses["google"].available is True
        # Public by design: it is embedded in the page that starts the flow. A client
        # *secret* is a different value and this flow never needs one.
        assert statuses["google"].parameters["client_id"] == "client-123.apps.googleusercontent.com"


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------
class TestSessions:
    def _signed_in(self, auth_settings, db_session):
        transport = CapturingTransport()
        service = _service(auth_settings, transport)
        asyncio.run(service.request_code(db_session, "+919876543210"))
        issued = service.verify_code(db_session, "+919876543210", transport.last_code)
        return service, issued

    def test_an_unknown_token_is_refused(self, auth_settings, db_session):
        service = _service(auth_settings)
        with pytest.raises(AuthSessionInvalid):
            service.resolve_session(db_session, "not-a-real-token")

    def test_logout_revokes_immediately(self, auth_settings, db_session):
        service, issued = self._signed_in(auth_settings, db_session)
        service.revoke_session(db_session, issued.token)
        # Revocable rows rather than self-contained tokens, precisely so that this
        # takes effect now instead of at expiry.
        with pytest.raises(AuthSessionInvalid):
            service.resolve_session(db_session, issued.token)

    def test_logout_is_idempotent(self, auth_settings, db_session):
        service, issued = self._signed_in(auth_settings, db_session)
        service.revoke_session(db_session, issued.token)
        service.revoke_session(db_session, issued.token)
        service.revoke_session(db_session, "never-existed")

    def test_an_expired_session_is_refused(self, auth_settings, db_session):
        service, issued = self._signed_in(auth_settings, db_session)
        row = db_session.query(AuthSession).one()
        row.expires_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
        db_session.commit()
        with pytest.raises(AuthSessionInvalid):
            service.resolve_session(db_session, issued.token)

    def test_the_token_is_never_stored(self, auth_settings, db_session):
        _, issued = self._signed_in(auth_settings, db_session)
        row = db_session.query(AuthSession).one()
        assert row.token_sha256 != issued.token
        assert hash_session_token(issued.token) == row.token_sha256


# ---------------------------------------------------------------------------
# HTTP surface
# ---------------------------------------------------------------------------
class TestAuthRoutes:
    def test_capabilities_reports_disabled_without_erroring(self, client, api):
        # "Disabled" is an answer the UI needs, not a failure.
        response = client.get(f"{api}/auth/capabilities")
        assert response.status_code == 200
        body = response.json()
        assert body["enabled"] is False
        assert body["methods"] == []
        assert "pseudonymous" in body["privacy_note"]

    def test_session_is_200_and_anonymous_without_a_token(self, client, api):
        # A 401 on every anonymous page load would be noise for a normal condition.
        response = client.get(f"{api}/auth/session")
        assert response.status_code == 200
        assert response.json() == {"authenticated": False, "user": None}

    def test_logout_always_succeeds(self, client, api):
        assert client.post(f"{api}/auth/logout").status_code == 204
        assert (
            client.post(
                f"{api}/auth/logout", headers={"Authorization": "Bearer nonsense"}
            ).status_code
            == 204
        )

    def test_signing_in_while_disabled_is_a_503_with_a_stable_code(self, client, api):
        response = client.post(f"{api}/auth/phone/request-code", json={"phone": "+919876543210"})
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "auth_disabled"

    def test_full_phone_flow_over_http(self, client, api, settings, auth_settings, db_session):
        from app.api.deps import get_settings_dep
        from app.auth.service import get_auth_service

        transport = CapturingTransport()
        client.app.dependency_overrides[get_settings_dep] = lambda: auth_settings

        # The transport is the one piece that must not be real in a test, so it is
        # injected by overriding the service factory the routes call.
        import app.api.routes.auth as auth_routes

        original = auth_routes.get_auth_service
        auth_routes.get_auth_service = lambda s=None: AuthService(
            auth_settings, otp_transport=transport
        )
        try:
            requested = client.post(
                f"{api}/auth/phone/request-code", json={"phone": "+919876543210"}
            )
            assert requested.status_code == 200
            # The response tells the UI what it needs and no more.
            assert requested.json()["phone_masked"] == "+91******3210"
            assert transport.last_code not in requested.text

            wrong = client.post(
                f"{api}/auth/phone/verify",
                json={"phone": "+919876543210", "code": "999999"},
            )
            if wrong.status_code != 401:  # a 1-in-10^6 collision with the real code
                pytest.skip("generated code collided with the deliberate wrong guess")
            assert wrong.json()["error"]["code"] == "auth_invalid_credential"

            verified = client.post(
                f"{api}/auth/phone/verify",
                json={"phone": "+919876543210", "code": transport.last_code},
            )
            assert verified.status_code == 200
            body = verified.json()
            assert body["issued_via"] == "phone"
            assert body["user"]["methods"] == ["phone"]
            # The account payload carries no phone number and no clinical data.
            assert "phone" not in body["user"]
            assert "+919876543210" not in verified.text

            token = body["token"]
            session_response = client.get(
                f"{api}/auth/session", headers={"Authorization": f"Bearer {token}"}
            )
            assert session_response.status_code == 200
            assert session_response.json()["authenticated"] is True

            assert (
                client.post(
                    f"{api}/auth/logout", headers={"Authorization": f"Bearer {token}"}
                ).status_code
                == 204
            )
            after = client.get(
                f"{api}/auth/session", headers={"Authorization": f"Bearer {token}"}
            )
            assert after.json()["authenticated"] is False
        finally:
            auth_routes.get_auth_service = original
            client.app.dependency_overrides.pop(get_settings_dep, None)
            assert get_auth_service is not None  # import is used

    def test_a_malformed_authorization_header_is_treated_as_anonymous(self, client, api):
        for header in ("", "Bearer", "Basic abc", "Token abc"):
            response = client.get(f"{api}/auth/session", headers={"Authorization": header})
            assert response.status_code == 200
            assert response.json()["authenticated"] is False


# ---------------------------------------------------------------------------
# The design property
# ---------------------------------------------------------------------------
class TestIdentityStaysSeparateFromClinicalData:
    """Sign-in decides who may use the application, not whose symptoms these are."""

    def test_assessments_have_no_user_column(self):
        from app.db.models import Assessment

        columns = set(Assessment.__table__.columns.keys())
        offenders = {name for name in columns if "user" in name or "account" in name}
        assert offenders == set(), (
            "assessments gained an identity column. That converts a pseudonymous "
            "research record into identified health data, which is a decision to "
            "make deliberately and document, not a convenient join."
        )

    def test_no_clinical_model_is_reachable_from_the_auth_package(self):
        clinical = (
            "Assessment",
            "AssessmentDecision",
            "AssessmentEntity",
            "AssessmentSymptom",
            "KnowledgeDocument",
            "TerminologyConcept",
            "DecisionRuleset",
        )
        for path in sorted(AUTH_DIR.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            imports = "\n".join(
                line for line in source.splitlines() if re.match(r"\s*(from|import)\s", line)
            )
            for name in clinical:
                assert name not in imports, f"{path.name} imports the clinical model {name}"

    def test_the_user_payload_exposes_no_identifiers(self):
        from app.schemas.auth import UserOut

        fields = set(UserOut.model_fields)
        # `methods` says *how* the account signs in; it must not carry the phone
        # number or the Google subject back to the client.
        assert "phone" not in fields
        assert "subject" not in fields
        assert "email" not in fields
