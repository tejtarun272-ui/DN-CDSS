"""Deterministic decision-support engine.

Contract
--------
``evaluate(entities, ruleset) -> DecisionOutcome`` is a **pure function**: same
entities plus same ruleset always give the same result. No randomness, no model
call, no clock, no database read. That is what makes the clinical conclusion
unit-testable and what stops a language model from inventing a risk level.

Every clinical fact the engine uses comes from the ruleset ``definition`` dict
(ingested from ``knowledge/rules/decision_rules.yaml``). This module knows how to:

* test whether an indicator's concepts are present, un-negated and above the
  confidence floor;
* require a qualifying body location where the indicator says so;
* sum points and count assessed / unassessed items;
* pick an evidence band and category by score;
* evaluate modifier conditions;
* pick the first matching recommendation by descending priority.

It does not know what "burning" is, which items are reverse scored, or where the
thresholds are. Those live in data.

Predicate vocabulary
--------------------
Recommendation rules may use::

    red_flags_present : bool     any red flag fired
    min_indicator_score : number score >= value
    max_indicator_score : number score <= value
    min_assessed_items : int     assessed item count >= value
    escalated : bool             a modifier with escalates_recommendation fired
    always : bool                unconditional fallback

Modifier conditions may use::

    concept_present : concept_key
    min_duration_days : number
    min_concepts_from : {count: int, concepts: [concept_key, ...]}

An unknown predicate raises, rather than silently evaluating false - a typo in the
ruleset must not quietly change clinical behaviour.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core.errors import ConfigurationError
from app.core.logging import get_logger
from app.nlp.extraction import DURATION_ENTITY_TYPE, ExtractedEntity

logger = get_logger(__name__)

SYMPTOM_ENTITY_TYPES = frozenset({"SYMPTOM", "RED_FLAG"})


@dataclass(slots=True)
class ConceptEvidence:
    """Aggregated evidence for one concept within a single assessment."""

    concept_key: str
    entity_type: str
    label_en: str
    label_hi: str | None
    semantic_group: str | None
    confidence: float
    mentions: list[str] = field(default_factory=list)
    is_negated: bool = False
    is_uncertain: bool = False
    negation_cue: str | None = None

    @property
    def mention_count(self) -> int:
        return len(self.mentions)


@dataclass(slots=True)
class ClinicalPicture:
    """Normalised view of the extraction output that the engine consumes."""

    present: dict[str, ConceptEvidence] = field(default_factory=dict)
    negated: dict[str, ConceptEvidence] = field(default_factory=dict)
    below_threshold: dict[str, ConceptEvidence] = field(default_factory=dict)
    max_duration_days: float | None = None
    durations: list[dict[str, Any]] = field(default_factory=list)
    onsets: list[dict[str, Any]] = field(default_factory=list)

    def has_symptom(self) -> bool:
        return any(
            evidence.entity_type in SYMPTOM_ENTITY_TYPES for evidence in self.present.values()
        )


@dataclass(slots=True)
class IndicatorResult:
    """Outcome for one screening indicator."""

    key: str
    instrument_item: int | None
    label_en: str
    label_hi: str | None
    points: float
    awarded_points: float
    polarity: str
    fired: bool
    status: str  # supported | explicitly_denied | not_addressed | blocked
    matched_concepts: list[dict[str, Any]] = field(default_factory=list)
    blocked_reason: str | None = None
    rationale: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "instrument_item": self.instrument_item,
            "label_en": self.label_en,
            "label_hi": self.label_hi,
            "points": self.points,
            "awarded_points": self.awarded_points,
            "polarity": self.polarity,
            "fired": self.fired,
            "status": self.status,
            "matched_concepts": self.matched_concepts,
            "blocked_reason": self.blocked_reason,
            "rationale": self.rationale,
        }


@dataclass(slots=True)
class ModifierResult:
    key: str
    label_en: str
    label_hi: str | None
    note_en: str
    escalates: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label_en": self.label_en,
            "label_hi": self.label_hi,
            "note_en": self.note_en,
            "escalates_recommendation": self.escalates,
        }


@dataclass(slots=True)
class RedFlagResult:
    key: str
    label_en: str
    label_hi: str | None
    detail_en: str
    source_url: str | None
    matched_concepts: list[str] = field(default_factory=list)
    matched_mentions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label_en": self.label_en,
            "label_hi": self.label_hi,
            "detail_en": self.detail_en,
            "source_url": self.source_url,
            "matched_concepts": self.matched_concepts,
            "matched_mentions": self.matched_mentions,
        }


@dataclass(slots=True)
class DecisionOutcome:
    """Complete, persistable decision-support result."""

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
    category_label_hi: str | None
    recommendation_key: str
    recommendation_label: str
    recommendation_text: str
    recommendation_text_hi: str | None
    indicators: list[IndicatorResult] = field(default_factory=list)
    modifiers: list[ModifierResult] = field(default_factory=list)
    red_flags: list[RedFlagResult] = field(default_factory=list)
    context_notes: list[dict[str, Any]] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    disclaimer_en: str = ""
    disclaimer_hi: str = ""

    @property
    def fired_indicators(self) -> list[IndicatorResult]:
        return [indicator for indicator in self.indicators if indicator.fired]

    def components_payload(self) -> list[dict[str, Any]]:
        """Only the indicators with something to say, for persistence."""
        return [
            indicator.to_dict()
            for indicator in self.indicators
            if indicator.status != "not_addressed"
        ]


# ---------------------------------------------------------------------------
# Building the clinical picture
# ---------------------------------------------------------------------------
def build_clinical_picture(
    entities: list[ExtractedEntity], min_confidence: float
) -> ClinicalPicture:
    """Fold the entity list into concept-level evidence.

    Three buckets are kept deliberately:

    ``present``          usable positive evidence
    ``negated``          the user explicitly denied it (counts as *assessed*)
    ``below_threshold``  detected but too weak to score; retained so the UI can
                         explain why a visible mention did not affect the result
    """
    picture = ClinicalPicture()

    for entity in entities:
        if entity.entity_type == DURATION_ENTITY_TYPE and entity.normalized_value:
            days = entity.normalized_value.get("duration_days")
            if isinstance(days, (int, float)):
                picture.durations.append(
                    {
                        "mention": entity.mention_text,
                        "days": float(days),
                        "unit": entity.normalized_value.get("unit"),
                        "approximate": entity.normalized_value.get("approximate", False),
                    }
                )
                if picture.max_duration_days is None or days > picture.max_duration_days:
                    picture.max_duration_days = float(days)
            continue

        if entity.entity_type == "ONSET" and entity.normalized_value:
            picture.onsets.append(
                {"mention": entity.mention_text, **entity.normalized_value}
            )
            continue

        if not entity.concept_key:
            continue

        bucket = (
            picture.negated
            if entity.is_negated
            else (picture.present if entity.confidence >= min_confidence else picture.below_threshold)
        )
        existing = bucket.get(entity.concept_key)
        if existing is None:
            bucket[entity.concept_key] = ConceptEvidence(
                concept_key=entity.concept_key,
                entity_type=entity.entity_type,
                label_en=entity.concept_label_en or entity.concept_key,
                label_hi=entity.concept_label_hi,
                semantic_group=entity.semantic_group,
                confidence=entity.confidence,
                mentions=[entity.mention_text],
                is_negated=entity.is_negated,
                is_uncertain=entity.is_uncertain,
                negation_cue=entity.negation_cue,
            )
        else:
            existing.mentions.append(entity.mention_text)
            existing.confidence = max(existing.confidence, entity.confidence)
            existing.is_uncertain = existing.is_uncertain and entity.is_uncertain

    return picture


# ---------------------------------------------------------------------------
# Predicate evaluation
# ---------------------------------------------------------------------------
def _evaluate_recommendation_predicates(
    condition: dict[str, Any],
    *,
    score: float,
    assessed_items: int,
    red_flags_present: bool,
    escalated: bool,
    satisfied_contexts: set[str],
    rule_key: str,
) -> bool:
    """All predicates in ``condition`` must hold (logical AND)."""
    for predicate, value in condition.items():
        if predicate == "requires_context":
            # Generic over any key in `context_requirements`. The engine has no
            # notion of what "diabetes_context" means; the ruleset does. That is
            # what keeps the clinical judgement in data rather than in code.
            if str(value) not in satisfied_contexts:
                return False
        elif predicate == "excludes_context":
            if str(value) in satisfied_contexts:
                return False
        elif predicate == "always":
            if not bool(value):
                return False
        elif predicate == "red_flags_present":
            if red_flags_present is not bool(value):
                return False
        elif predicate == "min_indicator_score":
            if score < float(value):
                return False
        elif predicate == "max_indicator_score":
            if score > float(value):
                return False
        elif predicate == "min_assessed_items":
            if assessed_items < int(value):
                return False
        elif predicate == "escalated":
            if escalated is not bool(value):
                return False
        else:
            raise ConfigurationError(
                f"Unknown predicate {predicate!r} in recommendation rule {rule_key!r}",
                detail={
                    "rule": rule_key,
                    "predicate": predicate,
                    "allowed": [
                        "always",
                        "red_flags_present",
                        "min_indicator_score",
                        "max_indicator_score",
                        "min_assessed_items",
                        "escalated",
                        "requires_context",
                        "excludes_context",
                    ],
                },
            )
    return True


def _evaluate_modifier_condition(
    condition: dict[str, Any], picture: ClinicalPicture, modifier_key: str
) -> bool:
    for predicate, value in condition.items():
        if predicate == "concept_present":
            if str(value) not in picture.present:
                return False
        elif predicate == "min_duration_days":
            if picture.max_duration_days is None or picture.max_duration_days < float(value):
                return False
        elif predicate == "min_concepts_from":
            required = int(value.get("count", 1))
            candidates = [str(item) for item in value.get("concepts", [])]
            found = sum(1 for concept_key in candidates if concept_key in picture.present)
            if found < required:
                return False
        else:
            raise ConfigurationError(
                f"Unknown predicate {predicate!r} in modifier {modifier_key!r}",
                detail={
                    "modifier": modifier_key,
                    "predicate": predicate,
                    "allowed": ["concept_present", "min_duration_days", "min_concepts_from"],
                },
            )
    return True


def _select_band(bands: list[dict[str, Any]], score: float) -> dict[str, Any]:
    """First band whose ``[min_score, max_score]`` window contains ``score``."""
    for band in bands:
        minimum = band.get("min_score")
        maximum = band.get("max_score")
        if minimum is not None and score < float(minimum):
            continue
        if maximum is not None and score > float(maximum):
            continue
        return band
    return bands[-1] if bands else {}


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------
def evaluate(
    entities: list[ExtractedEntity],
    definition: dict[str, Any],
    *,
    ruleset_key: str | None = None,
    ruleset_version: str | None = None,
) -> DecisionOutcome:
    """Apply a declarative ruleset to extracted entities."""
    scoring = definition.get("scoring") or {}
    min_confidence = float(scoring.get("min_entity_confidence", 0.6))
    qualifying_locations = set(scoring.get("qualifying_locations") or [])

    picture = build_clinical_picture(entities, min_confidence)
    has_location = bool(qualifying_locations & set(picture.present))
    has_symptom = picture.has_symptom()

    indicators_definition = definition.get("indicators") or []
    if not indicators_definition:
        raise ConfigurationError("Ruleset contains no indicators", detail={"ruleset": ruleset_key})

    indicators: list[IndicatorResult] = []
    score = 0.0
    max_assessable = 0.0
    assessed_items = 0

    for spec in indicators_definition:
        key = str(spec.get("key", ""))
        points = float(spec.get("points", 0))
        polarity = str(spec.get("polarity", "positive"))
        concept_keys = [str(item) for item in (spec.get("concepts") or [])]
        location_required = bool(spec.get("location_required", False))
        requires_symptom = bool(spec.get("requires_any_symptom", False))

        # The instrument maximum counts every scored item, whether or not the
        # text addressed it. That is the honest denominator.
        max_assessable += points

        matched = [
            {
                "concept_key": evidence.concept_key,
                "label_en": evidence.label_en,
                "label_hi": evidence.label_hi,
                "confidence": round(evidence.confidence, 4),
                "mentions": evidence.mentions,
                "is_uncertain": evidence.is_uncertain,
            }
            for concept_key in concept_keys
            if (evidence := picture.present.get(concept_key)) is not None
        ]
        denied = [
            {
                "concept_key": evidence.concept_key,
                "label_en": evidence.label_en,
                "negation_cue": evidence.negation_cue,
                "mentions": evidence.mentions,
            }
            for concept_key in concept_keys
            if (evidence := picture.negated.get(concept_key)) is not None
        ]

        fired = bool(matched)
        status = "not_addressed"
        blocked_reason: str | None = None

        if fired and location_required and not has_location:
            fired = False
            status = "blocked"
            blocked_reason = (
                "This item requires a limb location (feet, legs or toes) and none was "
                "identified in the description."
            )
        elif fired and requires_symptom and not has_symptom:
            fired = False
            status = "blocked"
            blocked_reason = (
                "This item is a qualifier and only counts when a symptom was also "
                "reported; no symptom was identified."
            )
        elif fired:
            status = "supported"
        elif denied:
            status = "explicitly_denied"

        if status in {"supported", "explicitly_denied"}:
            assessed_items += 1

        awarded = points if fired else 0.0
        score += awarded

        indicators.append(
            IndicatorResult(
                key=key,
                instrument_item=spec.get("instrument_item"),
                label_en=str(spec.get("label_en", key)),
                label_hi=spec.get("label_hi"),
                points=points,
                awarded_points=awarded,
                polarity=polarity,
                fired=fired,
                status=status,
                matched_concepts=matched or denied,
                blocked_reason=blocked_reason,
                rationale=spec.get("rationale"),
            )
        )

    scored_item_count = sum(1 for spec in indicators_definition if float(spec.get("points", 0)) > 0)
    unassessed = max(0, scored_item_count - assessed_items)

    # -- red flags ---------------------------------------------------------
    red_flags: list[RedFlagResult] = []
    for spec in definition.get("red_flags") or []:
        concept_keys = [str(item) for item in (spec.get("concepts") or [])]
        hits = [
            evidence
            for concept_key in concept_keys
            if (evidence := picture.present.get(concept_key)) is not None
        ]
        if not hits:
            continue
        red_flags.append(
            RedFlagResult(
                key=str(spec.get("key", "")),
                label_en=str(spec.get("label_en", "")),
                label_hi=spec.get("label_hi"),
                detail_en=str(spec.get("detail_en", "")),
                source_url=spec.get("source_url"),
                matched_concepts=[evidence.concept_key for evidence in hits],
                matched_mentions=[
                    mention for evidence in hits for mention in evidence.mentions
                ],
            )
        )

    # -- modifiers ---------------------------------------------------------
    modifiers: list[ModifierResult] = []
    for spec in definition.get("modifiers") or []:
        key = str(spec.get("key", ""))
        if not _evaluate_modifier_condition(spec.get("when") or {}, picture, key):
            continue
        modifiers.append(
            ModifierResult(
                key=key,
                label_en=str(spec.get("label_en", key)),
                label_hi=spec.get("label_hi"),
                note_en=str(spec.get("note_en", "")).strip(),
                escalates=bool(spec.get("escalates_recommendation", False)),
            )
        )
    escalated = any(modifier.escalates for modifier in modifiers)

    # -- context notes and limitations -------------------------------------
    limitations = [str(item).strip() for item in (definition.get("standing_limitations") or [])]
    context_notes: list[dict[str, Any]] = []
    # Which contexts the text actually established. Tracked separately from the
    # notes because a recommendation rule may depend on a context that carries no
    # note, and because satisfaction is a fact about the text while a note is
    # presentation.
    satisfied_contexts: set[str] = set()
    for spec in definition.get("context_requirements") or []:
        concept_keys = [str(item) for item in (spec.get("concepts") or [])]
        present = [key for key in concept_keys if key in picture.present]
        if present:
            satisfied_contexts.add(str(spec.get("key", "")))
        if present:
            note = spec.get("when_present_note_en")
            if note:
                context_notes.append(
                    {
                        "key": str(spec.get("key", "")),
                        "label_en": spec.get("label_en"),
                        "satisfied": True,
                        "note_en": str(note).strip(),
                        "matched_concepts": present,
                    }
                )
        else:
            note = spec.get("when_absent_note_en")
            if note:
                context_notes.append(
                    {
                        "key": str(spec.get("key", "")),
                        "label_en": spec.get("label_en"),
                        "satisfied": False,
                        "note_en": str(note).strip(),
                        "matched_concepts": [],
                    }
                )
            limitation = spec.get("when_absent_limitation")
            if limitation:
                limitations.append(str(limitation).strip())

    # -- band, category, recommendation ------------------------------------
    band = _select_band(definition.get("evidence_strength_bands") or [], score)
    band_key = str(band.get("key", "insufficient_information"))

    category = next(
        (
            item
            for item in (definition.get("categories") or [])
            if str(item.get("band")) == band_key
        ),
        {},
    )

    rules = sorted(
        definition.get("recommendation_rules") or [],
        key=lambda rule: float(rule.get("priority", 0)),
        reverse=True,
    )
    selected: dict[str, Any] = {}
    for rule in rules:
        if _evaluate_recommendation_predicates(
            rule.get("when") or {},
            score=score,
            assessed_items=assessed_items,
            red_flags_present=bool(red_flags),
            escalated=escalated,
            satisfied_contexts=satisfied_contexts,
            rule_key=str(rule.get("key", "")),
        ):
            selected = rule
            break
    if not selected:
        raise ConfigurationError(
            "No recommendation rule matched and no unconditional fallback exists. "
            "Add a rule with `when: {always: true}`.",
            detail={"ruleset": ruleset_key, "score": score},
        )

    safety = definition.get("safety") or {}
    outcome = DecisionOutcome(
        ruleset_key=ruleset_key or str(definition.get("ruleset_key", "")),
        ruleset_version=ruleset_version or str(definition.get("version", "")),
        indicator_score=score,
        max_assessable_score=max_assessable,
        assessed_item_count=assessed_items,
        unassessed_item_count=unassessed,
        evidence_strength=band_key,
        evidence_strength_label=str(band.get("label_en", band_key)),
        evidence_strength_detail=str(band.get("detail_en", "")).strip(),
        category_key=str(category.get("key", band_key)),
        category_label=str(category.get("label_en", band.get("label_en", band_key))),
        category_label_hi=category.get("label_hi"),
        recommendation_key=str(selected.get("key", "")),
        recommendation_label=str(selected.get("label_en", "")),
        recommendation_text=str(selected.get("text_en", "")).strip(),
        recommendation_text_hi=(
            str(selected["text_hi"]).strip() if selected.get("text_hi") else None
        ),
        indicators=indicators,
        modifiers=modifiers,
        red_flags=red_flags,
        context_notes=context_notes,
        limitations=limitations,
        disclaimer_en=str(safety.get("disclaimer_en", "")).strip(),
        disclaimer_hi=str(safety.get("disclaimer_hi", "")).strip(),
    )

    logger.info(
        "decision evaluated",
        extra={
            "ruleset": outcome.ruleset_key,
            "version": outcome.ruleset_version,
            "score": score,
            "max": max_assessable,
            "assessed": assessed_items,
            "band": band_key,
            "recommendation": outcome.recommendation_key,
            "red_flags": len(red_flags),
        },
    )
    return outcome


__all__ = [
    "ClinicalPicture",
    "ConceptEvidence",
    "DecisionOutcome",
    "IndicatorResult",
    "ModifierResult",
    "RedFlagResult",
    "SYMPTOM_ENTITY_TYPES",
    "build_clinical_picture",
    "evaluate",
]
