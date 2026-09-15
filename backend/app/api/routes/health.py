"""Health, readiness and application metadata endpoints.

Three distinct probes, because they answer different questions:

``/api/health/live``
    Is the process running? No dependencies touched. Used by Docker's
    healthcheck, so a database outage does not cause the container to be killed
    and restarted pointlessly.

``/api/health``
    Full component report: database, knowledge base, models. Always returns 200
    with a ``status`` of ``ok`` or ``degraded`` so a monitoring UI can show
    detail rather than a bare failure.

``/api/health/ready``
    Can the service actually serve an assessment right now? Returns 503 when a
    required dependency is missing, which is the correct signal for a load
    balancer.
"""

from __future__ import annotations

import datetime as dt
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.api.deps import get_db, get_settings_dep
from app.db.session import check_database
from app.nlp.encoder import ModelRole, get_model_registry
from app.schemas.knowledge import ComponentHealth, HealthResponse, MetaResponse
from app.services.knowledge_service import knowledge_status

router = APIRouter(tags=["health"])

#: Process start time, used to report uptime.
_STARTED_AT = time.monotonic()

#: Example inputs offered by the UI. These are *prompts for the user*, not
#: pre-computed answers: submitting one runs the full pipeline like any other
#: text. They live here so the frontend does not embed Hindi strings.
EXAMPLE_INPUTS: list[dict[str, str]] = [
    {
        "label": "Hindi - burning and numbness with diabetes history",
        "language": "hindi",
        "text": (
            "मेरे पैरों में पिछले तीन महीने से जलन और सुन्नपन है। "
            "रात में ज्यादा होता है और मुझे कई सालों से डायबिटीज है।"
        ),
    },
    {
        "label": "Hinglish - code-mixed description",
        "language": "hinglish",
        "text": "mere pair mein burning aur sunnpan hai, raat ko bahut jalte hain, mujhe 5 saal se sugar hai",
    },
    {
        "label": "Hindi - short colloquial phrase",
        "language": "hindi",
        "text": "raat ko pair bahut jalte hain",
    },
    {
        "label": "Hindi - negated symptom (tests negation handling)",
        "language": "hindi",
        "text": "मेरे पैरों में जलन नहीं है लेकिन सुन्नपन है",
    },
    {
        "label": "Hindi - active foot wound (red flag)",
        "language": "hindi",
        "text": "पैर में घाव है जो भर नहीं रहा और मवाद निकल रहा है",
    },
    {
        "label": "English - for comparison",
        "language": "english",
        "text": "I have burning and tingling in both feet for 6 months, I am diabetic",
    },
]

SUPPORTED_LANGUAGES: list[dict[str, str]] = [
    {"code": "hindi", "label": "Hindi (Devanagari)", "example": "मेरे पैरों में जलन है"},
    {"code": "hinglish", "label": "Hinglish (romanised Hindi)", "example": "mere pairon mein jalan hai"},
    {"code": "english", "label": "English", "example": "I have burning in my feet"},
    {"code": "mixed", "label": "Code-mixed", "example": "मेरे pair mein burning hai"},
]


@router.get("/health/live", summary="Liveness probe")
def live() -> dict[str, str]:
    """Process is up. Deliberately touches no dependency."""
    return {"status": "ok"}


@router.get("/health", response_model=HealthResponse, summary="Component health report")
def health(
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> HealthResponse:
    """Report the state of each dependency without failing the request."""
    components: list[ComponentHealth] = []
    overall = "ok"

    database_ok, database_error = check_database(settings)
    components.append(
        ComponentHealth(
            name="database",
            status="ok" if database_ok else "unavailable",
            detail=None if database_ok else f"Connection failed ({database_error}).",
            metrics={"dialect": settings.database_dialect},
        )
    )
    if not database_ok:
        overall = "degraded"

    # Knowledge base state requires a session; skip cleanly if the database is
    # down so this endpoint never raises.
    if database_ok:
        from app.db.session import session_scope

        try:
            with session_scope(settings) as session:
                knowledge = knowledge_status(session, settings)
            components.append(
                ComponentHealth(
                    name="knowledge_base",
                    status="ok" if knowledge.ready else "unavailable",
                    detail=knowledge.message,
                    metrics={
                        "documents": knowledge.active_document_count,
                        "embedded_chunks": knowledge.embedded_chunk_count,
                        "matchable_concepts": knowledge.terminology.get("matchable_concepts"),
                        "active_ruleset": (
                            knowledge.active_ruleset.get("version")
                            if knowledge.active_ruleset
                            else None
                        ),
                    },
                )
            )
            if not knowledge.ready:
                overall = "degraded"
        except Exception as exc:  # noqa: BLE001 - health must not raise
            components.append(
                ComponentHealth(
                    name="knowledge_base",
                    status="unavailable",
                    detail=f"Could not read knowledge base ({type(exc).__name__}).",
                )
            )
            overall = "degraded"

    registry = get_model_registry()
    loaded = registry.loaded_models()
    errors = registry.load_errors()
    components.append(
        ComponentHealth(
            name="models",
            status="ok" if loaded else ("unavailable" if errors else "degraded"),
            detail=(
                "; ".join(errors.values())
                if errors
                else (
                    None
                    if loaded
                    else "No model loaded yet; models load lazily on first analysis."
                )
            ),
            metrics={
                "loaded_count": len(loaded),
                "roles": [item["role"] for item in loaded],
                "devices": sorted({item["device"] for item in loaded}),
            },
        )
    )
    if errors:
        overall = "degraded"

    return HealthResponse(
        status=overall,
        app_name=settings.app_name,
        app_version=settings.app_version,
        app_env=str(settings.app_env),
        timestamp=dt.datetime.now(dt.timezone.utc),
        uptime_seconds=round(time.monotonic() - _STARTED_AT, 3),
        components=components,
    )


@router.get("/health/ready", summary="Readiness probe")
def ready(
    response: Response,
    settings: Annotated[Settings, Depends(get_settings_dep)],
    session: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Return 503 unless an assessment could actually be served."""
    knowledge = knowledge_status(session, settings)
    blockers: list[str] = []
    if not knowledge.ready and knowledge.message:
        blockers.append(knowledge.message)

    if blockers:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not_ready", "blockers": blockers}
    return {"status": "ready", "blockers": []}


@router.get("/meta", response_model=MetaResponse, summary="Application metadata")
def meta(
    settings: Annotated[Settings, Depends(get_settings_dep)],
    session: Annotated[Session, Depends(get_db)],
) -> MetaResponse:
    """Identity, limits and safety text for the frontend shell.

    The disclaimer is read from the active decision ruleset so there is exactly
    one authoritative copy of the medical safety wording, versioned with the
    methodology it belongs to.
    """
    from app.db.models import DecisionRuleset
    from app.knowledge.loader import ALLOWED_CATEGORIES, ALLOWED_ENTITY_TYPES
    from sqlalchemy import select

    ruleset = session.execute(
        select(DecisionRuleset).where(DecisionRuleset.is_active.is_(True))
    ).scalars().first()
    safety = (ruleset.definition.get("safety") if ruleset else None) or {}

    disclaimer_en = str(safety.get("disclaimer_en", "")).strip()
    if not disclaimer_en:
        disclaimer_en = (
            "This tool is a research prototype for clinical decision support. It "
            "does not provide a diagnosis and does not replace assessment by a "
            "qualified clinician. The decision ruleset has not been loaded, so no "
            "assessment can currently be produced."
        )

    return MetaResponse(
        app_name=settings.app_name,
        app_short_name=settings.app_short_name,
        app_version=settings.app_version,
        app_env=str(settings.app_env),
        api_prefix=settings.api_prefix,
        disclaimer_en=disclaimer_en,
        disclaimer_hi=(str(safety.get("disclaimer_hi", "")).strip() or None),
        input_min_chars=settings.input_min_chars,
        input_max_chars=settings.input_max_chars,
        supported_languages=SUPPORTED_LANGUAGES,
        example_inputs=EXAMPLE_INPUTS,
        entity_types=sorted(ALLOWED_ENTITY_TYPES),
        knowledge_categories=sorted(ALLOWED_CATEGORIES),
    )


__all__ = ["EXAMPLE_INPUTS", "SUPPORTED_LANGUAGES", "router"]
