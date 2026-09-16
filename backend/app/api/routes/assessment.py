"""Assessment endpoints.

Route handlers stay thin on purpose: they validate, delegate to
:mod:`app.services.assessment_service`, and shape the HTTP response. All
analysis, persistence and clinical logic lives in services and the pipeline, so
the same behaviour is reachable from scripts and tests without an HTTP layer.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, Response, status

from app.api.deps import PaginationDep, SessionDep, SettingsDep
from app.core.logging import get_logger
from app.schemas.assessment import (
    AssessmentRequest,
    AssessmentResponse,
    AssessmentSummary,
)
from app.schemas.common import Page
from app.services import assessment_service

logger = get_logger(__name__)

router = APIRouter(prefix="/assessment", tags=["assessment"])


@router.post(
    "",
    response_model=AssessmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Analyse a multilingual symptom description",
    responses={
        422: {"description": "Input failed validation."},
        503: {"description": "Model, knowledge base or database unavailable."},
    },
)
def create_assessment(
    payload: AssessmentRequest,
    session: SessionDep,
    settings: SettingsDep,
    response: Response,
) -> AssessmentResponse:
    """Run the full pipeline, persist the result, and return it.

    The response is read back from the database after the write, so what a client
    receives here is identical to a later ``GET`` of the same id.
    """
    result = assessment_service.create_assessment(
        session,
        payload.text,
        settings,
        requested_language=payload.language,
        input_method=payload.input_method,
        speech_language=payload.speech_language,
    )
    response.headers["Location"] = f"{settings.api_prefix}/assessment/{result.id}"
    return result


@router.get(
    "",
    response_model=Page[AssessmentSummary],
    summary="List stored assessments (history)",
)
def list_assessments(
    session: SessionDep,
    pagination: PaginationDep,
    language: Annotated[
        Literal["hindi", "hinglish", "english", "mixed", "unknown"] | None,
        Query(description="Filter by detected input language."),
    ] = None,
    evidence_strength: Annotated[
        str | None, Query(max_length=64, description="Filter by evidence strength band key.")
    ] = None,
) -> Page[AssessmentSummary]:
    """Reverse-chronological history with optional filters."""
    items, total = assessment_service.list_assessments(
        session,
        limit=pagination.limit,
        offset=pagination.offset,
        language=language,
        evidence_strength=evidence_strength,
    )
    return Page[AssessmentSummary](
        items=items, total=total, limit=pagination.limit, offset=pagination.offset
    )


@router.get(
    "/{assessment_id}",
    response_model=AssessmentResponse,
    summary="Fetch a stored assessment",
    responses={404: {"description": "Assessment not found."}},
)
def get_assessment(
    assessment_id: Annotated[uuid.UUID, Path(description="Assessment UUID.")],
    session: SessionDep,
    settings: SettingsDep,
) -> AssessmentResponse:
    """Return the complete stored assessment, including evidence and explanation."""
    return assessment_service.get_assessment(session, assessment_id, settings)


@router.delete(
    "/{assessment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a stored assessment",
    responses={404: {"description": "Assessment not found."}},
)
def delete_assessment(
    assessment_id: Annotated[uuid.UUID, Path(description="Assessment UUID.")],
    session: SessionDep,
) -> Response:
    """Discard an assessment and all of its child rows."""
    assessment_service.delete_assessment(session, assessment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["router"]
