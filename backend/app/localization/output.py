"""Build the localised view of a language-independent assessment.

Direction of travel
-------------------
This module only ever reads **structured** pipeline output - canonical concept
keys, numeric durations, the decision tier - and renders it into the target
language using the localisation bundles. It never translates rendered text from
one language into another, which is the failure mode the project explicitly
avoids: machine-translating an English clinical sentence into Tamil would put
unreviewed clinical claims in front of a user.

    canonical concepts + numbers  ->  localised presentation
    (never: localised text -> localised text)

Where clinical labels come from
-------------------------------
Symptom and body-part names are not stored in the localisation bundles. They are
derived from the **canonical terminology variant** for the target language, which
already exists in ``knowledge/terminology`` with a provenance record attached.

That has a consequence the UI must be honest about: for a concept with no
validated variant in the target language, there is no native label to show. The
builder falls back to the English label and marks the field
``label_language: "en"`` so the interface can say so, rather than silently
implying a translation exists. Inventing one would be exactly the fabrication the
project forbids.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.localization.resources import LocaleBundle, get_locale_bundle
from app.nlp.languages import Language
from app.nlp.normalizer import LanguageIdentification
from app.nlp.terminology import TerminologyIndex

#: Entity types grouped into the sections the result page shows. Driven by a table
#: rather than by branches so a new entity type appears in the right place by
#: adding one line.
SECTION_FOR_ENTITY_TYPE: dict[str, str] = {
    "SYMPTOM": "symptoms",
    "RED_FLAG": "red_flags",
    "BODY_LOCATION": "body_locations",
    "SEVERITY": "severity",
    "FREQUENCY": "frequency",
    "TEMPORAL_PATTERN": "temporal_pattern",
    "DURATION": "duration",
    "ONSET": "duration",
    "RISK_FACTOR": "risk_factors",
    "MEDICAL_HISTORY": "medical_history",
    "AGGRAVATING_FACTOR": "aggravating_factors",
    "RELIEVING_FACTOR": "relieving_factors",
    "DIABETES_HISTORY": "medical_history",
}


@dataclass(frozen=True, slots=True)
class LocalizedLabel:
    """A display name plus the language it is actually written in."""

    text: str
    label_language: str
    #: True when no validated label exists in the requested language, so the
    #: English form is being shown. The UI surfaces this rather than hiding it.
    is_fallback: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "label_language": self.label_language,
            "is_fallback": self.is_fallback,
        }


@dataclass(slots=True)
class LocalizedOutput:
    """The complete localised presentation of one assessment."""

    language: str
    locale: str
    language_display: str
    translation_status: str
    is_reviewed_translation: bool
    text_direction: str
    headings: dict[str, str] = field(default_factory=dict)
    sections: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    summary: dict[str, Any] = field(default_factory=dict)
    disclaimer: str = ""
    disclaimer_en: str | None = None
    notes: list[str] = field(default_factory=list)
    #: A question to put back to the patient when their input was too vague to
    #: resolve a symptom. ``None`` whenever the input was clear enough, so the UI
    #: never asks an unnecessary question.
    clarification: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "language": self.language,
            "locale": self.locale,
            "language_display": self.language_display,
            "translation_status": self.translation_status,
            "is_reviewed_translation": self.is_reviewed_translation,
            "text_direction": self.text_direction,
            "headings": self.headings,
            "sections": self.sections,
            "summary": self.summary,
            "disclaimer": self.disclaimer,
            "disclaimer_en": self.disclaimer_en,
            "notes": self.notes,
            "clarification": self.clarification,
        }


def describe_language(
    identification: LanguageIdentification, bundle: LocaleBundle
) -> str:
    """A human-readable language description, never a bare code.

    Renders code-mixed input as its components - "Hindi + English" rather than
    the unhelpful "mixed" - because that is what the user actually typed and what
    the requirement asks for. Names come from each component's own bundle, so a
    Tamil speaker sees Tamil endonyms.
    """
    if not identification.components:
        return bundle.language_name
    names: list[str] = []
    for component in identification.components:
        component_bundle = get_locale_bundle(component.language)
        # Show the endonym in the reader's own script when we are rendering in
        # that language, and the English name otherwise, so the string stays
        # readable either way.
        if bundle.locale == component_bundle.locale:
            names.append(component_bundle.language_endonym)
        else:
            names.append(component_bundle.language_name)
    # De-duplicate while preserving order.
    seen: set[str] = set()
    unique = [name for name in names if not (name in seen or seen.add(name))]
    return " + ".join(unique)


def resolve_target_language(
    identification: LanguageIdentification,
    requested: Language | str | None = None,
) -> Language:
    """Which language the result should be presented in.

    Precedence:

    1. An explicit user request always wins. If someone selects Tamil, they get
       Tamil regardless of what the detector thought.
    2. Otherwise the detector's ``primary_language``, which for code-mixed input
       is the dominant non-English language - a Hindi+English speaker is better
       served by Hindi than by English.
    3. English when nothing else applies.

    Note that this decides *presentation only*. The clinical result is already
    fixed by this point and does not depend on it, which is the separation the
    architecture requires: a wrong language guess changes the wording, never the
    findings.
    """
    if requested:
        try:
            return Language(str(requested))
        except ValueError:
            pass
    primary = identification.primary_language
    if primary and primary not in {Language.MIXED, Language.UNKNOWN}:
        return primary
    return Language.ENGLISH


def concept_label(
    concept_key: str,
    language: Language,
    terminology: TerminologyIndex,
    fallback_en: str | None = None,
) -> LocalizedLabel:
    """The display name for a canonical concept in the target language.

    Prefers the ``canonical`` terminology variant for that language, then any
    variant for it, then the English label. The returned label records which
    language it is actually in, so the caller never has to guess.
    """
    language_key = str(language)
    concept = terminology.concepts.get(concept_key)

    variants = [
        variant
        for variant in getattr(terminology, "variants", [])
        if variant.concept_key == concept_key
    ]
    same_language = [
        variant
        for variant in variants
        if _variant_language_matches(variant.language, language_key)
    ]
    if same_language:
        canonical = next(
            (v for v in same_language if v.variant_type == "canonical"), None
        )
        chosen = canonical or max(same_language, key=lambda v: v.weight)
        return LocalizedLabel(
            text=chosen.surface_form, label_language=language_key, is_fallback=False
        )

    # Hindi has a dedicated label column from the pre-multilingual schema; use it
    # before falling back to English.
    if language is Language.HINDI and concept is not None and concept.label_hi:
        return LocalizedLabel(
            text=concept.label_hi, label_language=str(Language.HINDI), is_fallback=False
        )

    english = (concept.label_en if concept else None) or fallback_en or concept_key
    return LocalizedLabel(
        text=english, label_language=str(Language.ENGLISH), is_fallback=True
    )


def _variant_language_matches(variant_language: str, target: str) -> bool:
    """Compare a variant's language tag against a target language name.

    Terminology files tag variants with ISO codes (``te``) while the internal
    language values are names (``telugu``), so both forms are accepted.
    """
    from app.nlp.resources import get_linguistic_resources

    codes = get_linguistic_resources().normalization.language_codes
    resolved = codes.get(variant_language, variant_language)
    return resolved == target


__all__ = [
    "SECTION_FOR_ENTITY_TYPE",
    "LocalizedLabel",
    "LocalizedOutput",
    "concept_label",
    "describe_language",
    "resolve_target_language",
]


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------
#: Duration buckets, largest first. Chosen so "91 days" renders as "3 months"
#: rather than "91 days", which is what the user actually said.
_DURATION_UNITS: tuple[tuple[str, float], ...] = (
    ("duration_years", 365.25),
    ("duration_months", 30.4375),
    ("duration_weeks", 7.0),
    ("duration_days", 1.0),
)


#: Unit name from the temporal parser -> localisation key.
_UNIT_KEYS: dict[str, str] = {
    "day": "duration_days",
    "week": "duration_weeks",
    "month": "duration_months",
    "year": "duration_years",
}


def format_duration(
    bundle: LocaleBundle,
    *,
    value: float | None = None,
    unit: str | None = None,
    days: float | None = None,
) -> str | None:
    """Render a duration in the target language.

    Prefers the parser's own ``value`` and ``unit`` over re-deriving them from
    days. The user said "three months", so the result should read "3 months" and
    not a value recomputed from 91.31 days, which would drift.

    Returns ``None`` when no duration was found, rather than inventing one: the
    requirement is explicit that duration must not be fabricated when the user
    did not state it.
    """
    if value is not None and unit in _UNIT_KEYS:
        rounded = round(value)
        count = str(rounded) if abs(value - rounded) < 0.05 else f"{value:g}"
        return bundle.get(_UNIT_KEYS[unit], count=count)
    if days is None or days <= 0:
        return None
    for key, size in _DURATION_UNITS:
        if days >= size:
            quantity = days / size
            rounded = round(quantity)
            text = str(rounded) if abs(quantity - rounded) < 0.12 else f"{quantity:.1f}"
            return bundle.get(key, count=text)
    return bundle.get("duration_days", count=str(int(round(days))))


#: Sections whose presence means the patient did describe something clinical,
#: even though no symptom was resolved from it. Used to tell "pair mein problem
#: hai" (a real complaint, too vague to interpret) apart from an empty or
#: off-topic submission, which needs no question asked of it.
_COMPLAINT_SECTIONS: tuple[str, ...] = (
    "body_locations",
    "severity",
    "frequency",
    "temporal_pattern",
    "duration",
    "aggravating_factors",
    "relieving_factors",
)


def build_clarification(
    *,
    sections: dict[str, list[dict[str, Any]]],
    bundle: LocaleBundle,
    target: Language,
    terminology: TerminologyIndex,
) -> dict[str, Any] | None:
    """A short question to ask when the input is a complaint but not a symptom.

    Requirement: "pair mein problem hai" must not be read as burning, numbness or
    pain. The safe response is to ask which of them it is, so this returns a
    question rather than letting the pipeline guess - and returns ``None`` the
    moment the input was clear enough, so a patient who already said "jalan" is
    never interrogated.

    Asked only when all three hold:

    1. No symptom was resolved. Nothing to clarify otherwise.
    2. No symptom was *denied* either. "mujhe sunnpan nahi hai" is clear
       information, not vagueness, and asking there would look like the denial was
       not understood.
    3. The patient did mention something clinical - a body part, a severity, a
       duration. Without this, empty or off-topic text would trigger a question
       about symptoms the person never raised.

    The candidate symptoms come from concepts marked ``clarification_option`` in
    the terminology and are rendered with :func:`concept_label`, so no symptom
    name is written in Python and the option list stays reviewable clinical data.
    """
    if sections.get("symptoms") or sections.get("symptoms_denied"):
        return None
    if not any(sections.get(name) for name in _COMPLAINT_SECTIONS):
        return None

    ranked = sorted(
        (
            (order, concept.concept_key)
            for concept in terminology.concepts.values()
            if concept.is_matchable
            and isinstance(order := concept.extra.get("clarification_option"), int)
        ),
        key=lambda item: (item[0], item[1]),
    )
    if not ranked:
        return None

    options = [concept_label(key, target, terminology) for _, key in ranked]
    question = bundle.get(
        "clarification_symptom_question",
        options=", ".join(option.text for option in options),
    )
    return {
        "question": question,
        "reason": "no_symptom_resolved",
        "options": [
            {"concept_key": key, "label": option.to_dict()}
            for (_, key), option in zip(ranked, options)
        ],
    }


def build_localized_output(
    *,
    identification: LanguageIdentification,
    entities: list[Any],
    decision: Any,
    terminology: TerminologyIndex,
    requested_language: Language | str | None = None,
) -> LocalizedOutput:
    """Render one assessment into the target language.

    Reads only canonical concept keys, numeric values and the decision tier. No
    string produced here is a translation of another language's rendered output.
    """
    target = resolve_target_language(identification, requested_language)
    bundle = get_locale_bundle(target)

    headings = {
        key: bundle.get(key)
        for key in (
            "detected_language",
            "language_confidence",
            "symptoms_detected",
            "symptoms_denied",
            "body_locations",
            "duration",
            "severity",
            "frequency",
            "temporal_pattern",
            "risk_factors",
            "medical_history",
            "red_flags",
            "evidence",
            "assessment",
            "explanation",
            "recommendation",
            "disclaimer_heading",
        )
    }

    sections: dict[str, list[dict[str, Any]]] = {}
    duration_days: float | None = None
    duration_value: float | None = None
    duration_unit: str | None = None
    fallback_labels = 0

    for entity in entities:
        entity_type = getattr(entity, "entity_type", "") or ""
        if entity_type in {"DURATION", "ONSET"}:
            normalized = getattr(entity, "normalized_value", None) or {}
            days = normalized.get("duration_days")
            if days is not None and duration_days is None:
                duration_days = float(days)
                duration_value = normalized.get("value")
                duration_unit = normalized.get("unit")
            continue

        concept_key = getattr(entity, "concept_key", None)
        if not concept_key:
            continue

        label = concept_label(
            concept_key,
            target,
            terminology,
            fallback_en=getattr(entity, "concept_label_en", None),
        )
        if label.is_fallback:
            fallback_labels += 1

        # A denied symptom belongs in its own section. Putting it under
        # "symptoms detected" would invert the clinical meaning, which is the
        # single most dangerous presentation error in this system.
        if getattr(entity, "is_negated", False):
            section = "symptoms_denied"
        else:
            section = SECTION_FOR_ENTITY_TYPE.get(entity_type, "other")

        sections.setdefault(section, []).append(
            {
                "concept_key": concept_key,
                "label": label.to_dict(),
                "mention": getattr(entity, "mention_text", None),
                "confidence": round(float(getattr(entity, "confidence", 0.0)), 4),
                "is_negated": bool(getattr(entity, "is_negated", False)),
                "is_uncertain": bool(getattr(entity, "is_uncertain", False)),
                "entity_type": entity_type,
            }
        )

    notes: list[str] = []
    if fallback_labels:
        # Say plainly that some names are in English, rather than letting the user
        # assume everything shown was translated.
        notes.append(bundle.get("untranslated_label_note"))
    if identification.is_uncertain:
        notes.append(bundle.get("language_uncertain"))
    if not bundle.is_reviewed and bundle.locale != "en":
        notes.append(
            f"Interface translation for {bundle.language_name} has not been "
            "reviewed by a qualified translator."
        )

    summary: dict[str, Any] = {
        "language_display": describe_language(identification, bundle),
        "language_confidence": identification.confidence,
        "language_is_uncertain": identification.is_uncertain,
        "duration": format_duration(
            bundle, value=duration_value, unit=duration_unit, days=duration_days
        ),
        "duration_days": duration_days,
        "symptom_count": len(sections.get("symptoms", [])),
        "denied_count": len(sections.get("symptoms_denied", [])),
    }
    if not sections.get("symptoms"):
        summary["no_symptoms_message"] = bundle.get("no_symptoms_detected")

    clarification = build_clarification(
        sections=sections, bundle=bundle, target=target, terminology=terminology
    )

    # Decision tier: the engine picks the tier from canonical concepts; only the
    # label is localised here. An unmapped tier key keeps the engine's own label
    # rather than being silently blanked.
    category_key = getattr(decision, "category_key", None)
    if category_key:
        localisation_key = f"category_{category_key}"
        if localisation_key in bundle.strings:
            summary["category_label"] = bundle.get(localisation_key)
            summary["category_label_language"] = bundle.locale
        else:
            # An unmapped category keeps the ruleset's own English label rather
            # than rendering blank. The ruleset is the authoritative source for
            # this text, so falling back to it is correct, and the language is
            # reported so the UI can mark it.
            summary["category_label"] = getattr(decision, "category_label", None) or str(
                category_key
            )
            summary["category_label_language"] = "en"
        summary["category_key"] = str(category_key)

    score = getattr(decision, "indicator_score", None)
    max_score = getattr(decision, "max_assessable_score", None)
    if score is not None and max_score:
        summary["score_summary"] = bundle.get(
            "score_summary", score=int(score), max_score=int(max_score)
        )
        summary["indicator_score"] = float(score)
        summary["max_assessable_score"] = float(max_score)

    # Detailed clinical recommendation text is NOT translated here. It is
    # authored clinical guidance in the ruleset, available in English and Hindi
    # only, and an unreviewed machine rendering of it into four more languages
    # would put unverified clinical instructions in front of a user. The text is
    # passed through with its language declared so the UI can label it.
    recommendation = getattr(decision, "recommendation_text", None)
    if recommendation:
        if target is Language.HINDI and getattr(decision, "recommendation_text_hi", None):
            summary["recommendation"] = decision.recommendation_text_hi
            summary["recommendation_language"] = str(Language.HINDI)
        else:
            summary["recommendation"] = recommendation
            summary["recommendation_language"] = str(Language.ENGLISH)

    return LocalizedOutput(
        language=str(target),
        locale=bundle.locale,
        language_display=summary["language_display"],
        translation_status=bundle.translation_status,
        is_reviewed_translation=bundle.is_reviewed,
        text_direction=bundle.text_direction,
        headings=headings,
        sections=sections,
        summary=summary,
        disclaimer=bundle.disclaimer,
        disclaimer_en=bundle.disclaimer_en,
        notes=notes,
        clarification=clarification,
    )


__all__ = [*__all__, "build_clarification", "build_localized_output", "format_duration"]
