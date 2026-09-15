"""Request and response schemas for the assessment endpoints."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from pydantic import Field, field_validator

from app.schemas.common import ApiModel


# ===========================================================================
# Request
# ===========================================================================
class AssessmentRequest(ApiModel):
    """Free-text symptom description submitted for analysis.

    Length bounds are validated *again* inside the pipeline against the
    configured limits. The generous bound here (``max_length``) exists only to
    stop an unbounded body from being parsed; the authoritative,
    environment-driven limits live in :class:`~app.core.config.Settings`.
    """

    text: str = Field(
        min_length=1,
        max_length=20_000,
        description="Symptom description in Hindi, Hinglish or English.",
        examples=["मेरे पैरों में तीन महीने से जलन और सुन्नपन है, रात में ज्यादा होता है"],
    )
    #: Optional client-supplied correlation id, echoed in logs. Never used for
    #: identification and never stored as personal data.
    client_reference: str | None = Field(
        default=None,
        max_length=64,
        description="Optional opaque reference for the caller's own bookkeeping.",
    )

    @field_validator("text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            msg = "text must contain non-whitespace characters"
            raise ValueError(msg)
        return value


# ===========================================================================
# Response fragments
# ===========================================================================
class LanguageInfo(ApiModel):
    """Language identification outcome and the evidence behind it."""

    language: str
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str
    script_profile: dict[str, Any]
    hinglish_marker_count: int
    hinglish_marker_ratio: float
    method: str = Field(
        default="script-ratio and function-word lexicon classifier",
        description="How the language was determined.",
    )


class EntityOut(ApiModel):
    """One extracted clinical mention.

    ``char_start``/``char_end`` index into the **original submitted text**, so a
    client can highlight the exact substring.
    """

    entity_type: str
    mention_text: str
    char_start: int
    char_end: int
    confidence: float
    extraction_method: str
    concept_key: str | None = None
    concept_label_en: str | None = None
    concept_label_hi: str | None = None
    semantic_group: str | None = None
    normalized_value: dict[str, Any] | None = None
    score_components: dict[str, Any] | None = None
    is_negated: bool = False
    negation_cue: str | None = None
    is_uncertain: bool = False


class SymptomOut(ApiModel):
    """Deduplicated symptom with aggregated attributes."""

    concept_key: str
    label_en: str
    label_hi: str | None = None
    semantic_group: str | None = None
    confidence: float
    mention_count: int
    mentions: list[str] = Field(default_factory=list)
    is_negated: bool = False
    body_locations: list[str] = Field(default_factory=list)
    severity_concept_key: str | None = None
    duration_days: float | None = None
    temporal_pattern_keys: list[str] = Field(default_factory=list)


class RiskFactorOut(ApiModel):
    concept_key: str
    label_en: str
    label_hi: str | None = None
    entity_type: str
    confidence: float
    is_negated: bool = False
    evidence_mention: str | None = None


class DurationOut(ApiModel):
    """A normalised duration expression."""

    mention: str
    value: float
    unit: str
    duration_days: float
    approximate: bool


class EvidenceSourceOut(ApiModel):
    organization: str
    title: str
    url: str
    type: str
    citation: str | None = None
    publication_year: int | None = None


class EvidenceOut(ApiModel):
    """A retrieved knowledge passage with its provenance and scores."""

    chunk_id: int | None = None
    document_id: int | None = None
    doc_key: str
    title: str
    category: str
    content: str
    summary: str | None = None
    chunk_index: int | None = None
    source: EvidenceSourceOut
    rank: int
    similarity: float
    fused_score: float | None = None
    query_key: str
    query_text: str
    contributing_queries: list[dict[str, Any]] = Field(default_factory=list)


class IndicatorOut(ApiModel):
    """One screening indicator and whether the text supported it."""

    key: str
    instrument_item: int | None = None
    label_en: str
    label_hi: str | None = None
    points: float
    awarded_points: float
    polarity: str
    fired: bool
    status: str = Field(
        description="supported | explicitly_denied | not_addressed | blocked",
    )
    matched_concepts: list[dict[str, Any]] = Field(default_factory=list)
    blocked_reason: str | None = None
    rationale: str | None = None


class ModifierOut(ApiModel):
    key: str
    label_en: str
    label_hi: str | None = None
    note_en: str
    escalates_recommendation: bool = False


class RedFlagOut(ApiModel):
    key: str
    label_en: str
    label_hi: str | None = None
    detail_en: str
    source_url: str | None = None
    matched_concepts: list[str] = Field(default_factory=list)
    matched_mentions: list[str] = Field(default_factory=list)


class DecisionOut(ApiModel):
    """Decision-support outcome.

    Note the deliberate vocabulary: ``indicator_score``, ``evidence_strength``,
    ``category`` and ``recommendation`` - never "diagnosis" and never
    "probability of disease".
    """

    ruleset_key: str
    ruleset_version: str
    indicator_score: float
    max_assessable_score: float
    assessed_item_count: int
    unassessed_item_count: int
    evidence_strength: str
    evidence_strength_label: str
    evidence_strength_detail: str
    category_key: str
    category_label: str
    category_label_hi: str | None = None
    recommendation_key: str
    recommendation_label: str
    recommendation_text: str
    recommendation_text_hi: str | None = None
    indicators: list[IndicatorOut] = Field(default_factory=list)
    modifiers: list[ModifierOut] = Field(default_factory=list)
    red_flags: list[RedFlagOut] = Field(default_factory=list)
    context_notes: list[dict[str, Any]] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class ExplanationStepOut(ApiModel):
    step_index: int
    stage: str
    title: str
    detail: str
    evidence: dict[str, Any] | None = None


class PipelineTelemetryOut(ApiModel):
    """Observable facts about the run; drives the dashboard and the model page."""

    backend: str
    model_name: str
    model_revision: str | None = None
    candidate_span_count: int
    embedded_span_count: int
    word_token_count: int
    subword_tokens: list[str] = Field(default_factory=list)
    inference_latency_ms: float
    retrieval_latency_ms: float
    retrieval_index_size: int
    vector_store_backend: str
    stage_timings_ms: dict[str, float] = Field(default_factory=dict)
    total_ms: float
    backend_notes: list[str] = Field(default_factory=list)


class ProvenanceOut(ApiModel):
    """Everything needed to reproduce a stored result."""

    corpus_version: str | None = None
    terminology_version: str | None = None
    ruleset_key: str | None = None
    ruleset_version: str | None = None
    extraction_backend: str | None = None
    config_fingerprint: str | None = None
    app_version: str | None = None
    model_version_id: int | None = None


class DisclaimerOut(ApiModel):
    """Medical safety text, sourced from the active ruleset - not from code."""

    en: str
    hi: str | None = None


class AssessmentResponse(ApiModel):
    """Full assessment payload returned by POST and GET."""

    id: uuid.UUID
    created_at: dt.datetime
    status: str
    input_text: str
    normalized_text: str | None = None
    input_char_count: int
    input_word_count: int
    language: LanguageInfo
    entities: list[EntityOut] = Field(default_factory=list)
    symptoms: list[SymptomOut] = Field(default_factory=list)
    risk_factors: list[RiskFactorOut] = Field(default_factory=list)
    durations: list[DurationOut] = Field(default_factory=list)
    evidence: list[EvidenceOut] = Field(default_factory=list)
    decision: DecisionOut | None = None
    explanation: list[ExplanationStepOut] = Field(default_factory=list)
    telemetry: PipelineTelemetryOut | None = None
    provenance: ProvenanceOut | None = None
    disclaimer: DisclaimerOut


class AssessmentSummary(ApiModel):
    """Compact row for the history list."""

    id: uuid.UUID
    created_at: dt.datetime
    status: str
    detected_language: str
    input_char_count: int
    input_preview: str = Field(description="Truncated input text for display.")
    symptom_count: int
    evidence_count: int
    indicator_score: float | None = None
    max_assessable_score: float | None = None
    evidence_strength: str | None = None
    category_label: str | None = None
    red_flag_count: int = 0
    processing_ms: float | None = None


__all__ = [
    "AssessmentRequest",
    "AssessmentResponse",
    "AssessmentSummary",
    "DecisionOut",
    "DisclaimerOut",
    "DurationOut",
    "EntityOut",
    "EvidenceOut",
    "EvidenceSourceOut",
    "ExplanationStepOut",
    "IndicatorOut",
    "LanguageInfo",
    "ModifierOut",
    "PipelineTelemetryOut",
    "ProvenanceOut",
    "RedFlagOut",
    "RiskFactorOut",
    "SymptomOut",
]
