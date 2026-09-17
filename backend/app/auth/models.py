"""Value objects, phone normalisation and the hashing primitives.

Pure functions and frozen dataclasses only: no database, no network, no settings
lookups. That makes every rule in this module directly testable, which matters
because these are the parts where a quiet mistake becomes a security bug.
"""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import secrets
from enum import StrEnum
from typing import Any

#: PBKDF2 rounds for one-time codes.
#:
#: A six-digit code has a million possible values. An unsalted SHA-256 of one is
#: reversible in well under a second, so hashing it with a fast digest would be
#: security theatre. This cost makes an exhaustive search of the space take hours
#: per row rather than milliseconds, while a single legitimate verification stays
#: imperceptible. Stored per row so the factor can be raised later without
#: invalidating live challenges.
OTP_PBKDF2_ITERATIONS = 210_000

#: Bytes of entropy in a session token. 32 bytes is 256 bits: not guessable, and
#: therefore safe to store as a plain SHA-256 digest.
SESSION_TOKEN_BYTES = 32


class AuthProvider(StrEnum):
    """How a user proved who they are."""

    PHONE = "phone"
    GOOGLE = "google"


class PhoneNumberInvalid(ValueError):
    """The submitted phone number is not usable."""


@dataclasses.dataclass(frozen=True, slots=True)
class VerifiedIdentity:
    """A successfully proven identity, before any database work.

    ``email`` is present only when the provider reported it **verified**. An
    unverified email is not an identity claim, and treating it as one would let
    anyone register someone else's address.
    """

    provider: AuthProvider
    subject: str
    email: str | None = None
    email_verified: bool = False
    display_name: str | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class IssuedSession:
    """A minted session. ``token`` is returned once and never stored."""

    token: str
    expires_at: str
    provider: AuthProvider


def normalise_phone(raw: str, default_country_code: str | None = None) -> str:
    """Return a phone number in E.164 form, or raise :class:`PhoneNumberInvalid`.

    Deliberately strict and deliberately small. A full phone-number library brings
    a large data table and monthly updates for a gain this application does not
    need: it never formats numbers for display and never infers a carrier or region.
    All it needs is one canonical spelling per number, so that ``+91 98765 43210``,
    ``+919876543210`` and ``09876543210`` cannot hold three separate challenges.

    Rules:

    * spaces, hyphens, brackets and dots are separators and are discarded;
    * a leading ``+`` marks a number already in international form;
    * a leading ``00`` is the other common way to write that, and is converted;
    * anything else is a local number and needs ``AUTH_DEFAULT_COUNTRY_CODE``. If
      that is unset the number is rejected with an explanation, rather than a
      country being assumed on the user's behalf;
    * the result must be 8 to 15 digits, the range E.164 permits.
    """
    if not raw or not raw.strip():
        raise PhoneNumberInvalid("Enter a phone number.")

    cleaned = "".join(character for character in raw if character not in " -()./\u00a0")
    if not cleaned:
        raise PhoneNumberInvalid("Enter a phone number.")

    if cleaned.startswith("+"):
        digits = cleaned[1:]
    elif cleaned.startswith("00"):
        digits = cleaned[2:]
    else:
        # A local number. Discard a single trunk-prefix zero, which is how local
        # numbers are written in most of the world including India.
        local = cleaned.lstrip("0") if cleaned.startswith("0") else cleaned
        if not local.isdigit():
            raise PhoneNumberInvalid("A phone number may contain only digits.")
        if not default_country_code:
            raise PhoneNumberInvalid(
                "Enter the number in international form, starting with your country "
                "code, for example +919876543210."
            )
        digits = f"{default_country_code.lstrip('+')}{local}"

    if not digits.isdigit():
        raise PhoneNumberInvalid("A phone number may contain only digits.")
    if not 8 <= len(digits) <= 15:
        raise PhoneNumberInvalid(
            "That does not look like a complete phone number. Include your country "
            "code, for example +919876543210."
        )
    return f"+{digits}"


def mask_phone(phone_e164: str) -> str:
    """Redact the middle of a number for logs and UI echoes.

    ``+919876543210`` becomes ``+91******3210``. Enough to confirm which number a
    code went to, not enough to be a contact detail sitting in a log file.
    """
    if len(phone_e164) <= 7:
        return "*" * len(phone_e164)
    return f"{phone_e164[:3]}{'*' * (len(phone_e164) - 7)}{phone_e164[-4:]}"


def generate_otp(length: int) -> str:
    """A numeric code from a cryptographically secure source.

    ``secrets``, not ``random``: the latter is seeded predictably and its output is
    reconstructible from a handful of observed values.

    Note the code may legitimately start with a zero, so it is a string throughout.
    Storing it as an integer would silently turn ``012345`` into a five-digit code.
    """
    return "".join(str(secrets.randbelow(10)) for _ in range(length))


def hash_otp(code: str, salt: str, iterations: int = OTP_PBKDF2_ITERATIONS) -> str:
    """Slow, salted hash of a one-time code. See :data:`OTP_PBKDF2_ITERATIONS`."""
    derived = hashlib.pbkdf2_hmac(
        "sha256", code.encode("utf-8"), bytes.fromhex(salt), iterations
    )
    return derived.hex()


def new_salt() -> str:
    """A fresh 16-byte salt as hex."""
    return secrets.token_hex(16)


def verify_otp(code: str, *, code_hash: str, salt: str, iterations: int) -> bool:
    """Constant-time comparison of a submitted code against a stored hash.

    ``compare_digest`` rather than ``==``: string equality returns as soon as it
    finds a differing byte, and that timing difference leaks the code one position
    at a time.
    """
    candidate = hash_otp(code, salt, iterations)
    return hmac.compare_digest(candidate, code_hash)


def new_session_token() -> str:
    """An opaque, URL-safe bearer token."""
    return secrets.token_urlsafe(SESSION_TOKEN_BYTES)


def hash_session_token(token: str) -> str:
    """Digest stored in place of the token itself.

    A single fast hash is correct here, unlike for one-time codes: the input is 256
    bits of entropy, so there is no candidate space to search. Adding PBKDF2 would
    cost latency on every authenticated request and buy nothing.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclasses.dataclass(frozen=True, slots=True)
class MethodStatus:
    """Whether one sign-in method can actually be used on this server."""

    method: str
    available: bool
    #: Plain sentence explaining an unavailable method, shown in the UI.
    note: str | None = None
    #: Non-secret values the browser legitimately needs, e.g. a Google client id.
    parameters: dict[str, Any] = dataclasses.field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "available": self.available,
            "note": self.note,
            "parameters": dict(self.parameters),
        }


__all__ = [
    "OTP_PBKDF2_ITERATIONS",
    "SESSION_TOKEN_BYTES",
    "AuthProvider",
    "IssuedSession",
    "MethodStatus",
    "PhoneNumberInvalid",
    "VerifiedIdentity",
    "generate_otp",
    "hash_otp",
    "hash_session_token",
    "mask_phone",
    "new_salt",
    "new_session_token",
    "normalise_phone",
    "verify_otp",
]
