"""Structured logging with request correlation and privacy controls.

Why this file exists
--------------------
A clinical research system needs an audit trail: which request, which pipeline
stage, how long it took, which model version produced the output. At the same
time patient-entered symptom text is sensitive free text, so it must not be
written to disk by default.

Two mechanisms make that work:

``request_id`` context variable
    A ``contextvars.ContextVar`` set by the request middleware and injected into
    every log record automatically, so any log line emitted deep inside the NLP
    pipeline can be traced back to the HTTP request that caused it.

``safe_text_meta``
    Returns *metadata about* user text (length, script, non-reversible hash)
    instead of the text itself. When ``LOG_INCLUDE_USER_TEXT=true`` the raw text
    is added as well - an explicit opt-in for local debugging only.
"""

from __future__ import annotations

import contextvars
import hashlib
import logging
import sys
from typing import Any

from pythonjsonlogger.json import JsonFormatter

from app.core.config import Settings, get_settings

#: Correlation id for the in-flight HTTP request (empty outside a request).
request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="")

_CONFIGURED = False

#: Attributes present on every ``LogRecord``; anything else was passed via
#: ``extra=`` and therefore belongs in the structured payload.
_RESERVED_LOG_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "message",
        "module",
        "msecs",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "stacklevel",
        "taskName",
        "thread",
        "threadName",
    }
)


class RequestIdFilter(logging.Filter):
    """Attach the current request id to every record."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003 - logging API
        record.request_id = request_id_var.get() or "-"
        return True


class ConsoleFormatter(logging.Formatter):
    """Human-readable formatter that still surfaces structured ``extra`` fields.

    Used in development. ``LOG_FORMAT=json`` switches to machine-readable output
    suitable for shipping to a log aggregator.
    """

    default_msec_format = "%s.%03d"

    def format(self, record: logging.LogRecord) -> str:
        base = super().format(record)
        extras = {
            key: value
            for key, value in record.__dict__.items()
            if key not in _RESERVED_LOG_ATTRS and key != "request_id" and not key.startswith("_")
        }
        if extras:
            rendered = " ".join(f"{key}={value!r}" for key, value in sorted(extras.items()))
            return f"{base} | {rendered}"
        return base


def configure_logging(settings: Settings | None = None) -> None:
    """Install handlers on the root logger. Idempotent.

    Called once from the FastAPI lifespan and from CLI scripts so that both
    entry points produce identically structured logs.
    """
    global _CONFIGURED  # noqa: PLW0603 - module-level guard is intentional
    settings = settings or get_settings()

    root = logging.getLogger()
    if _CONFIGURED:
        root.setLevel(settings.log_level)
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RequestIdFilter())

    if settings.log_format == "json":
        handler.setFormatter(
            JsonFormatter(
                "%(asctime)s %(levelname)s %(name)s %(request_id)s %(message)s",
                rename_fields={"asctime": "timestamp", "levelname": "level", "name": "logger"},
            )
        )
    else:
        handler.setFormatter(
            ConsoleFormatter(
                fmt="%(asctime)s %(levelname)-7s [%(request_id)s] %(name)s: %(message)s",
                datefmt="%H:%M:%S",
            )
        )

    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(settings.log_level)

    # uvicorn installs its own handlers; route them through ours instead so all
    # output shares one format and carries the request id.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True

    # SQLAlchemy echo is controlled by DATABASE_ECHO, not by our log level.
    logging.getLogger("sqlalchemy.engine").setLevel(
        logging.INFO if settings.database_echo else logging.WARNING
    )

    # Third-party libraries that are extremely chatty at INFO. Hugging Face logs
    # one line per HTTP request during model resolution, which drowns out the
    # pipeline stages we actually want to read.
    for noisy in (
        "httpx",
        "httpcore",
        "urllib3",
        "filelock",
        "huggingface_hub",
        "transformers",
        "asyncio",
    ):
        logging.getLogger(noisy).setLevel(max(logging.WARNING, getattr(logging, settings.log_level)))
    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced logger (``configure_logging`` must run first)."""
    return logging.getLogger(name)


def text_fingerprint(text: str) -> str:
    """Non-reversible short hash, used to correlate identical inputs in logs.

    A hash lets us answer "was this the same input as the earlier request?"
    without persisting the clinical text itself.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def safe_text_meta(text: str, settings: Settings | None = None) -> dict[str, Any]:
    """Loggable description of user text that respects the privacy setting."""
    settings = settings or get_settings()
    meta: dict[str, Any] = {
        "text_chars": len(text),
        "text_words": len(text.split()),
        "text_sha": text_fingerprint(text),
    }
    if settings.log_include_user_text:
        meta["text"] = text
    return meta


__all__ = [
    "ConsoleFormatter",
    "RequestIdFilter",
    "configure_logging",
    "get_logger",
    "request_id_var",
    "safe_text_meta",
    "text_fingerprint",
]
