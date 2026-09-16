"""Request and response schemas for the assessment endpoints."""

from __future__ import annotations

import re

import datetime as dt
import uuid
from typing import Any, Literal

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
        description=(
            "Symptom description in any supported language: English, Hindi, "
            "Telugu, Kannada, Malayalam, Tamil, Hinglish or code-mixed."
        ),
        examples=["मेरे पैरों में तीन महीने से जलन और सुन्नपन है, रात में ज्यादा होता है"],
    )
    #: Optional override for the OUTPUT language. Detection still runs and is
    #: still reported, so a manual choice never hides what the detector saw. This
    #: exists because detection is genuinely uncertain on short input, not because
    #: the user should have to classify their own language.
    language: str | None = Field(
        default=None,
        max_length=24,
        description=(
            "Preferred output language (english, hindi, telugu, kannada, "
            "malayalam, tamil). Omit for automatic detection. This affects "
            "presentation only - the clinical analysis is language-independent."
        ),
        examples=[None, "telugu"],
    )
    #: How the text reached the system. Provenance only: a dictated transcript
    #: travels the identical pipeline as typed text, so this never changes the
    #: analysis. Recorded so typed and spoken input can be compared in research.
    input_method: Literal["text", "voice"] = Field(
        default="text",
        description=(
            "Whether the text was typed or dictated. Does not affect analysis; "
            "recorded as provenance for cross-method comparison."
        ),
    )
    #: BCP-47 tag the browser speech engine was asked to use, e.g. "te-IN".
    #: Meaningful only when input_method is "voice".
    speech_language: str | None = Field(
        default=None,
        max_length=16,
        description=(
            "BCP-47 tag used for dictation, when input_method is 'voice'. This is "
            "the recognition language requested, NOT the detected text language - "
            "detection still runs on the transcript."
        ),
        examples=[None, "hi-IN", "te-IN"],
    )
    #: Optional client-supplied correlation id, echoed in logs. Never used for
    #: identification and never stored as personal data.
    client_reference: str | None = Field(
        default=None,
        max_length=64,
        description="Optional opaque reference for the caller's own bookkeeping.",
    )

    @field_validator("speech_language")
    @classmethod
    def _plausible_bcp47(cls, value: str | None) -> str | None:
        """Reject anything that is not a plausible language tag.

        Deliberately permissive about *which* tags are allowed: browser engines
        accept a wide and undocumented set, and rejecting a valid one here would
        block a language the engine actually supports. This only guards the shape,
        so the field cannot be used to smuggle arbitrary text into storage.
        """
        if value is None:
            return None
        candidate = value.strip()
        if not candidate:
            return None
        if not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*", candidate):
            msg = "speech_language must be a BCP-47 style tag, e.g. hi-IN"
            raise ValueError(msg)
        return candidate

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
class LanguageComponentOut(ApiModel):
    """One language present in the input, with the share it accounts for."""

    language: str
    display_name: str
    share: float = Field(ge=0.0, le=1.0)


class LanguageInfo(ApiModel):
    """Language identification outcome and the evidence behind it.

    ``language`` may be ``mixed``, which is a composition status rather than a
    language. When it is, ``components`` lists what was actually found so the UI
    can show "Hindi + English" instead of an unhelpful "mixed", and
    ``primary_language`` says which localisation bundle rendered the result.
    """

    language: str
    #: Human-readable, never a bare code. This is what the UI displays.
    display_name: str
    #: Language whose bundle rendered the output. For code-mixed input this is the
    #: dominant non-English component.
    primary_language: str
    confidence: float = Field(ge=0.0, le=1.0)
    #: True when confidence is too low to rely on, e.g. a single Latin-script
    #: word. The UI offers a manual language choice rather than silently guessing.
    is_uncertain: bool = False
    is_mixed: bool = False
    components: list[LanguageComponentOut] = Field(default_factory=list)
    #: Set when the caller overrode the output language.
    requested_language: str | None = None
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


class LocalizedLabelOut(ApiModel):
    """A display name and the language it is actually written in."""

    text: str
    label_language: str
    #: True when no validated label exists in the output language, so the English
    #: form is shown. Surfaced rather than hidden, so the reader is never misled
    #: about what has been translated.
    is_fallback: bool = False


class LocalizedItemOut(ApiModel):
    """One finding, ready to render."""

    concept_key: str
    label: LocalizedLabelOut
    mention: str | None = None
    confidence: float
    is_negated: bool = False
    is_uncertain: bool = False
    entity_type: str


class ClarificationOptionOut(ApiModel):
    """One symptom the patient can pick from in a clarifying question."""

    concept_key: str
    label: LocalizedLabelOut


class ClarificationOut(ApiModel):
    """A question put back to the patient instead of guessing a symptom.

    Present only when the input described a complaint that no symptom concept
    could be resolved from - "there is a problem in my foot". Absent whenever the
    input was clear, so the UI asks nothing unnecessary. The options are canonical
    concepts, so a client can render them as buttons and feed the choice back in.
    """

    question: str
    #: Why the question is being asked. Currently always "no_symptom_resolved".
    reason: str
    options: list[ClarificationOptionOut] = Field(default_factory=list)


class LocalizedOutputOut(ApiModel):
    """Presentation of the assessment in the user's language.

    Assembled from canonical concepts and numeric values, never by translating
    another language's rendered text. Clinical labels come from the terminology
    resource for the target language; where none exists, the English label is used
    and flagged via ``label.is_fallback``.
    """

    language: str
    locale: str
    language_display: str
    translation_status: str
    #: False for bundles not reviewed by a qualified translator. The UI states
    #: this rather than implying professional localisation.
    is_reviewed_translation: bool
    text_direction: str
    headings: dict[str, str] = Field(default_factory=dict)
    sections: dict[str, list[LocalizedItemOut]] = Field(default_factory=dict)
    summary: dict[str, Any] = Field(default_factory=dict)
    disclaimer: str
    #: Authoritative English disclaimer, carried alongside unreviewed
    #: translations of this safety-critical text.
    disclaimer_en: str | None = None
    notes: list[str] = Field(default_factory=list)
    #: A short question to ask when the input was too vague to resolve a symptom.
    #: Null when the input was clear enough to interpret.
    clarification: ClarificationOut | None = None


class CohortContextOut(ApiModel):
    """Where this symptom burden sits against the real reference cohort.

    Context, deliberately not a prediction. The reference cohort has no recorded
    neuropathy diagnosis, and in it symptom burden was NOT significantly associated
    with any objective nerve measure - so the most useful thing the dataset
    contributes is that measured caveat, carried alongside the percentile rather
    than converted into a risk score.
    """

    #: Present only when the dataset has been prepared locally.
    available: bool
    reason: str | None = None
    cohort_size: int | None = None
    symptom_count: int | None = None
    percentile: float | None = None
    subjects_at_or_below: int | None = None
    #: Always true in practice; see the caveat.
    interpretation_is_limited: bool = True
    percentile_note: str | None = None
    #: The measured symptom-vs-pathology finding from this cohort.
    symptom_pathology_caveat: dict[str, Any] | None = None
    provenance_caveat: str | None = None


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
    #: The same result rendered in the user's language. Structured data above,
    #: presentation here, so a client may ignore this entirely and localise
    #: itself from the canonical concepts.
    localized_output: LocalizedOutputOut | None = None
    #: Symptom burden placed against the real clinical cohort, when available.
    #: Context only - never a model prediction of neuropathy.
    cohort_context: CohortContextOut | None = None
    #: How this text reached the system: "text" or "voice".
    input_method: str = "text"
    #: BCP-47 tag used for dictation, when input_method is "voice".
    speech_language: str | None = None
    disclaimer: DisclaimerOut


class AssessmentSummary(ApiModel):
    """Compact row for the history list."""

    id: uuid.UUID
    created_at: dt.datetime
    status: str
    detected_language: str
    input_method: str = "text"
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
    "ClarificationOptionOut",
    "ClarificationOut",
    "DecisionOut",
    "DisclaimerOut",
    "DurationOut",
    "EntityOut",
    "EvidenceOut",
    "EvidenceSourceOut",
    "ExplanationStepOut",
    "IndicatorOut",
    "CohortContextOut",
    "LanguageComponentOut",
    "LanguageInfo",
    "LocalizedItemOut",
    "LocalizedLabelOut",
    "LocalizedOutputOut",
    "ModifierOut",
    "PipelineTelemetryOut",
    "ProvenanceOut",
    "RedFlagOut",
    "RiskFactorOut",
    "SymptomOut",
]
