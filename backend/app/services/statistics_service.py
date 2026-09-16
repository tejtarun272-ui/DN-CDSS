"""Aggregate statistics for the researcher dashboard.

Hard rule enforced here
-----------------------
Every number returned is computed by a SQL aggregate over stored rows. There are
no seeded values, no placeholder series and no synthetic fallbacks. When the
database is empty the response carries ``has_data=False`` with empty collections,
and the UI is responsible for saying "No assessment data available yet."

That is why this module contains no default numeric literals other than the
neutral ``0`` used when a ``COUNT`` legitimately returns nothing.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Float, cast, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.models import (
    Assessment,
    AssessmentDecision,
    AssessmentEntity,
    AssessmentRiskFactor,
    AssessmentSymptom,
    ModelVersion,
    RetrievalResult,
)
from app.schemas.knowledge import CountedItem, StatisticsResponse
from app.services.knowledge_service import knowledge_status


def _counted(rows: list[tuple[Any, ...]]) -> list[CountedItem]:
    """Map ``(key, count)`` or ``(key, label, count)`` tuples to schema items."""
    items: list[CountedItem] = []
    for row in rows:
        if len(row) == 3:
            key, label, count = row
        else:
            key, count = row
            label = None
        if key is None:
            continue
        items.append(CountedItem(key=str(key), label=(str(label) if label else None), count=int(count)))
    return items


def _numeric_summary(
    session: Session, column: Any, *, condition: Any | None = None
) -> dict[str, float] | None:
    """min / max / mean / count for one numeric column, or ``None`` if empty."""
    statement = select(
        func.count(column),
        func.min(column),
        func.max(column),
        func.avg(cast(column, Float)),
    ).where(column.is_not(None))
    if condition is not None:
        statement = statement.where(condition)
    count, minimum, maximum, mean = session.execute(statement).one()
    if not count:
        return None
    return {
        "count": int(count),
        "min": round(float(minimum), 4),
        "max": round(float(maximum), 4),
        "mean": round(float(mean), 4),
    }


def build_statistics(session: Session, settings: Settings | None = None) -> StatisticsResponse:
    """Compute the dashboard payload."""
    settings = settings or get_settings()

    total = session.execute(select(func.count()).select_from(Assessment)).scalar_one()
    completed = session.execute(
        select(func.count()).select_from(Assessment).where(Assessment.status == "completed")
    ).scalar_one()
    failed = session.execute(
        select(func.count()).select_from(Assessment).where(Assessment.status == "failed")
    ).scalar_one()

    knowledge = knowledge_status(session, settings)
    knowledge_payload = {
        "ready": knowledge.ready,
        "documents": knowledge.active_document_count,
        "chunks": knowledge.chunk_count,
        "embedded_chunks": knowledge.embedded_chunk_count,
        "categories": knowledge.categories,
        "source_organizations": knowledge.source_organizations,
        "terminology": knowledge.terminology,
        "active_ruleset": knowledge.active_ruleset,
        "corpus_versions": knowledge.corpus_versions,
    }

    model_versions = [
        {
            "id": row.id,
            "role": row.role,
            "model_name": row.model_name,
            "revision": row.revision or None,
            "task": row.task,
            "architecture": row.architecture,
            "num_parameters": row.num_parameters,
            "embedding_dim": row.embedding_dim,
            "device": row.device,
            "is_fine_tuned": row.is_fine_tuned,
            "config_fingerprint": row.config_fingerprint,
            "assessment_count": int(
                session.execute(
                    select(func.count())
                    .select_from(Assessment)
                    .where(Assessment.model_version_id == row.id)
                ).scalar_one()
            ),
            "created_at": row.created_at.isoformat(),
        }
        for row in session.execute(select(ModelVersion).order_by(ModelVersion.id)).scalars()
    ]

    if total == 0:
        # No fabricated series: empty in, empty out.
        return StatisticsResponse(
            has_data=False,
            total_assessments=0,
            completed_assessments=0,
            failed_assessments=0,
            model_versions=model_versions,
            knowledge=knowledge_payload,
        )

    first_at, last_at = session.execute(
        select(func.min(Assessment.created_at), func.max(Assessment.created_at))
    ).one()

    # Output language is a separate fact from detected language: code-mixed input
    # detects as "mixed" but renders in its dominant component, and a caller may
    # override it. Reporting only one of the two would hide either the code-mixing
    # rate or which languages users actually read results in.
    by_output_language = _counted(
        session.execute(
            select(Assessment.output_language, func.count())
            .where(Assessment.output_language.is_not(None))
            .group_by(Assessment.output_language)
            .order_by(func.count().desc())
        ).all()
    )

    by_input_method = _counted(
        session.execute(
            select(Assessment.input_method, func.count())
            .group_by(Assessment.input_method)
            .order_by(func.count().desc())
        ).all()
    )

    # Language crossed with input method. This is the slice that answers the
    # research question "does spoken Telugu behave like typed Telugu?", which
    # neither marginal alone can show.
    by_language_and_method = [
        (f"{language} / {method}", int(count))
        for language, method, count in session.execute(
            select(Assessment.detected_language, Assessment.input_method, func.count())
            .group_by(Assessment.detected_language, Assessment.input_method)
            .order_by(func.count().desc())
        ).all()
    ]

    by_language = _counted(
        session.execute(
            select(Assessment.detected_language, func.count())
            .group_by(Assessment.detected_language)
            .order_by(func.count().desc())
        ).all()
    )
    by_strength = _counted(
        session.execute(
            select(AssessmentDecision.evidence_strength, func.count())
            .group_by(AssessmentDecision.evidence_strength)
            .order_by(func.count().desc())
        ).all()
    )
    by_category = _counted(
        session.execute(
            select(
                AssessmentDecision.category_key,
                AssessmentDecision.category_label,
                func.count(),
            )
            .group_by(AssessmentDecision.category_key, AssessmentDecision.category_label)
            .order_by(func.count().desc())
        ).all()
    )
    by_recommendation = _counted(
        session.execute(
            select(AssessmentDecision.recommendation_key, func.count())
            .group_by(AssessmentDecision.recommendation_key)
            .order_by(func.count().desc())
        ).all()
    )
    symptom_frequencies = _counted(
        session.execute(
            select(AssessmentSymptom.concept_key, AssessmentSymptom.label_en, func.count())
            .where(AssessmentSymptom.is_negated.is_(False))
            .group_by(AssessmentSymptom.concept_key, AssessmentSymptom.label_en)
            .order_by(func.count().desc())
            .limit(25)
        ).all()
    )
    risk_frequencies = _counted(
        session.execute(
            select(
                AssessmentRiskFactor.concept_key,
                AssessmentRiskFactor.label_en,
                func.count(),
            )
            .where(AssessmentRiskFactor.is_negated.is_(False))
            .group_by(AssessmentRiskFactor.concept_key, AssessmentRiskFactor.label_en)
            .order_by(func.count().desc())
            .limit(25)
        ).all()
    )
    entity_frequencies = _counted(
        session.execute(
            select(AssessmentEntity.entity_type, func.count())
            .group_by(AssessmentEntity.entity_type)
            .order_by(func.count().desc())
        ).all()
    )

    # Indicator fire counts require unpacking the stored components JSON. Done in
    # Python because the shape is a portable JSON array rather than a relational
    # table - the trade-off documented in docs/DATABASE.md.
    indicator_counts: dict[str, tuple[str, int]] = {}
    for (components,) in session.execute(select(AssessmentDecision.components)).all():
        for component in components or []:
            if not component.get("fired"):
                continue
            key = str(component.get("key", ""))
            if not key:
                continue
            label = str(component.get("label_en", key))
            current = indicator_counts.get(key)
            indicator_counts[key] = (label, (current[1] if current else 0) + 1)
    indicator_fire_counts = sorted(
        (
            CountedItem(key=key, label=label, count=count)
            for key, (label, count) in indicator_counts.items()
        ),
        key=lambda item: item.count,
        reverse=True,
    )

    entity_total = session.execute(select(func.count()).select_from(AssessmentEntity)).scalar_one()
    negated_total = session.execute(
        select(func.count()).select_from(AssessmentEntity).where(AssessmentEntity.is_negated.is_(True))
    ).scalar_one()

    red_flag_assessments = sum(
        1
        for (flags,) in session.execute(select(AssessmentDecision.red_flags)).all()
        if flags
    )

    retrieval_stats = _numeric_summary(session, RetrievalResult.score)
    if retrieval_stats is not None:
        distinct_chunks = session.execute(
            select(func.count(func.distinct(RetrievalResult.chunk_id)))
        ).scalar_one()
        retrieval_stats["distinct_chunks_retrieved"] = int(distinct_chunks)
        retrieval_stats["results_per_assessment"] = round(
            float(retrieval_stats["count"]) / float(total), 3
        )

    daily_counts = [
        {"date": str(day), "count": int(count)}
        for day, count in session.execute(
            select(func.date(Assessment.created_at), func.count())
            .group_by(func.date(Assessment.created_at))
            .order_by(func.date(Assessment.created_at))
        ).all()
    ]

    return StatisticsResponse(
        has_data=True,
        total_assessments=int(total),
        completed_assessments=int(completed),
        failed_assessments=int(failed),
        first_assessment_at=first_at,
        last_assessment_at=last_at,
        assessments_by_language=by_language,
        assessments_by_output_language=by_output_language,
        assessments_by_input_method=by_input_method,
        assessments_by_language_and_method=_counted(by_language_and_method),
        assessments_by_evidence_strength=by_strength,
        assessments_by_category=by_category,
        assessments_by_recommendation=by_recommendation,
        symptom_frequencies=symptom_frequencies,
        risk_factor_frequencies=risk_frequencies,
        entity_type_frequencies=entity_frequencies,
        indicator_fire_counts=indicator_fire_counts,
        confidence_statistics=_numeric_summary(session, AssessmentEntity.confidence),
        indicator_score_statistics=_numeric_summary(session, AssessmentDecision.indicator_score),
        retrieval_statistics=retrieval_stats,
        latency_statistics=_numeric_summary(session, Assessment.processing_ms),
        negation_rate=(
            round(float(negated_total) / float(entity_total), 4) if entity_total else None
        ),
        red_flag_assessment_count=red_flag_assessments,
        model_versions=model_versions,
        knowledge=knowledge_payload,
    )


__all__ = ["build_statistics"]
