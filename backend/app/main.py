"""FastAPI application factory, middleware and exception handling.

Responsibilities
----------------
*Lifespan.* Configure logging once, verify resources parse, optionally warm the
models. A warm-up matters on Apple Silicon: the first ``mps`` forward pass pays a
one-off kernel-compilation cost of several seconds, which would otherwise land on
the first user request.

*Request correlation.* Every request gets an id, stored in a context variable so
any log line emitted deep inside the pipeline can be traced back to it, and
returned in the ``X-Request-ID`` header.

*Error translation.* Application exceptions become a consistent JSON envelope
with a stable ``code``. Unexpected exceptions are logged with a traceback
server-side and returned as a generic message - a normal user never sees a stack
trace, which is a Phase 18/19 requirement.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes import (
    assessment,
    auth,
    care,
    health,
    insights,
    knowledge,
    languages,
    research,
)
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger, request_id_var
from app.nlp.encoder import ModelRole, get_model_registry

logger = get_logger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start-up and shutdown."""
    settings: Settings = app.state.settings
    configure_logging(settings)
    logger.info(
        "starting application",
        extra={
            "app": settings.app_name,
            "version": settings.app_version,
            "env": str(settings.app_env),
            "database": settings.redacted_database_url(),
            "extraction_backend": str(settings.extraction_backend),
            "fingerprint": settings.resource_fingerprint(),
        },
    )

    # Parse linguistic resources eagerly so a malformed YAML file is a start-up
    # failure with a clear message rather than a 500 on the first request.
    try:
        from app.nlp.resources import get_linguistic_resources

        resources = get_linguistic_resources()
        logger.info(
            "linguistic resources ready", extra={"fingerprint": resources.fingerprint}
        )
    except Exception as exc:  # noqa: BLE001 - report and continue degraded
        logger.error(
            "linguistic resources failed to load; analysis will return 500 until fixed",
            extra={"cause": f"{type(exc).__name__}: {exc}"},
        )

    if settings.model_load_on_startup:
        registry = get_model_registry()
        roles = [ModelRole.RETRIEVAL, ModelRole.CONCEPT]
        logger.info("warming models", extra={"roles": [str(role) for role in roles]})
        started = time.perf_counter()
        registry.warmup(roles, settings)
        logger.info(
            "model warmup finished",
            extra={"seconds": round(time.perf_counter() - started, 2)},
        )
    else:
        logger.info("model warmup skipped (MODEL_LOAD_ON_STARTUP=false); loading lazily")

    yield

    logger.info("shutting down application")
    from app.db.session import reset_engine

    reset_engine()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the ASGI application."""
    settings = settings or get_settings()
    configure_logging(settings)

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Transformer-based clinical symptom understanding and knowledge-integrated "
            "decision support for diabetic neuropathy, for Hindi and Hinglish free text.\n\n"
            "**Research prototype.** This API does not diagnose. It reports symptom "
            "indicators derived from a published screening questionnaire, the evidence "
            "retrieved for them, and a recommended next step."
        ),
        # Starlette's JSONResponse uses ensure_ascii=False, so Devanagari is emitted
        # as UTF-8 rather than \u escapes.
        docs_url=settings.docs_url,
        redoc_url=None,
        openapi_url=settings.openapi_url,
        lifespan=lifespan,
    )
    application.state.settings = settings

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        # Authorization carries the session bearer token. Without it listed here the
        # browser's preflight fails and every signed-in request is blocked before it
        # is sent - a failure that looks like a backend bug from the console.
        allow_headers=["Authorization", "Content-Type", "Accept", REQUEST_ID_HEADER],
        expose_headers=[REQUEST_ID_HEADER, "Location"],
        max_age=600,
    )

    # ------------------------------------------------------------------
    # Middleware
    # ------------------------------------------------------------------
    @application.middleware("http")
    async def request_context(request: Request, call_next: Any) -> Any:
        """Assign a request id, time the request, and log the outcome."""
        incoming = request.headers.get(REQUEST_ID_HEADER, "").strip()
        request_id = incoming[:64] if incoming else uuid.uuid4().hex[:16]
        token = request_id_var.set(request_id)
        request.state.request_id = request_id
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = (time.perf_counter() - started) * 1000.0
            # Body is deliberately not logged: it contains clinical free text.
            logger.exception(
                "unhandled error",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": round(duration_ms, 2),
                },
            )
            request_id_var.reset(token)
            raise
        duration_ms = (time.perf_counter() - started) * 1000.0
        response.headers[REQUEST_ID_HEADER] = request_id
        response.headers["Server-Timing"] = f"app;dur={duration_ms:.1f}"
        logger.info(
            "request complete",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": round(duration_ms, 2),
            },
        )
        request_id_var.reset(token)
        return response

    # ------------------------------------------------------------------
    # Exception handlers
    # ------------------------------------------------------------------
    include_detail = settings.app_debug and not settings.is_production

    @application.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        """Known application errors -> stable code + safe message."""
        log = logger.warning if exc.status_code < 500 else logger.error
        log(
            "application error",
            extra={
                "code": exc.code,
                "status": exc.status_code,
                "path": request.url.path,
                "technical_message": exc.technical_message,
                **({"error_detail": exc.detail} if exc.detail else {}),
            },
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_payload(include_detail=include_detail),
        )

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Schema validation failures -> 422 with field-level detail."""
        # Field names and constraints are safe to return; submitted values are not
        # echoed, because they may contain clinical text.
        fields = [
            {
                "location": ".".join(str(part) for part in error.get("loc", ())),
                "message": error.get("msg", ""),
                "type": error.get("type", ""),
            }
            for error in exc.errors()
        ]
        logger.warning(
            "request validation failed",
            extra={"path": request.url.path, "fields": fields},
        )
        return JSONResponse(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            content={
                "error": {
                    "code": "invalid_request",
                    "message": "The request did not match the expected format.",
                    "detail": {"fields": fields},
                }
            },
        )

    @application.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        """404s and other framework-level HTTP errors in our envelope."""
        try:
            phrase = HTTPStatus(exc.status_code).phrase
        except ValueError:
            phrase = "HTTP error"
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": phrase.lower().replace(" ", "_"),
                    "message": str(exc.detail) if exc.detail else phrase,
                }
            },
        )

    @application.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        """Anything unforeseen: full detail to the log, generic message to the client."""
        logger.exception(
            "unhandled exception", extra={"path": request.url.path, "cause": type(exc).__name__}
        )
        payload: dict[str, Any] = {
            "error": {
                "code": "internal_error",
                "message": "An unexpected error occurred. Please try again.",
            }
        }
        if include_detail:
            payload["error"]["technical_message"] = f"{type(exc).__name__}: {exc}"
        return JSONResponse(status_code=HTTPStatus.INTERNAL_SERVER_ERROR, content=payload)

    # ------------------------------------------------------------------
    # Routes
    # ------------------------------------------------------------------
    prefix = settings.api_prefix
    application.include_router(health.router, prefix=prefix)
    application.include_router(assessment.router, prefix=prefix)
    application.include_router(knowledge.router, prefix=prefix)
    application.include_router(insights.router, prefix=prefix)
    application.include_router(languages.router, prefix=prefix)
    application.include_router(research.router, prefix=prefix)
    application.include_router(care.router, prefix=prefix)
    application.include_router(auth.router, prefix=prefix)

    @application.get("/", include_in_schema=False)
    async def root() -> dict[str, Any]:
        """Minimal pointer so hitting the bare host is not a 404."""
        return {
            "name": settings.app_name,
            "version": settings.app_version,
            "api_prefix": prefix,
            "health": f"{prefix}/health",
            "docs": settings.docs_url,
        }

    return application


app = create_app()

__all__ = ["REQUEST_ID_HEADER", "app", "create_app", "lifespan"]
