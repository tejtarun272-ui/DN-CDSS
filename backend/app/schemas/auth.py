"""Request and response contracts for authentication.

Two shaping rules run through all of these:

* **Never echo a secret.** No schema here carries a one-time code, a session token
  belonging to somebody else, or a Twilio credential. The token is returned exactly
  once, by the endpoint that mints it.
* **Never echo a full phone number.** Responses carry ``phone_masked``. The server
  knows the number; the response body, which ends up in browser memory and possibly
  in a proxy log, does not need it.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class AuthMethodOut(BaseModel):
    """Whether one sign-in method can be completed on this server."""

    model_config = ConfigDict(extra="forbid")

    method: str = Field(description="`phone` or `google`.")
    available: bool = Field(description="False when configuration is missing.")
    note: str | None = Field(
        default=None,
        description="Plain-language reason an unavailable method cannot be used.",
    )
    parameters: dict[str, object] = Field(
        default_factory=dict,
        description=(
            "Non-secret values the browser needs, such as a Google OAuth client id "
            "or the expected code length. Never a client secret."
        ),
    )


class AuthCapabilitiesResponse(BaseModel):
    """What the UI must know before it renders a sign-in screen at all."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(description="False when AUTH_ENABLED is off.")
    methods: list[AuthMethodOut]
    session_ttl_hours: int
    privacy_note: str


class PhoneCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Loose on input, strict in the service. Accepting spaces and brackets and
    # normalising server-side is kinder than rejecting a number a user typed the way
    # they would write it down, and normalisation has to happen server-side anyway
    # so that one number cannot hold several concurrent challenges.
    phone: str = Field(min_length=4, max_length=32, description="Phone number in any common form.")


class PhoneCodeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone_masked: str = Field(description="e.g. `+91******3210`.")
    expires_at: str
    otp_length: int
    resend_after_seconds: int
    delivers_to_handset: bool = Field(
        description=(
            "False when the development transport is in use, i.e. the code was "
            "written to the server log rather than sent by SMS. The UI must say so."
        )
    )


class PhoneVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone: str = Field(min_length=4, max_length=32)
    code: str = Field(min_length=4, max_length=10)


class GoogleSignInRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    credential: str = Field(
        min_length=16,
        max_length=8192,
        description="The ID token from Google Identity Services.",
    )


class UserOut(BaseModel):
    """The signed-in account, as the UI is allowed to see it.

    Contains no clinical data, because there is no link between a user and an
    assessment to expose.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    display_name: str | None = None
    #: Sign-in methods on the account, e.g. `["phone"]`. Not the identifiers.
    methods: list[str] = Field(default_factory=list)
    created_at: str
    last_seen_at: str | None = None


class SessionResponse(BaseModel):
    """Returned by the endpoints that mint a session."""

    model_config = ConfigDict(extra="forbid")

    #: Returned exactly once, by this response. Only its hash is stored.
    token: str
    expires_at: str
    issued_via: str
    user: UserOut


class CurrentSessionResponse(BaseModel):
    """Returned when the client asks who it currently is."""

    model_config = ConfigDict(extra="forbid")

    authenticated: bool
    user: UserOut | None = None


__all__ = [
    "AuthCapabilitiesResponse",
    "AuthMethodOut",
    "CurrentSessionResponse",
    "GoogleSignInRequest",
    "PhoneCodeRequest",
    "PhoneCodeResponse",
    "PhoneVerifyRequest",
    "SessionResponse",
    "UserOut",
]
