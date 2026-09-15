"""End-to-end analysis pipeline.

Stage order
-----------
::

    raw text
       -> validate            (length limits from config)
       -> normalise           (offset-preserving)
       -> identify language   (script ratio + marker lexicon)
       -> tokenise            (words; the transformer does its own subwords)
       -> transformer inference + concept grounding
       -> attribute extraction (duration, onset, negation, uncertainty)
       -> aggregate into symptoms / risk factors
       -> retrieve knowledge  (multi-query + RRF fusion)
       -> decision engine     (deterministic, declarative ruleset)
       -> explanation trace

This module orchestrates only. Each stage lives in its own module and is
independently testable, and every stage is timed so the researcher dashboard can
show where latency actually goes.

Separation from persistence is deliberate: :func:`run_pipeline` returns a plain
result object and writes nothing. ``app.services.assessment_service`` owns the
database. That means the evaluation scripts can run the pipeline over a test set
without touching production tables.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import DecisionRulesUnavailableError, InputValidationError
from app.core.logging import get_logger, safe_text_meta
from app.db.models import DecisionRuleset
from app.decision.engine import DecisionOutcome, evaluate
from app.explain.builder import ExplanationStep, build_explanation
from app.knowledge.retriever import (
    RetrievalOutcome,
    build_queries,
    retrieve,
)
from app.nlp.extraction import ExtractedEntity, ExtractionResult, extract_entities
from app.nlp.normalizer import (
    Language,
    LanguageIdentification,
    NormalizedText,
    identify_language,
    normalize_text,
    tokenize,
)
from app.nlp.resources import LinguisticResources, get_linguistic_resources
from app.nlp.terminology import TerminologyIndex, get_terminology_index

logger = get_logger(__name__)


@dataclass(slots=True)
class SymptomSummary:
    """Deduplicated symptom with its aggregated attributes."""

    concept_key: str
    label_en: str
    label_hi: str | None
    semantic_group: str | None
    confidence: float
    mention_count: int
    mentions: list[str]
    is_negated: bool
    body_locations: list[str] = field(default_factory=list)
    severity_concept_key: str | None = None
    duration_days: float | None = None
    temporal_pattern_keys: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "concept_key": self.concept_key,
            "label_en": self.label_en,
            "label_hi": self.label_hi,
            "semantic_group": self.semantic_group,
            "confidence": round(self.confidence, 4),
            "mention_count": self.mention_count,
            "mentions": self.mentions,
            "is_negated": self.is_negated,
            "body_locations": self.body_locations,
            "severity_concept_key": self.severity_concept_key,
            "duration_days": self.duration_days,
            "temporal_pattern_keys": self.temporal_pattern_keys,
        }


@dataclass(slots=True)
class RiskFactorSummary:
    concept_key: str
    label_en: str
    label_hi: str | None
    entity_type: str
    confidence: float
    is_negated: bool
    evidence_mention: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "concept_key": self.concept_key,
            "label_en": self.label_en,
            "label_hi": self.label_hi,
            "entity_type": self.entity_type,
            "confidence": round(self.confidence, 4),
            "is_negated": self.is_negated,
            "evidence_mention": self.evidence_mention,
        }


@dataclass(slots=True)
class PipelineResult:
    """Complete analysis output, not yet persisted."""

    normalized: NormalizedText
    language: LanguageIdentification
    extraction: ExtractionResult
    retrieval: RetrievalOutcome
    decision: DecisionOutcome
    explanation: list[ExplanationStep]
    symptoms: list[SymptomSummary]
    risk_factors: list[RiskFactorSummary]
    ruleset_id: int | None
    ruleset_key: str
    ruleset_version: str
    terminology_version: str
    stage_timings_ms: dict[str, float]
    total_ms: float
    resource_fingerprint: str

    @property
    def entities(self) -> list[ExtractedEntity]:
        return self.extraction.entities


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def validate_input(text: str, settings: Settings | None = None) -> str:
    """Check the raw text against configured limits.

    Runs before any model work: rejecting a 50k-character paste costs nothing
    here and would cost seconds of pointless inference otherwise.
    """
    settings = settings or get_settings()
    if text is None:
        raise InputValidationError(
            "No text supplied", user_message="Please enter a description of your symptoms."
        )
    stripped = text.strip()
    if not stripped:
        raise InputValidationError(
            "Empty input", user_message="Please enter a description of your symptoms."
        )
    if len(stripped) < settings.input_min_chars:
        raise InputValidationError(
            f"Input shorter than {settings.input_min_chars} characters",
            user_message=(
                f"Please write at least {settings.input_min_chars} characters so the "
                "text can be analysed."
            ),
            detail={"min_chars": settings.input_min_chars, "received": len(stripped)},
        )
    if len(stripped) > settings.input_max_chars:
        raise InputValidationError(
            f"Input longer than {settings.input_max_chars} characters",
            user_message=(
                f"Please shorten the description to {settings.input_max_chars} "
                "characters or fewer."
            ),
            detail={"max_chars": settings.input_max_chars, "received": len(stripped)},
        )
    return stripped


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------
def _nearest_concept_key(
    target: ExtractedEntity, candidates: list[ExtractedEntity]
) -> str | None:
    """Concept of the candidate whose span is closest to ``target``.

    Used to attach a severity or location to the symptom it most plausibly
    qualifies. Proximity in characters is a deliberately simple heuristic; it is
    documented as such in ``docs/NLP_PIPELINE.md`` and is only used for display
    grouping, never for scoring.
    """
    if not candidates:
        return None
    best = min(
        candidates,
        key=lambda candidate: min(
            abs(candidate.char_start - target.char_end),
            abs(target.char_start - candidate.char_end),
        ),
    )
    return best.concept_key


def summarise(
    entities: list[ExtractedEntity],
) -> tuple[list[SymptomSummary], list[RiskFactorSummary]]:
    """Fold entities into symptom-level and risk-factor-level summaries."""
    locations = [entity for entity in entities if entity.entity_type == "BODY_LOCATION"]
    severities = [entity for entity in entities if entity.entity_type == "SEVERITY"]
    patterns = [entity for entity in entities if entity.entity_type == "TEMPORAL_PATTERN"]
    durations = [
        entity
        for entity in entities
        if entity.entity_type == "DURATION" and entity.normalized_value
    ]
    max_duration = (
        max(
            (
                float(entity.normalized_value.get("duration_days", 0.0))
                for entity in durations
                if entity.normalized_value
            ),
            default=None,
        )
        if durations
        else None
    )
    pattern_keys = [entity.concept_key for entity in patterns if entity.concept_key]
    location_keys = [entity.concept_key for entity in locations if entity.concept_key]

    symptoms: dict[str, SymptomSummary] = {}
    risk_factors: dict[str, RiskFactorSummary] = {}

    for entity in entities:
        if not entity.concept_key:
            continue
        if entity.entity_type in {"SYMPTOM", "RED_FLAG"}:
            existing = symptoms.get(entity.concept_key)
            if existing is None:
                symptoms[entity.concept_key] = SymptomSummary(
                    concept_key=entity.concept_key,
                    label_en=entity.concept_label_en or entity.concept_key,
                    label_hi=entity.concept_label_hi,
                    semantic_group=entity.semantic_group,
                    confidence=entity.confidence,
                    mention_count=1,
                    mentions=[entity.mention_text],
                    is_negated=entity.is_negated,
                    body_locations=location_keys,
                    severity_concept_key=_nearest_concept_key(entity, severities),
                    duration_days=max_duration,
                    temporal_pattern_keys=pattern_keys,
                )
            else:
                existing.mention_count += 1
                existing.mentions.append(entity.mention_text)
                existing.confidence = max(existing.confidence, entity.confidence)
                existing.is_negated = existing.is_negated and entity.is_negated
        elif entity.entity_type in {"RISK_FACTOR", "MEDICAL_HISTORY"}:
            existing_risk = risk_factors.get(entity.concept_key)
            if existing_risk is None:
                risk_factors[entity.concept_key] = RiskFactorSummary(
                    concept_key=entity.concept_key,
                    label_en=entity.concept_label_en or entity.concept_key,
                    label_hi=entity.concept_label_hi,
                    entity_type=entity.entity_type,
                    confidence=entity.confidence,
                    is_negated=entity.is_negated,
                    evidence_mention=entity.mention_text,
                )
            else:
                existing_risk.confidence = max(existing_risk.confidence, entity.confidence)

    return (
        sorted(symptoms.values(), key=lambda item: item.confidence, reverse=True),
        sorted(risk_factors.values(), key=lambda item: item.confidence, reverse=True),
    )


# ---------------------------------------------------------------------------
# Ruleset access
# ---------------------------------------------------------------------------
def load_active_ruleset(session: Session) -> DecisionRuleset:
    """Fetch the single active ruleset, or fail with an actionable message."""
    ruleset = session.execute(
        select(DecisionRuleset)
        .where(DecisionRuleset.is_active.is_(True))
        .order_by(DecisionRuleset.created_at.desc())
    ).scalars().first()
    if ruleset is None:
        raise DecisionRulesUnavailableError(
            "No active decision ruleset found in the database.",
            detail={"hint": "Run scripts/init_knowledge.py to ingest the ruleset."},
        )
    return ruleset


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def run_pipeline(
    session: Session,
    raw_text: str,
    settings: Settings | None = None,
    resources: LinguisticResources | None = None,
    terminology: TerminologyIndex | None = None,
) -> PipelineResult:
    """Analyse one free-text input end to end."""
    settings = settings or get_settings()
    resources = resources or get_linguistic_resources()
    timings: dict[str, float] = {}
    started = time.perf_counter()

    def mark(stage: str, since: float) -> float:
        now = time.perf_counter()
        timings[stage] = round((now - since) * 1000.0, 3)
        return now

    text = validate_input(raw_text, settings)
    logger.info("pipeline start", extra=safe_text_meta(text, settings))

    checkpoint = time.perf_counter()
    normalized = normalize_text(text, resources.normalization)
    checkpoint = mark("normalization", checkpoint)

    tokens = tokenize(normalized.text)
    language = identify_language(normalized.text, tokens, resources.normalization)
    checkpoint = mark("language_identification", checkpoint)

    terminology = terminology or get_terminology_index(session, settings)
    checkpoint = mark("terminology_index", checkpoint)

    extraction = extract_entities(normalized, terminology, resources, settings)
    checkpoint = mark("extraction", checkpoint)

    symptoms, risk_factors = summarise(extraction.entities)
    checkpoint = mark("aggregation", checkpoint)

    concept_labels: list[tuple[str, str]] = []
    for entity in extraction.entities:
        if entity.concept_key and entity.concept_label_en and not entity.is_negated:
            pair = (entity.concept_key, entity.concept_label_en)
            if pair not in concept_labels:
                concept_labels.append(pair)
    queries = build_queries(concept_labels, normalized.text)
    retrieval = retrieve(session, queries, settings)
    checkpoint = mark("retrieval", checkpoint)

    ruleset = load_active_ruleset(session)
    decision = evaluate(
        extraction.entities,
        ruleset.definition,
        ruleset_key=ruleset.ruleset_key,
        ruleset_version=ruleset.version,
    )
    checkpoint = mark("decision", checkpoint)

    explanation = build_explanation(
        normalized=normalized,
        language=language,
        extraction=extraction,
        retrieval=retrieval,
        decision=decision,
    )
    mark("explanation", checkpoint)

    total_ms = round((time.perf_counter() - started) * 1000.0, 3)
    logger.info(
        "pipeline complete",
        extra={
            "language": language.language.value,
            "entities": len(extraction.entities),
            "symptoms": len(symptoms),
            "evidence": len(retrieval.evidence),
            "score": decision.indicator_score,
            "total_ms": total_ms,
        },
    )

    return PipelineResult(
        normalized=normalized,
        language=language,
        extraction=extraction,
        retrieval=retrieval,
        decision=decision,
        explanation=explanation,
        symptoms=symptoms,
        risk_factors=risk_factors,
        ruleset_id=ruleset.id,
        ruleset_key=ruleset.ruleset_key,
        ruleset_version=ruleset.version,
        terminology_version=terminology.terminology_version,
        stage_timings_ms=timings,
        total_ms=total_ms,
        resource_fingerprint=settings.resource_fingerprint(),
    )


__all__ = [
    "Language",
    "PipelineResult",
    "RiskFactorSummary",
    "SymptomSummary",
    "load_active_ruleset",
    "run_pipeline",
    "summarise",
    "validate_input",
]
