"""Schemas for knowledge base, model info, statistics and evaluation endpoints."""

from __future__ import annotations

import datetime as dt
from typing import Any

from pydantic import Field

from app.schemas.common import ApiModel, SourceRef


# ===========================================================================
# Knowledge base
# ===========================================================================
class KnowledgeChunkOut(ApiModel):
    id: int
    chunk_index: int
    content: str
    char_start: int
    char_end: int
    embedding_model: str | None = None
    embedding_dim: int | None = None


class KnowledgeDocumentSummary(ApiModel):
    id: int
    doc_key: str
    title: str
    category: str
    summary: str | None = None
    language: str
    source: SourceRef
    corpus_version: str
    chunk_count: int
    related_concepts: list[str] = Field(default_factory=list)


class KnowledgeDocumentDetail(KnowledgeDocumentSummary):
    content: str
    content_sha: str
    chunks: list[KnowledgeChunkOut] = Field(default_factory=list)
    created_at: dt.datetime
    updated_at: dt.datetime


class KnowledgeStatus(ApiModel):
    """Whether the knowledge base is usable, and what is in it."""

    ready: bool = Field(description="True when embedded chunks exist for retrieval.")
    document_count: int
    active_document_count: int
    chunk_count: int
    embedded_chunk_count: int
    corpus_versions: list[str] = Field(default_factory=list)
    categories: dict[str, int] = Field(default_factory=dict)
    source_organizations: dict[str, int] = Field(default_factory=dict)
    embedding_models: dict[str, int] = Field(default_factory=dict)
    terminology: dict[str, Any] = Field(default_factory=dict)
    active_ruleset: dict[str, Any] | None = None
    message: str | None = Field(
        default=None, description="Actionable hint when the knowledge base is not ready."
    )


class TerminologyConceptOut(ApiModel):
    concept_key: str
    entity_type: str
    label_en: str
    label_hi: str | None = None
    semantic_group: str | None = None
    description: str | None = None
    is_matchable: bool
    variant_count: int
    variants_by_language: dict[str, int] = Field(default_factory=dict)


# ===========================================================================
# Model information
# ===========================================================================
class LoadedModelOut(ApiModel):
    role: str
    provider: str
    name: str
    revision: str | None = None
    task: str
    architecture: str | None = None
    num_parameters: int | None = None
    embedding_dim: int | None = None
    max_sequence_length: int | None = None
    pooling: str | None = None
    device: str
    is_fine_tuned: bool
    load_seconds: float | None = None
    tokenizer_vocab_size: int | None = None


class ExtractionBackendStatus(ApiModel):
    """Availability of one extraction backend, stated honestly."""

    backend: str
    active: bool
    available: bool
    configured: bool = True
    artifact_present: bool | None = None
    checkpoint_path: str | None = None
    base_model: str | None = None
    note: str | None = None
    train_command: str | None = None


class ModelInfoResponse(ApiModel):
    app_name: str
    app_version: str
    app_env: str
    device_requested: str
    loaded_models: list[LoadedModelOut] = Field(default_factory=list)
    load_errors: dict[str, str] = Field(default_factory=dict)
    extraction_backends: list[ExtractionBackendStatus] = Field(default_factory=list)
    configuration: dict[str, Any] = Field(default_factory=dict)
    resource_versions: dict[str, str] = Field(default_factory=dict)
    #: Why these models were chosen, recorded so the UI can show the rationale
    #: without a human retyping it. Sourced from the model selection notes.
    selection_notes: list[str] = Field(default_factory=list)


# ===========================================================================
# Statistics (researcher dashboard)
# ===========================================================================
class CountedItem(ApiModel):
    key: str
    label: str | None = None
    count: int


class StatisticsResponse(ApiModel):
    """Aggregates computed from the database.

    Every field is derived from stored rows. When no assessments exist the
    collections are empty and ``has_data`` is false, so the UI can say so
    rather than render fabricated numbers.
    """

    has_data: bool
    total_assessments: int
    completed_assessments: int
    failed_assessments: int
    first_assessment_at: dt.datetime | None = None
    last_assessment_at: dt.datetime | None = None
    assessments_by_language: list[CountedItem]
    #: Language each result was RENDERED in, as distinct from detected.
    assessments_by_output_language: list[CountedItem] = Field(default_factory=list)
    #: Typed vs spoken volumes.
    assessments_by_input_method: list[CountedItem] = Field(default_factory=list)
    #: Language crossed with input method, e.g. "hindi / voice". The slice that
    #: supports cross-method comparison; neither marginal alone shows it.
    assessments_by_language_and_method: list[CountedItem] = Field(default_factory=list)
    assessments_by_evidence_strength: list[CountedItem] = Field(default_factory=list)
    assessments_by_category: list[CountedItem] = Field(default_factory=list)
    assessments_by_recommendation: list[CountedItem] = Field(default_factory=list)
    symptom_frequencies: list[CountedItem] = Field(default_factory=list)
    risk_factor_frequencies: list[CountedItem] = Field(default_factory=list)
    entity_type_frequencies: list[CountedItem] = Field(default_factory=list)
    indicator_fire_counts: list[CountedItem] = Field(default_factory=list)
    confidence_statistics: dict[str, float] | None = None
    indicator_score_statistics: dict[str, float] | None = None
    retrieval_statistics: dict[str, float] | None = None
    latency_statistics: dict[str, float] | None = None
    negation_rate: float | None = None
    red_flag_assessment_count: int = 0
    model_versions: list[dict[str, Any]] = Field(default_factory=list)
    knowledge: dict[str, Any] = Field(default_factory=dict)
    daily_counts: list[dict[str, Any]] = Field(default_factory=list)


# ===========================================================================
# Evaluation
# ===========================================================================
class EvaluationReportOut(ApiModel):
    """One evaluation report read from disk.

    ``available=False`` with a ``message`` is returned when a report has not been
    produced yet - the API never invents metrics.
    """

    name: str
    available: bool
    message: str | None = None
    generated_at: str | None = None
    command: str | None = None
    payload: dict[str, Any] | None = None


class EvaluationIndexResponse(ApiModel):
    report_directory: str
    reports: list[EvaluationReportOut] = Field(default_factory=list)


# ===========================================================================
# Health & meta
# ===========================================================================
class ComponentHealth(ApiModel):
    name: str
    status: str = Field(description="ok | degraded | unavailable")
    detail: str | None = None
    metrics: dict[str, Any] | None = None


class HealthResponse(ApiModel):
    status: str = Field(description="ok | degraded")
    app_name: str
    app_version: str
    app_env: str
    timestamp: dt.datetime
    uptime_seconds: float
    components: list[ComponentHealth] = Field(default_factory=list)


class MetaResponse(ApiModel):
    """Application identity and safety text for the frontend shell.

    The frontend reads its title and disclaimer from here rather than hardcoding
    them, so ``APP_NAME`` and the ruleset disclaimer are the single source of
    truth.
    """

    app_name: str
    app_short_name: str
    app_version: str
    app_env: str
    api_prefix: str
    disclaimer_en: str
    disclaimer_hi: str | None = None
    input_min_chars: int
    input_max_chars: int
    supported_languages: list[dict[str, str]] = Field(default_factory=list)
    example_inputs: list[dict[str, str]] = Field(default_factory=list)
    entity_types: list[str] = Field(default_factory=list)
    knowledge_categories: list[str] = Field(default_factory=list)


__all__ = [
    "ComponentHealth",
    "CountedItem",
    "EvaluationIndexResponse",
    "EvaluationReportOut",
    "ExtractionBackendStatus",
    "HealthResponse",
    "KnowledgeChunkOut",
    "KnowledgeDocumentDetail",
    "KnowledgeDocumentSummary",
    "KnowledgeStatus",
    "LoadedModelOut",
    "MetaResponse",
    "ModelInfoResponse",
    "StatisticsResponse",
    "TerminologyConceptOut",
]
