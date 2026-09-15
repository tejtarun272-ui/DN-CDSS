"""Model information, statistics and evaluation endpoints.

Grouped in one module because all three answer "what is this system, and how well
does it work?" - the questions the researcher dashboard and Model Information page
are built around.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import SessionDep, SettingsDep
from app.schemas.knowledge import (
    EvaluationIndexResponse,
    ModelInfoResponse,
    StatisticsResponse,
)
from app.services import model_service, statistics_service

router = APIRouter(tags=["insights"])


@router.get(
    "/model/info",
    response_model=ModelInfoResponse,
    summary="Configured and loaded models, backends and thresholds",
)
def model_info(settings: SettingsDep) -> ModelInfoResponse:
    """Describe the running model configuration.

    Reports the *live* configuration, including which extraction backends are
    genuinely available, so the page can never claim a capability the deployment
    does not have.
    """
    return model_service.build_model_info(settings)


@router.get(
    "/statistics",
    response_model=StatisticsResponse,
    summary="Aggregate statistics for the researcher dashboard",
)
def statistics(session: SessionDep, settings: SettingsDep) -> StatisticsResponse:
    """Aggregates computed from stored rows only.

    With an empty database this returns ``has_data=False`` and empty collections;
    no placeholder series are generated.
    """
    return statistics_service.build_statistics(session, settings)


@router.get(
    "/evaluation",
    response_model=EvaluationIndexResponse,
    summary="Model evaluation reports",
)
def evaluation(settings: SettingsDep) -> EvaluationIndexResponse:
    """Evaluation results read from disk.

    A report that has not been generated is returned with ``available=False`` and
    the command that produces it, rather than fabricated metrics.
    """
    return model_service.list_evaluation_reports(settings)


__all__ = ["router"]
