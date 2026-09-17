"""Application error taxonomy and HTTP problem responses.

Why this file exists
--------------------
Phase 18 of the project brief requires graceful degradation: the model may not
be downloaded, PostgreSQL may be down, the vector index may not be built yet.
Each of those is a *different* operational condition and the UI needs to react
differently, so they are modelled as distinct exception types carrying a stable
machine-readable ``code``.

Normal users never see a stack trace. The handler in :mod:`app.main` converts
these exceptions into a consistent JSON envelope and logs the technical detail
server-side with the request id.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any


class AppError(Exception):
    """Base class for all deliberately raised application errors.

    Attributes
    ----------
    code:
        Stable identifier the frontend can branch on. Never change an existing
        value without updating the frontend error map.
    status_code:
        HTTP status returned to the client.
    user_message:
        Safe, non-technical sentence that may be shown in the UI.
    detail:
        Structured technical context. Logged server-side; only echoed to the
        client when ``APP_DEBUG`` is enabled.
    """

    code: str = "internal_error"
    status_code: int = HTTPStatus.INTERNAL_SERVER_ERROR
    user_message: str = "An unexpected error occurred while processing the request."

    def __init__(
        self,
        message: str | None = None,
        *,
        user_message: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message or self.user_message)
        self.technical_message = message or self.user_message
        if user_message is not None:
            self.user_message = user_message
        self.detail: dict[str, Any] = detail or {}

    def to_payload(self, *, include_detail: bool) -> dict[str, Any]:
        """Serialise to the API error envelope."""
        payload: dict[str, Any] = {
            "error": {
                "code": self.code,
                "message": self.user_message,
            }
        }
        if include_detail:
            payload["error"]["technical_message"] = self.technical_message
            if self.detail:
                payload["error"]["detail"] = self.detail
        return payload


# ---------------------------------------------------------------------------
# Client-side problems (4xx)
# ---------------------------------------------------------------------------
class InputValidationError(AppError):
    """Submitted text failed the configured validation rules."""

    code = "invalid_input"
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    user_message = "The submitted text could not be accepted. Please review and try again."


class UnsupportedLanguageError(AppError):
    """Text contains too little Hindi/Hinglish signal to analyse meaningfully."""

    code = "unsupported_language"
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    user_message = (
        "The text does not appear to be Hindi, Hinglish or English. "
        "This system only supports those inputs."
    )


class ResourceNotFoundError(AppError):
    """A requested record does not exist."""

    code = "not_found"
    status_code = HTTPStatus.NOT_FOUND
    user_message = "The requested record was not found."


# ---------------------------------------------------------------------------
# Server / dependency problems (5xx)
# ---------------------------------------------------------------------------
class ConfigurationError(AppError):
    """A required configuration value or resource file is missing/invalid."""

    code = "configuration_error"
    status_code = HTTPStatus.INTERNAL_SERVER_ERROR
    user_message = "The server is misconfigured. Please contact the administrator."


class ModelUnavailableError(AppError):
    """The transformer could not be loaded (not downloaded, OOM, bad revision)."""

    code = "model_unavailable"
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    user_message = (
        "The language model is currently unavailable, so analysis cannot run. "
        "Please try again shortly."
    )


class KnowledgeBaseUnavailableError(AppError):
    """The knowledge base has not been ingested, so retrieval cannot run."""

    code = "knowledge_base_unavailable"
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    user_message = (
        "The clinical knowledge base has not been initialised on this server, "
        "so supporting evidence cannot be retrieved."
    )


class DecisionRulesUnavailableError(AppError):
    """No active decision ruleset is loaded, so no assessment can be produced."""

    code = "decision_rules_unavailable"
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    user_message = (
        "The decision-support ruleset has not been initialised on this server. "
        "Assessment is unavailable."
    )


class DatabaseUnavailableError(AppError):
    """PostgreSQL could not be reached."""

    code = "database_unavailable"
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    user_message = "The database is currently unreachable. Please try again shortly."


class ProcessingTimeoutError(AppError):
    """The pipeline exceeded ``REQUEST_TIMEOUT_SECONDS``."""

    code = "processing_timeout"
    status_code = HTTPStatus.GATEWAY_TIMEOUT
    user_message = "Analysis took too long and was stopped. Please try a shorter description."


# ---------------------------------------------------------------------------
# Care navigation
# ---------------------------------------------------------------------------
# Three distinct codes rather than one, because the correct UI response differs:
# an outage invites a retry, a disabled feature should hide the control, and a
# missing key is an operator problem the user cannot fix by trying again.
class CareSearchUnavailableError(AppError):
    """The places provider could not be reached."""

    code = "care_search_unavailable"
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    user_message = (
        "The facility search service is currently unavailable. Please try again shortly."
    )


class CareSearchDisabledError(AppError):
    """Care navigation is switched off by configuration."""

    code = "care_search_disabled"
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    user_message = "Facility search is not enabled on this server."


class CareSearchNotConfiguredError(AppError):
    """The selected provider needs credentials that are absent."""

    code = "care_search_not_configured"
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    user_message = (
        "Facility search is not configured on this server. See docs/SETUP.md for how to "
        "enable it."
    )


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
# Separate codes for the same reason the care feature has three: the UI's correct
# response differs. Disabled means hide the login route entirely. Not configured is
# an operator problem the user cannot fix. Rate limited means wait, and the message
# should say how long. An invalid code means try again with the same challenge; an
# invalid session means start over.
class AuthDisabledError(AppError):
    """``AUTH_ENABLED`` is false."""

    code = "auth_disabled"
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    user_message = "Sign-in is not enabled on this server."


class AuthNotConfiguredError(AppError):
    """The requested sign-in method needs configuration that is absent."""

    code = "auth_not_configured"
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    user_message = (
        "This sign-in method is not configured on this server. See "
        "docs/AUTHENTICATION.md for how to enable it."
    )


class AuthUnavailableError(AppError):
    """An external identity or messaging provider could not be reached."""

    code = "auth_unavailable"
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    user_message = "Sign-in is temporarily unavailable. Please try again shortly."


class AuthRateLimitedError(AppError):
    """Too many codes requested, or too many wrong guesses."""

    code = "auth_rate_limited"
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    user_message = "Too many attempts. Please wait before trying again."


class AuthInvalidCredentialError(AppError):
    """A one-time code or identity token did not verify."""

    code = "auth_invalid_credential"
    status_code = HTTPStatus.UNAUTHORIZED
    # Deliberately does not say whether the code was wrong or the challenge had
    # expired: distinguishing them tells an attacker which numbers have live
    # challenges.
    user_message = "That code is not valid. Please request a new one."


class AuthSessionInvalidError(AppError):
    """The presented session token is unknown, expired or revoked."""

    code = "auth_session_invalid"
    status_code = HTTPStatus.UNAUTHORIZED
    user_message = "Your session has ended. Please sign in again."


__all__ = [
    "AppError",
    "AuthDisabledError",
    "AuthInvalidCredentialError",
    "AuthNotConfiguredError",
    "AuthRateLimitedError",
    "AuthSessionInvalidError",
    "AuthUnavailableError",
    "CareSearchDisabledError",
    "CareSearchNotConfiguredError",
    "CareSearchUnavailableError",
    "ConfigurationError",
    "DatabaseUnavailableError",
    "DecisionRulesUnavailableError",
    "InputValidationError",
    "KnowledgeBaseUnavailableError",
    "ModelUnavailableError",
    "ProcessingTimeoutError",
    "ResourceNotFoundError",
    "UnsupportedLanguageError",
]
