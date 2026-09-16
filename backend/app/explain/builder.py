"""Explanation trace construction.

What "explainable" means here
-----------------------------
The trace is assembled from *observable system artefacts*: the script statistics
that drove language identification, the actual subword tokens the transformer
produced, the concrete similarity scores that grounded each mention, the queries
issued against the knowledge index, and which ruleset item fired. Every number in
an explanation step is a value that was computed and stored.

It is explicitly **not** model chain-of-thought, and it is not a narrative
generated after the fact by another model. Nothing here is invented: if a stage
produced nothing, the step says so.

Each step carries a ``stage`` key so the UI can render an ordered pipeline view,
and an ``evidence`` payload with the structured detail behind the sentence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.decision.engine import DecisionOutcome
from app.knowledge.retriever import RetrievalOutcome
from app.nlp.extraction import ExtractionResult
from app.nlp.normalizer import LanguageIdentification, NormalizedText


@dataclass(slots=True)
class ExplanationStep:
    """One ordered step of the reasoning trace."""

    stage: str
    title: str
    detail: str
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "title": self.title,
            "detail": self.detail,
            "evidence": self.evidence,
        }


def _describe_entities(extraction: ExtractionResult) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entity in extraction.entities:
        grouped.setdefault(entity.entity_type, []).append(
            {
                "mention": entity.mention_text,
                "concept_key": entity.concept_key,
                "label_en": entity.concept_label_en,
                "confidence": round(entity.confidence, 4),
                "is_negated": entity.is_negated,
                "char_start": entity.char_start,
                "char_end": entity.char_end,
            }
        )
    return grouped


def _language_display(language: LanguageIdentification) -> str:
    """Human-readable language description for the explanation timeline.

    Renders code-mixed input as its components ("Hindi + English") rather than the
    internal ``mixed`` status, which would tell a reader nothing.
    """
    if not language.components:
        return language.language.value.replace("_", " ").title()
    seen: list[str] = []
    for component in language.components:
        name = component.language.value.replace("_", " ").title()
        if name not in seen:
            seen.append(name)
    return " + ".join(seen)


def build_explanation(
    *,
    normalized: NormalizedText,
    language: LanguageIdentification,
    extraction: ExtractionResult,
    retrieval: RetrievalOutcome,
    decision: DecisionOutcome,
) -> list[ExplanationStep]:
    """Assemble the full ordered trace for one assessment."""
    steps: list[ExplanationStep] = []

    # -- 1. language identification ---------------------------------------
    profile = language.script_profile
    steps.append(
        ExplanationStep(
            stage="language_identification",
            # Show the composition, not the internal value: "mixed" is a status
            # rather than a language and would be meaningless to a reader.
            title=f"Input classified as {_language_display(language)}",
            detail=language.reason,
            evidence={
                "language": language.language.value,
                "primary_language": language.primary_language.value,
                "display_name": _language_display(language),
                "confidence": language.confidence,
                "is_uncertain": language.is_uncertain,
                "is_mixed": language.is_mixed,
                "components": [component.to_dict() for component in language.components],
                "script_profile": profile.to_dict(),
                # Marker counts are the evidence for the romanised-Hindi branch
                # specifically, and are 0 for every other language.
                "hinglish_marker_count": language.hinglish_marker_count,
                "hinglish_marker_ratio": language.hinglish_marker_ratio,
                "method": "script-ratio and function-word lexicon classifier",
            },
        )
    )

    # -- 2. normalisation --------------------------------------------------
    changed = normalized.text != normalized.original
    steps.append(
        ExplanationStep(
            stage="normalization",
            title="Text normalised for processing",
            detail=(
                "Unicode form, invisible characters, script-specific digits and "
                "repeated characters were normalised. Character offsets were tracked "
                "so the highlighted mentions below point at your original text."
                if changed
                else "The text required no normalisation changes."
            ),
            evidence={
                "original_length": len(normalized.original),
                "normalized_length": len(normalized.text),
                "characters_changed": changed,
                "normalized_text": normalized.text,
            },
        )
    )

    # -- 3. tokenisation ---------------------------------------------------
    steps.append(
        ExplanationStep(
            stage="tokenization",
            title=f"Transformer tokenised the input into {len(extraction.subword_preview)} subword tokens",
            detail=(
                "These are the actual subword units the transformer read. Words are "
                "split by the multilingual model's own tokenizer - the same one for "
                "every supported script - not by any keyword list."
            ),
            evidence={
                "word_tokens": extraction.token_count,
                "subword_tokens": extraction.subword_preview,
                "tokenizer_model": extraction.model_name,
            },
        )
    )

    # -- 4. transformer inference ------------------------------------------
    steps.append(
        ExplanationStep(
            stage="inference",
            title=f"{extraction.embedded_count} candidate phrases embedded by the transformer",
            detail=(
                f"Every candidate phrase from your text was encoded by "
                f"{extraction.model_name} and compared against the clinical terminology "
                f"in embedding space. Inference took "
                f"{extraction.inference_latency_ms:.0f} ms."
            ),
            evidence={
                "model": extraction.model_name,
                "model_revision": extraction.model_revision,
                "backend": extraction.backend,
                "candidate_spans": extraction.candidate_count,
                "unique_spans_embedded": extraction.embedded_count,
                "inference_latency_ms": round(extraction.inference_latency_ms, 2),
                "notes": extraction.backend_notes,
            },
        )
    )

    # -- 5. extraction / grounding -----------------------------------------
    grouped = _describe_entities(extraction)
    negated = [
        entity.mention_text for entity in extraction.entities if entity.is_negated
    ]
    if grouped:
        summary_parts = [
            f"{len(items)} {entity_type.replace('_', ' ').lower()}"
            for entity_type, items in sorted(grouped.items())
        ]
        detail = "Grounded mentions: " + ", ".join(summary_parts) + "."
        if negated:
            detail += (
                f" {len(negated)} mention(s) were detected as negated and are excluded "
                "from scoring: " + ", ".join(f"'{item}'" for item in negated) + "."
            )
    else:
        detail = (
            "No mention in the text reached the configured grounding threshold, so no "
            "clinical concept was recorded."
        )
    steps.append(
        ExplanationStep(
            stage="extraction",
            title=f"{len(extraction.entities)} clinical mention(s) extracted",
            detail=detail,
            evidence={
                "entities_by_type": grouped,
                "negated_mentions": negated,
                "grounding_trace": extraction.grounding_trace[:20],
            },
        )
    )

    # -- 6. retrieval ------------------------------------------------------
    if retrieval.evidence:
        sources = sorted({item.chunk.source_organization for item in retrieval.evidence})
        detail = (
            f"{len(retrieval.queries)} queries were issued against "
            f"{retrieval.index_size} indexed knowledge passages. The top "
            f"{len(retrieval.evidence)} passages came from: {', '.join(sources)}."
        )
    else:
        detail = (
            f"{len(retrieval.queries)} queries were issued against "
            f"{retrieval.index_size} indexed passages, but none reached the minimum "
            "relevance score, so no supporting evidence is shown."
        )
    steps.append(
        ExplanationStep(
            stage="retrieval",
            title=f"{len(retrieval.evidence)} knowledge passage(s) retrieved",
            detail=detail,
            evidence={
                "queries": retrieval.queries,
                "index_size": retrieval.index_size,
                "backend": retrieval.backend,
                "latency_ms": round(retrieval.latency_ms, 2),
                "results": [
                    {
                        "doc_key": item.chunk.doc_key,
                        "title": item.chunk.title,
                        "category": item.chunk.category,
                        "similarity": round(item.score, 4),
                        "fused_score": round(item.fused_score, 6),
                        "source_organization": item.chunk.source_organization,
                        "source_url": item.chunk.source_url,
                    }
                    for item in retrieval.evidence
                ],
            },
        )
    )

    # -- 7. decision -------------------------------------------------------
    fired = decision.fired_indicators
    if fired:
        item_list = ", ".join(
            f"{indicator.label_en} (item {indicator.instrument_item}, "
            f"+{indicator.awarded_points:g})"
            for indicator in fired
        )
        detail = (
            f"Indicator score {decision.indicator_score:g} of "
            f"{decision.max_assessable_score:g} from: {item_list}. "
            f"{decision.unassessed_item_count} scored item(s) were not addressed by the "
            "text and are not counted as negative answers."
        )
    else:
        detail = (
            "No scored indicator was supported by the text. "
            f"{decision.unassessed_item_count} scored item(s) were not addressed. "
            "This is not evidence that neuropathy is absent."
        )
    steps.append(
        ExplanationStep(
            stage="decision",
            title=(
                f"Ruleset {decision.ruleset_key} v{decision.ruleset_version} "
                f"produced: {decision.evidence_strength_label}"
            ),
            detail=detail,
            evidence={
                "ruleset_key": decision.ruleset_key,
                "ruleset_version": decision.ruleset_version,
                "indicator_score": decision.indicator_score,
                "max_assessable_score": decision.max_assessable_score,
                "assessed_item_count": decision.assessed_item_count,
                "unassessed_item_count": decision.unassessed_item_count,
                "evidence_strength": decision.evidence_strength,
                "fired_indicators": [indicator.to_dict() for indicator in fired],
                "modifiers": [modifier.to_dict() for modifier in decision.modifiers],
                "red_flags": [flag.to_dict() for flag in decision.red_flags],
            },
        )
    )

    # -- 8. recommendation -------------------------------------------------
    steps.append(
        ExplanationStep(
            stage="recommendation",
            title=decision.recommendation_label or "Recommended next step",
            detail=decision.recommendation_text,
            evidence={
                "recommendation_key": decision.recommendation_key,
                "selected_by": (
                    "red-flag override"
                    if decision.red_flags
                    else "indicator score and modifier predicates"
                ),
                "context_notes": decision.context_notes,
                "limitations": decision.limitations,
            },
        )
    )

    return steps


__all__ = ["ExplanationStep", "build_explanation"]
