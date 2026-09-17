"""Assessment orchestration: run the pipeline, persist it, read it back.

Design decision worth defending in a viva
-----------------------------------------
``POST /api/assessment`` does **not** serialise the in-memory pipeline result.
It persists, then re-reads from the database and maps *those rows* to the
response. So the payload a client receives after creating an assessment is byte
-for-byte the payload it receives from ``GET /api/assessment/{id}`` later.

That costs one extra round trip and buys two things: the response is proof that
persistence actually worked, and there is exactly one mapping function to keep
correct instead of two that can silently diverge.

Provenance
----------
Every assessment stores the model version, ruleset version, corpus and
terminology versions, and a configuration fingerprint. Together these make a
stored result reproducible: re-running the same input with the same fingerprint
must give the same output, which is what ``tests/test_reproducibility.py``
asserts.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.core.errors import ResourceNotFoundError
from app.core.logging import get_logger, request_id_var
from app.db.models import (
    Assessment,
    AssessmentDecision,
    AssessmentEntity,
    AssessmentExplanation,
    AssessmentRiskFactor,
    AssessmentSymptom,
    KnowledgeDocument,
    ModelPrediction,
    ModelVersion,
    RetrievalResult,
)
from app.nlp.encoder import ModelRole, get_model_registry
from app.nlp.pipeline import PipelineResult, run_pipeline
from app.nlp.resources import content_sha
from app.localization.output import (
    build_localized_output,
    resolve_target_language,
)
from app.nlp.languages import Language
from app.nlp.normalizer import (
    LanguageComponent,
    LanguageIdentification,
    build_script_profile,
)
from app.nlp.terminology import get_terminology_index
from app.research.cohort import get_cohort_reference
from app.schemas.assessment import (
    CohortContextOut,
    LanguageComponentOut,
    LocalizedOutputOut,
    AssessmentResponse,
    AssessmentSummary,
    DecisionOut,
    DisclaimerOut,
    DurationOut,
    EntityOut,
    EvidenceOut,
    EvidenceSourceOut,
    ExplanationStepOut,
    LanguageInfo,
    PipelineTelemetryOut,
    ProvenanceOut,
    RiskFactorOut,
    SymptomOut,
)

logger = get_logger(__name__)

#: Stage keys used in ``model_predictions.stage``.
STAGE_GROUNDING = "concept_grounding"
STAGE_QUERY_EMBEDDING = "query_embedding"

#: How much input text to show in a history row.
PREVIEW_CHARS = 160


# ===========================================================================
# Model version bookkeeping
# ===========================================================================
def get_or_create_model_version(
    session: Session, settings: Settings | None = None
) -> ModelVersion | None:
    """Upsert the row describing the encoder that produced this result.

    Keyed on (role, name, revision, config fingerprint) so a threshold change
    creates a new row: two assessments with different extraction settings are
    never attributed to the same "model version".
    """
    settings = settings or get_settings()
    registry = get_model_registry()
    try:
        encoder = registry.get_encoder(ModelRole.CONCEPT, settings)
    except Exception:  # noqa: BLE001 - provenance must not break an assessment
        logger.warning("could not resolve encoder for provenance record")
        return None

    fingerprint = settings.resource_fingerprint()
    revision = encoder.revision or ""
    existing = session.execute(
        select(ModelVersion)
        .where(ModelVersion.role == str(ModelRole.CONCEPT))
        .where(ModelVersion.model_name == encoder.model_name)
        .where(ModelVersion.revision == revision)
        .where(ModelVersion.config_fingerprint == fingerprint)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    info = encoder.info
    created = ModelVersion(
        role=str(ModelRole.CONCEPT),
        provider=settings.clinical_model_provider,
        model_name=encoder.model_name,
        revision=revision,
        task=info.task,
        architecture=info.architecture,
        num_parameters=info.num_parameters,
        embedding_dim=info.embedding_dim,
        max_sequence_length=info.max_sequence_length,
        device=info.device,
        is_fine_tuned=info.is_fine_tuned,
        config_fingerprint=fingerprint,
        is_active=True,
        notes=f"extraction_backend={settings.extraction_backend}",
    )
    session.add(created)
    session.flush()
    return created


# ===========================================================================
# Persistence
# ===========================================================================
def persist_assessment(
    session: Session,
    result: PipelineResult,
    settings: Settings | None = None,
    requested_language: str | None = None,
    input_method: str = "text",
    speech_language: str | None = None,
) -> Assessment:
    """Write a completed pipeline run and all its child rows.

    ``requested_language`` records an explicit output-language choice by the
    caller. It affects presentation only; the clinical rows written here are the
    language-independent canonical concepts either way.

    ``input_method`` and ``speech_language`` are provenance. A dictated transcript
    reaches this function having travelled the identical pipeline as typed text, so
    these fields describe *how the text arrived* and never influence what was
    extracted from it.
    """
    settings = settings or get_settings()
    output_language = resolve_target_language(result.language, requested_language)
    model_version = get_or_create_model_version(session, settings)
    # Recorded per assessment so a stored result remains attributable to the
    # exact knowledge release that produced its evidence.
    corpus_version = session.execute(
        select(KnowledgeDocument.corpus_version)
        .where(KnowledgeDocument.is_active.is_(True))
        .order_by(KnowledgeDocument.corpus_version.desc())
        .limit(1)
    ).scalar_one_or_none()

    assessment = Assessment(
        id=uuid.uuid4(),
        input_text=result.normalized.original,
        input_text_sha=content_sha(result.normalized.original),
        input_char_count=len(result.normalized.original),
        input_word_count=len(result.normalized.original.split()),
        normalized_text=result.normalized.text,
        detected_language=result.language.language.value,
        language_confidence=result.language.confidence,
        output_language=str(output_language),
        requested_language=(str(requested_language) if requested_language else None),
        input_method=input_method,
        # Only meaningful for dictation; storing a tag for typed input would imply
        # a recognition step that never happened.
        speech_language=(speech_language if input_method == "voice" else None),
        script_profile={
            **result.language.script_profile.to_dict(),
            "hinglish_marker_count": result.language.hinglish_marker_count,
            "hinglish_marker_ratio": result.language.hinglish_marker_ratio,
            "reason": result.language.reason,
            # Language composition is stored so the response can be rebuilt from
            # the database alone. That is what keeps a GET byte-identical to the
            # POST that created it, rather than re-running detection later.
            "primary_language": str(result.language.primary_language),
            "is_uncertain": result.language.is_uncertain,
            "is_mixed": result.language.is_mixed,
            "components": [c.to_dict() for c in result.language.components],
        },
        status="completed",
        processing_ms=result.total_ms,
        stage_timings_ms=result.stage_timings_ms,
        request_id=request_id_var.get() or None,
        model_version_id=model_version.id if model_version else None,
        ruleset_id=result.ruleset_id,
        extraction_backend=result.extraction.backend,
        corpus_version=corpus_version,
        terminology_version=result.terminology_version,
        config_fingerprint=result.resource_fingerprint,
        app_version=settings.app_version,
    )
    session.add(assessment)
    session.flush()

    # -- entities ---------------------------------------------------------
    concept_ids = _concept_id_map(session, result)
    for entity in result.extraction.entities:
        session.add(
            AssessmentEntity(
                assessment_id=assessment.id,
                entity_type=entity.entity_type,
                mention_text=entity.mention_text[:512],
                char_start=entity.char_start,
                char_end=entity.char_end,
                concept_id=concept_ids.get(entity.concept_key or ""),
                concept_key=entity.concept_key,
                normalized_value=entity.normalized_value,
                confidence=entity.confidence,
                extraction_method=entity.extraction_method,
                score_components=entity.score_components or None,
                is_negated=entity.is_negated,
                negation_cue=entity.negation_cue,
            )
        )

    # -- symptoms ---------------------------------------------------------
    for symptom in result.symptoms:
        session.add(
            AssessmentSymptom(
                assessment_id=assessment.id,
                concept_id=concept_ids.get(symptom.concept_key),
                concept_key=symptom.concept_key,
                label_en=symptom.label_en,
                label_hi=symptom.label_hi,
                semantic_group=symptom.semantic_group,
                confidence=symptom.confidence,
                mention_count=symptom.mention_count,
                is_negated=symptom.is_negated,
                body_locations=symptom.body_locations or None,
                severity_concept_key=symptom.severity_concept_key,
                duration_days=symptom.duration_days,
                temporal_pattern_keys=symptom.temporal_pattern_keys or None,
            )
        )

    # -- risk factors -----------------------------------------------------
    for risk in result.risk_factors:
        session.add(
            AssessmentRiskFactor(
                assessment_id=assessment.id,
                concept_id=concept_ids.get(risk.concept_key),
                concept_key=risk.concept_key,
                label_en=risk.label_en,
                label_hi=risk.label_hi,
                entity_type=risk.entity_type,
                confidence=risk.confidence,
                is_negated=risk.is_negated,
                evidence_mention=(risk.evidence_mention or "")[:512] or None,
            )
        )

    # -- raw model output -------------------------------------------------
    extraction = result.extraction
    session.add(
        ModelPrediction(
            assessment_id=assessment.id,
            model_version_id=model_version.id if model_version else None,
            stage=STAGE_GROUNDING,
            task="feature-extraction",
            output={
                "backend": extraction.backend,
                "model_name": extraction.model_name,
                "model_revision": extraction.model_revision,
                "candidate_span_count": extraction.candidate_count,
                "embedded_span_count": extraction.embedded_count,
                "word_token_count": extraction.token_count,
                "subword_tokens": extraction.subword_preview,
                "backend_notes": extraction.backend_notes,
                # Trimmed: the full trace can be large for long inputs and the
                # top entries are what the UI displays.
                "grounding_trace": extraction.grounding_trace[:40],
            },
            latency_ms=extraction.inference_latency_ms,
            input_token_count=extraction.token_count,
        )
    )
    retrieval = result.retrieval
    session.add(
        ModelPrediction(
            assessment_id=assessment.id,
            model_version_id=model_version.id if model_version else None,
            stage=STAGE_QUERY_EMBEDDING,
            task="feature-extraction",
            output={
                "queries": retrieval.queries,
                "index_size": retrieval.index_size,
                "vector_store_backend": retrieval.backend,
                "embedding_latency_ms": round(retrieval.embedding_latency_ms, 3),
            },
            latency_ms=retrieval.latency_ms,
        )
    )

    # -- retrieval results ------------------------------------------------
    seen_retrieval: set[tuple[int | None, str]] = set()
    for evidence in retrieval.evidence:
        key = (evidence.chunk.chunk_id, evidence.query_key)
        if key in seen_retrieval:
            continue
        seen_retrieval.add(key)
        session.add(
            RetrievalResult(
                assessment_id=assessment.id,
                chunk_id=evidence.chunk.chunk_id,
                document_id=evidence.chunk.document_id,
                query_key=evidence.query_key,
                query_text=evidence.query_text,
                rank=evidence.rank,
                score=evidence.score,
                fused_score=evidence.fused_score,
            )
        )

    # -- decision ---------------------------------------------------------
    decision = result.decision
    session.add(
        AssessmentDecision(
            assessment_id=assessment.id,
            ruleset_id=result.ruleset_id,
            indicator_score=decision.indicator_score,
            max_assessable_score=decision.max_assessable_score,
            assessed_item_count=decision.assessed_item_count,
            unassessed_item_count=decision.unassessed_item_count,
            evidence_strength=decision.evidence_strength,
            category_key=decision.category_key,
            category_label=decision.category_label,
            category_label_hi=decision.category_label_hi,
            recommendation_key=decision.recommendation_key,
            recommendation_text=decision.recommendation_text,
            recommendation_text_hi=decision.recommendation_text_hi,
            components=[indicator.to_dict() for indicator in decision.indicators],
            modifiers=[modifier.to_dict() for modifier in decision.modifiers],
            red_flags=[flag.to_dict() for flag in decision.red_flags],
            context_notes=decision.context_notes,
            limitations=decision.limitations,
        )
    )

    # -- explanation ------------------------------------------------------
    for index, step in enumerate(result.explanation):
        session.add(
            AssessmentExplanation(
                assessment_id=assessment.id,
                step_index=index,
                stage=step.stage,
                title=step.title[:255],
                detail=step.detail,
                evidence=step.evidence or None,
            )
        )

    session.flush()
    logger.info(
        "assessment persisted",
        extra={
            "assessment_id": str(assessment.id),
            "entities": len(result.extraction.entities),
            "evidence": len(retrieval.evidence),
            "score": decision.indicator_score,
        },
    )
    return assessment


def _concept_id_map(session: Session, result: PipelineResult) -> dict[str, int]:
    """Resolve concept keys used in this run to their database ids."""
    from app.db.models import TerminologyConcept

    keys = {
        entity.concept_key
        for entity in result.extraction.entities
        if entity.concept_key
    }
    if not keys:
        return {}
    rows = session.execute(
        select(TerminologyConcept.concept_key, TerminologyConcept.id).where(
            TerminologyConcept.concept_key.in_(keys)
        )
    ).all()
    return {key: identifier for key, identifier in rows}


# ===========================================================================
# Reading back
# ===========================================================================
def _load(session: Session, assessment_id: uuid.UUID) -> Assessment:
    assessment = session.execute(
        select(Assessment)
        .where(Assessment.id == assessment_id)
        .options(
            selectinload(Assessment.entities).selectinload(AssessmentEntity.concept),
            selectinload(Assessment.symptoms),
            selectinload(Assessment.risk_factors),
            selectinload(Assessment.predictions),
            selectinload(Assessment.retrieval_results).selectinload(RetrievalResult.chunk),
            selectinload(Assessment.retrieval_results).selectinload(RetrievalResult.document),
            selectinload(Assessment.decision),
            selectinload(Assessment.explanations),
            selectinload(Assessment.ruleset),
        )
    ).scalar_one_or_none()
    if assessment is None:
        raise ResourceNotFoundError(
            f"Assessment {assessment_id} not found", detail={"assessment_id": str(assessment_id)}
        )
    return assessment


def _disclaimer_from(assessment: Assessment, settings: Settings) -> DisclaimerOut:
    """Disclaimer text taken from the ruleset that produced the assessment.

    Reading it from the stored ruleset rather than from a constant means a
    historical assessment always shows the safety wording that applied when it
    was generated.
    """
    safety: dict[str, Any] = {}
    if assessment.ruleset and isinstance(assessment.ruleset.definition, dict):
        safety = assessment.ruleset.definition.get("safety") or {}
    return DisclaimerOut(
        en=str(safety.get("disclaimer_en", "")).strip()
        or (
            "This tool is a research prototype for clinical decision support. It does "
            "not provide a diagnosis and does not replace assessment by a qualified "
            "clinician."
        ),
        hi=(str(safety.get("disclaimer_hi", "")).strip() or None),
    )


def _language_display_name(language: str) -> str:
    """Human-readable name for a language value, never a bare code.

    Reads the endonym-bearing localisation bundle, so there is one source of
    truth for language names and adding a language needs no change here.
    ``mixed``/``unknown`` have no bundle and keep a readable title-case form.
    """
    from app.localization.resources import get_localization_catalogue

    catalogue = get_localization_catalogue()
    bundle = catalogue.bundles.get(language)
    if bundle is not None:
        return bundle.language_name
    return language.replace("_", " ").title()


def to_response(assessment: Assessment, settings: Settings | None = None) -> AssessmentResponse:
    """Map persisted rows to the public payload."""
    settings = settings or get_settings()
    profile = dict(assessment.script_profile or {})
    # Composition was stored at write time, so the payload is rebuilt from the
    # database rather than by re-running detection. That is what keeps a GET
    # byte-identical to the POST that produced it.
    stored_components = list(profile.pop("components", []) or [])
    primary_language = str(
        profile.pop("primary_language", "") or assessment.detected_language
    )
    is_uncertain = bool(profile.pop("is_uncertain", False))
    is_mixed = bool(profile.pop("is_mixed", len(stored_components) > 1))

    components = [
        LanguageComponentOut(
            language=str(entry.get("language", "")),
            display_name=_language_display_name(str(entry.get("language", ""))),
            share=float(entry.get("share", 0.0) or 0.0),
        )
        for entry in stored_components
        if entry.get("language")
    ]
    # Never show a bare code. For code-mixed input this reads "Hindi + English".
    display_name = (
        " + ".join(dict.fromkeys(component.display_name for component in components))
        if components
        else _language_display_name(assessment.detected_language)
    )
    language = LanguageInfo(
        language=assessment.detected_language,
        display_name=display_name,
        primary_language=primary_language,
        confidence=assessment.language_confidence or 0.0,
        is_uncertain=is_uncertain,
        is_mixed=is_mixed,
        components=components,
        requested_language=assessment.requested_language,
        reason=str(profile.pop("reason", "")),
        hinglish_marker_count=int(profile.pop("hinglish_marker_count", 0) or 0),
        hinglish_marker_ratio=float(profile.pop("hinglish_marker_ratio", 0.0) or 0.0),
        script_profile=profile,
    )

    entities = [
        EntityOut(
            entity_type=row.entity_type,
            mention_text=row.mention_text,
            char_start=row.char_start,
            char_end=row.char_end,
            confidence=row.confidence,
            extraction_method=row.extraction_method,
            concept_key=row.concept_key,
            concept_label_en=(row.concept.label_en if row.concept else None),
            concept_label_hi=(row.concept.label_hi if row.concept else None),
            semantic_group=(row.concept.semantic_group if row.concept else None),
            normalized_value=row.normalized_value,
            score_components=row.score_components,
            is_negated=row.is_negated,
            negation_cue=row.negation_cue,
        )
        for row in sorted(assessment.entities, key=lambda item: item.char_start)
    ]

    durations = [
        DurationOut(
            mention=row.mention_text,
            value=float((row.normalized_value or {}).get("value", 0.0)),
            unit=str((row.normalized_value or {}).get("unit", "")),
            duration_days=float((row.normalized_value or {}).get("duration_days", 0.0)),
            approximate=bool((row.normalized_value or {}).get("approximate", False)),
        )
        for row in assessment.entities
        if row.entity_type == "DURATION" and row.normalized_value
    ]

    symptoms = [
        SymptomOut(
            concept_key=row.concept_key,
            label_en=row.label_en,
            label_hi=row.label_hi,
            semantic_group=row.semantic_group,
            confidence=row.confidence,
            mention_count=row.mention_count,
            mentions=[
                entity.mention_text
                for entity in assessment.entities
                if entity.concept_key == row.concept_key
            ],
            is_negated=row.is_negated,
            body_locations=list(row.body_locations or []),
            severity_concept_key=row.severity_concept_key,
            duration_days=row.duration_days,
            temporal_pattern_keys=list(row.temporal_pattern_keys or []),
        )
        for row in sorted(assessment.symptoms, key=lambda item: item.confidence, reverse=True)
    ]

    risk_factors = [
        RiskFactorOut(
            concept_key=row.concept_key,
            label_en=row.label_en,
            label_hi=row.label_hi,
            entity_type=row.entity_type,
            confidence=row.confidence,
            is_negated=row.is_negated,
            evidence_mention=row.evidence_mention,
        )
        for row in sorted(assessment.risk_factors, key=lambda item: item.confidence, reverse=True)
    ]

    evidence: list[EvidenceOut] = []
    for row in sorted(assessment.retrieval_results, key=lambda item: item.rank):
        document: KnowledgeDocument | None = row.document
        if document is None:
            continue
        evidence.append(
            EvidenceOut(
                chunk_id=row.chunk_id,
                document_id=row.document_id,
                doc_key=document.doc_key,
                title=document.title,
                category=document.category,
                content=(row.chunk.content if row.chunk else document.content),
                summary=document.summary,
                chunk_index=(row.chunk.chunk_index if row.chunk else None),
                source=EvidenceSourceOut(
                    organization=document.source_organization,
                    title=document.source_title,
                    url=document.source_url,
                    type=document.source_type,
                    citation=document.source_citation,
                    publication_year=document.publication_year,
                ),
                rank=row.rank,
                similarity=row.score,
                fused_score=row.fused_score,
                query_key=row.query_key,
                query_text=row.query_text,
            )
        )

    decision_out: DecisionOut | None = None
    if assessment.decision is not None:
        row = assessment.decision
        definition = (
            assessment.ruleset.definition if assessment.ruleset else {}
        ) or {}
        band = next(
            (
                item
                for item in definition.get("evidence_strength_bands", [])
                if item.get("key") == row.evidence_strength
            ),
            {},
        )
        rule = next(
            (
                item
                for item in definition.get("recommendation_rules", [])
                if item.get("key") == row.recommendation_key
            ),
            {},
        )
        decision_out = DecisionOut(
            ruleset_key=(assessment.ruleset.ruleset_key if assessment.ruleset else ""),
            ruleset_version=(assessment.ruleset.version if assessment.ruleset else ""),
            indicator_score=row.indicator_score,
            max_assessable_score=row.max_assessable_score,
            assessed_item_count=row.assessed_item_count,
            unassessed_item_count=row.unassessed_item_count,
            evidence_strength=row.evidence_strength,
            evidence_strength_label=str(band.get("label_en", row.evidence_strength)),
            evidence_strength_detail=str(band.get("detail_en", "")).strip(),
            category_key=row.category_key,
            category_label=row.category_label,
            category_label_hi=row.category_label_hi,
            recommendation_key=row.recommendation_key,
            recommendation_label=str(rule.get("label_en", "")),
            recommendation_text=row.recommendation_text,
            recommendation_text_hi=row.recommendation_text_hi,
            indicators=list(row.components or []),
            modifiers=list(row.modifiers or []),
            red_flags=list(row.red_flags or []),
            # Previously hardcoded to an empty list, which meant the engine computed
            # the diabetes-context distinction on every assessment and it was
            # discarded before any client could see it.
            context_notes=list(row.context_notes or []),
            limitations=list(row.limitations or []),
        )

    explanation = [
        ExplanationStepOut(
            step_index=row.step_index,
            stage=row.stage,
            title=row.title,
            detail=row.detail,
            evidence=row.evidence,
        )
        for row in sorted(assessment.explanations, key=lambda item: item.step_index)
    ]

    grounding = next(
        (row for row in assessment.predictions if row.stage == STAGE_GROUNDING), None
    )
    query_stage = next(
        (row for row in assessment.predictions if row.stage == STAGE_QUERY_EMBEDDING), None
    )
    telemetry: PipelineTelemetryOut | None = None
    if grounding is not None:
        payload = grounding.output or {}
        query_payload = (query_stage.output if query_stage else {}) or {}
        telemetry = PipelineTelemetryOut(
            backend=str(payload.get("backend", assessment.extraction_backend or "")),
            model_name=str(payload.get("model_name", "")),
            model_revision=payload.get("model_revision"),
            candidate_span_count=int(payload.get("candidate_span_count", 0) or 0),
            embedded_span_count=int(payload.get("embedded_span_count", 0) or 0),
            word_token_count=int(payload.get("word_token_count", 0) or 0),
            subword_tokens=list(payload.get("subword_tokens", []) or []),
            inference_latency_ms=float(grounding.latency_ms or 0.0),
            retrieval_latency_ms=float(query_stage.latency_ms or 0.0) if query_stage else 0.0,
            retrieval_index_size=int(query_payload.get("index_size", 0) or 0),
            vector_store_backend=str(query_payload.get("vector_store_backend", "")),
            stage_timings_ms=dict(assessment.stage_timings_ms or {}),
            total_ms=float(assessment.processing_ms or 0.0),
            backend_notes=list(payload.get("backend_notes", []) or []),
        )

    return AssessmentResponse(
        id=assessment.id,
        created_at=assessment.created_at,
        status=assessment.status,
        input_text=assessment.input_text,
        normalized_text=assessment.normalized_text,
        input_char_count=assessment.input_char_count,
        input_word_count=assessment.input_word_count,
        language=language,
        entities=entities,
        symptoms=symptoms,
        risk_factors=risk_factors,
        durations=durations,
        evidence=evidence,
        decision=decision_out,
        explanation=explanation,
        telemetry=telemetry,
        provenance=ProvenanceOut(
            corpus_version=assessment.corpus_version,
            terminology_version=assessment.terminology_version,
            ruleset_key=(assessment.ruleset.ruleset_key if assessment.ruleset else None),
            ruleset_version=(assessment.ruleset.version if assessment.ruleset else None),
            extraction_backend=assessment.extraction_backend,
            config_fingerprint=assessment.config_fingerprint,
            app_version=assessment.app_version,
            model_version_id=assessment.model_version_id,
        ),
        localized_output=_localized_output_for(assessment, entities, decision_out, settings),
        cohort_context=_cohort_context_for(symptoms),
        input_method=assessment.input_method,
        speech_language=assessment.speech_language,
        disclaimer=_disclaimer_from(assessment, settings),
    )


# ===========================================================================
# Public operations
# ===========================================================================
def create_assessment(
    session: Session,
    text: str,
    settings: Settings | None = None,
    requested_language: str | None = None,
    input_method: str = "text",
    speech_language: str | None = None,
) -> AssessmentResponse:
    """Analyse, persist, and return the stored representation.

    ``requested_language`` selects the OUTPUT language only. Detection still runs
    and is still reported, and the extracted concepts, retrieved evidence and
    decision are identical either way - that separation is the point of the
    canonical representation.
    """
    settings = settings or get_settings()
    result = run_pipeline(session, text, settings)
    assessment = persist_assessment(
        session,
        result,
        settings,
        requested_language=requested_language,
        input_method=input_method,
        speech_language=speech_language,
    )
    session.commit()
    return to_response(_load(session, assessment.id), settings)


def get_assessment(
    session: Session, assessment_id: uuid.UUID, settings: Settings | None = None
) -> AssessmentResponse:
    """Fetch one stored assessment."""
    return to_response(_load(session, assessment_id), settings or get_settings())


def list_assessments(
    session: Session,
    *,
    limit: int = 20,
    offset: int = 0,
    language: str | None = None,
    evidence_strength: str | None = None,
) -> tuple[list[AssessmentSummary], int]:
    """History listing with optional filters."""
    conditions = []
    if language:
        conditions.append(Assessment.detected_language == language)

    base = select(Assessment)
    if conditions:
        base = base.where(*conditions)

    if evidence_strength:
        base = base.join(AssessmentDecision).where(
            AssessmentDecision.evidence_strength == evidence_strength
        )

    total = session.execute(
        select(func.count()).select_from(base.subquery())
    ).scalar_one()

    rows = session.execute(
        base.options(
            selectinload(Assessment.decision),
            selectinload(Assessment.symptoms),
            selectinload(Assessment.retrieval_results),
        )
        .order_by(Assessment.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).scalars()

    summaries: list[AssessmentSummary] = []
    for row in rows:
        decision = row.decision
        preview = row.input_text.strip().replace("\n", " ")
        if len(preview) > PREVIEW_CHARS:
            preview = preview[: PREVIEW_CHARS - 1].rstrip() + "\u2026"
        summaries.append(
            AssessmentSummary(
                id=row.id,
                created_at=row.created_at,
                status=row.status,
                detected_language=row.detected_language,
                input_method=row.input_method,
                input_char_count=row.input_char_count,
                input_preview=preview,
                symptom_count=len(row.symptoms),
                evidence_count=len({item.chunk_id for item in row.retrieval_results}),
                indicator_score=decision.indicator_score if decision else None,
                max_assessable_score=decision.max_assessable_score if decision else None,
                evidence_strength=decision.evidence_strength if decision else None,
                category_label=decision.category_label if decision else None,
                red_flag_count=len(decision.red_flags or []) if decision else 0,
                processing_ms=row.processing_ms,
            )
        )
    return summaries, int(total)


def delete_assessment(session: Session, assessment_id: uuid.UUID) -> None:
    """Remove an assessment and its children.

    Provided so a researcher can discard a test entry without hand-editing SQL.
    Cascades are declared on the relationships, so one delete is sufficient.
    """
    assessment = _load(session, assessment_id)
    session.delete(assessment)
    session.commit()
    logger.info("assessment deleted", extra={"assessment_id": str(assessment_id)})


__all__ = [
    "PREVIEW_CHARS",
    "STAGE_GROUNDING",
    "STAGE_QUERY_EMBEDDING",
    "create_assessment",
    "delete_assessment",
    "get_assessment",
    "get_or_create_model_version",
    "list_assessments",
    "persist_assessment",
    "to_response",
]


def _localized_output_for(
    assessment: Assessment,
    entities: list[EntityOut],
    decision: DecisionOut | None,
    settings: Settings,
) -> LocalizedOutputOut | None:
    """Render the stored assessment into its output language.

    Built from the persisted canonical concepts, not from the live pipeline, so
    the localised view of an old assessment is reproducible and matches whatever
    the POST returned. Failure here must not fail the whole response: the
    structured, language-independent payload is the authoritative result and a
    client can localise from it, so a localisation problem degrades presentation
    rather than losing the assessment.
    """
    target = assessment.output_language or assessment.detected_language
    try:
        language = Language(target)
    except ValueError:
        language = Language.ENGLISH

    try:
        from app.db.session import object_session_of

        session = object_session_of(assessment)
        terminology = get_terminology_index(session) if session is not None else None
        if terminology is None:
            return None
        identification = _identification_from(assessment)
        payload = build_localized_output(
            identification=identification,
            entities=entities,
            decision=decision,
            terminology=terminology,
            requested_language=language,
        )
        return LocalizedOutputOut.model_validate(payload.to_dict())
    except Exception:  # noqa: BLE001 - presentation must not break the payload
        logger.warning(
            "localised output could not be built",
            extra={"assessment_id": str(assessment.id), "output_language": target},
            exc_info=True,
        )
        return None


def _identification_from(assessment: Assessment) -> LanguageIdentification:
    """Reconstruct a LanguageIdentification from the stored script profile.

    Only the fields the localisation layer reads are rebuilt. Detection is never
    re-run: doing so could produce a different answer than the one stored, which
    would make an old assessment's rendering drift over time.
    """
    profile = dict(assessment.script_profile or {})
    components = tuple(
        LanguageComponent(language=Language(entry["language"]), share=float(entry.get("share", 0.0)))
        for entry in (profile.get("components") or [])
        if entry.get("language") in set(Language)
    )
    try:
        detected = Language(assessment.detected_language)
    except ValueError:
        detected = Language.UNKNOWN
    try:
        primary = Language(str(profile.get("primary_language") or assessment.detected_language))
    except ValueError:
        primary = Language.ENGLISH
    return LanguageIdentification(
        language=detected,
        confidence=float(assessment.language_confidence or 0.0),
        script_profile=build_script_profile(assessment.normalized_text or ""),
        hinglish_marker_count=int(profile.get("hinglish_marker_count", 0) or 0),
        hinglish_marker_ratio=float(profile.get("hinglish_marker_ratio", 0.0) or 0.0),
        reason=str(profile.get("reason", "")),
        components=components,
        primary_language=primary,
        is_uncertain=bool(profile.get("is_uncertain", False)),
    )


def _cohort_context_for(symptoms: list[SymptomOut]) -> CohortContextOut:
    """Place this assessment's symptom burden against the real reference cohort.

    Uses the count of distinct POSITIVE symptom concepts. Negated symptoms are
    excluded: a denied symptom is not symptom burden, and counting it would invert
    the clinical meaning.

    Returns ``available=False`` with a reason when the dataset has not been
    prepared. It never invents a percentile - a fabricated cohort comparison would
    be worse than none, because it looks like evidence.
    """
    reference = get_cohort_reference()
    if not reference.available:
        return CohortContextOut(available=False, reason=reference.reason)

    symptom_count = sum(1 for symptom in symptoms if not symptom.is_negated)
    placement = reference.symptom_percentile(symptom_count)
    if placement is None:
        return CohortContextOut(
            available=False,
            reason="Reference cohort has no symptom-score distribution.",
        )

    return CohortContextOut(
        available=True,
        cohort_size=placement.cohort_size,
        symptom_count=symptom_count,
        percentile=round(placement.percentile, 1),
        subjects_at_or_below=placement.subjects_at_or_below,
        interpretation_is_limited=placement.interpretation_is_limited,
        percentile_note=placement.note,
        symptom_pathology_caveat=reference.symptom_caveat(),
        provenance_caveat=(
            "The origin and population of the reference cohort are not documented in "
            "the supplied material, and it is age-matched at 57-63 years. No claim is "
            "made that it represents any particular population, including this user's."
        ),
    )
