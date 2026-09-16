"""DURATION and ONSET extraction.

Why this is deterministic rather than embedding-based
----------------------------------------------------
Duration is a compositional numeric expression: "तीन महीने से" means
3 x 30.4375 days. Embedding similarity can recognise that a span *looks like* a
duration, but it cannot recover the value, and the value is exactly what the
decision layer needs (a three-month history is a different clinical picture from
a two-day one).

So duration uses a deterministic parser. The important property is that the
parser owns no vocabulary: numerals, unit names, prefixes and connectors all come
from ``knowledge/linguistics/temporal.yaml``, and the regex itself is *composed
from those lists* by :class:`~app.nlp.resources.TemporalResource`. Adding a
dialect word for "month" is a data edit.

Handled shapes
--------------
==============================  ===========================
input                           normalised
==============================  ===========================
``पिछले तीन महीने से``            91.3 days, approximate=False
``3 mahine se``                 91.3 days
``for 3 months``                91.3 days
``डेढ़ साल से``                    547.9 days (fraction word)
``साढ़े तीन साल``                  1278.4 days (additive half)
``कई सालों से``                    1095 days, approximate=True
==============================  ===========================
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.nlp.normalizer import Token
from app.nlp.resources import TemporalResource


@dataclass(frozen=True, slots=True)
class DurationMention:
    """A parsed duration expression with character offsets on normalised text."""

    text: str
    char_start: int
    char_end: int
    value: float
    unit: str
    days: float
    approximate: bool
    #: 1.0 for an exact numeric parse, lower when the value came from a vague
    #: expression such as "कई सालों से". This is a real, explainable derating,
    #: not a fabricated model confidence.
    confidence: float

    def to_normalized_value(self) -> dict[str, Any]:
        return {
            "value": round(self.value, 4),
            "unit": self.unit,
            "duration_days": round(self.days, 2),
            "approximate": self.approximate,
        }


@dataclass(frozen=True, slots=True)
class OnsetMention:
    """A parsed onset descriptor."""

    text: str
    char_start: int
    char_end: int
    onset: str
    label_en: str
    label_hi: str
    confidence: float

    def to_normalized_value(self) -> dict[str, Any]:
        return {"onset": self.onset, "label_en": self.label_en, "label_hi": self.label_hi}


def _quantity_value(raw: str, resource: TemporalResource) -> float | None:
    """Interpret a matched quantity as a number."""
    token = raw.strip().lower()
    if not token:
        return None
    try:
        return float(token)
    except ValueError:
        pass
    if token in resource.number_words:
        return resource.number_words[token]
    if token in resource.fraction_words:
        return resource.fraction_words[token]
    return None


def extract_durations(text: str, resource: TemporalResource) -> list[DurationMention]:
    """Find every duration expression in ``text``.

    Vague expressions are matched first and their character ranges are excluded
    from numeric matching, so "कई सालों से" is not also parsed as a bare unit.
    """
    lowered = text.lower()
    mentions: list[DurationMention] = []
    claimed: list[tuple[int, int]] = []

    def overlaps(start: int, end: int) -> bool:
        return any(start < c_end and end > c_start for c_start, c_end in claimed)

    # --- vague expressions ------------------------------------------------
    for vague in resource.vague_durations:
        phrase = " ".join(vague.tokens)
        search_from = 0
        while True:
            position = lowered.find(phrase, search_from)
            if position == -1:
                break
            end = position + len(phrase)
            if not overlaps(position, end):
                mentions.append(
                    DurationMention(
                        text=text[position:end],
                        char_start=position,
                        char_end=end,
                        value=vague.approx_days,
                        unit="day",
                        days=vague.approx_days,
                        approximate=True,
                        # Vague phrases give a lower bound only.
                        confidence=0.6,
                    )
                )
                claimed.append((position, end))
            search_from = end

    # --- numeric expressions ---------------------------------------------
    for match in resource.duration_pattern.finditer(text):
        start, end = match.span()
        if overlaps(start, end):
            continue
        quantity_raw = match.group("quantity") or ""
        unit_raw = (match.group("unit") or "").lower()
        unit = resource.unit_lookup.get(unit_raw)
        if unit is None:
            continue
        value = _quantity_value(quantity_raw, resource)
        if value is None:
            continue

        prefix_raw = (match.group("prefix") or "").lower()
        prefix_tokens = prefix_raw.split()

        # "साढ़े तीन साल" = 3 + 0.5 years. The additive marker appears in the
        # prefix group because it precedes the number.
        if any(token in resource.additive_half_markers for token in prefix_tokens):
            value += 0.5

        approximate = any(token in resource.approximate_markers for token in prefix_tokens)
        days = value * unit.days
        mentions.append(
            DurationMention(
                text=text[start:end].strip(),
                char_start=start,
                char_end=end,
                value=value,
                unit=unit.unit,
                days=days,
                approximate=approximate,
                confidence=0.9 if approximate else 1.0,
            )
        )
        claimed.append((start, end))

    mentions.sort(key=lambda mention: mention.char_start)
    return mentions


#: Confidence for an onset matched by exact configured phrase.
#:
#: 1.0 is correct here rather than fabricated: this is a deterministic substring
#: match against a phrase declared in ``temporal.yaml``, so the phrase is either
#: present or it is not. There is no model inference and therefore nothing to be
#: uncertain about. Named rather than inlined so the distinction from a
#: model-derived score is visible at the call site.
EXACT_PHRASE_CONFIDENCE = 1.0


def extract_onsets(text: str, resource: TemporalResource) -> list[OnsetMention]:
    """Find onset descriptors ("अचानक", "dheere dheere", "gradually")."""
    lowered = text.lower()
    mentions: list[OnsetMention] = []
    claimed: list[tuple[int, int]] = []

    # Longest phrase first so "धीरे-धीरे" beats a bare "धीरे".
    patterns = sorted(resource.onset_patterns, key=lambda item: len(item.tokens), reverse=True)
    for pattern in patterns:
        phrase = " ".join(pattern.tokens)
        search_from = 0
        while True:
            position = lowered.find(phrase, search_from)
            if position == -1:
                break
            end = position + len(phrase)
            if not any(position < c_end and end > c_start for c_start, c_end in claimed):
                mentions.append(
                    OnsetMention(
                        text=text[position:end],
                        char_start=position,
                        char_end=end,
                        onset=pattern.onset,
                        label_en=pattern.label_en,
                        label_hi=pattern.label_hi,
                        confidence=EXACT_PHRASE_CONFIDENCE,
                    )
                )
                claimed.append((position, end))
            search_from = end

    mentions.sort(key=lambda mention: mention.char_start)
    return mentions


def token_index_for_char(tokens: list[Token], char_position: int) -> int:
    """Index of the token containing (or nearest after) a character position."""
    for token in tokens:
        if token.start <= char_position < token.end:
            return token.index
        if token.start > char_position:
            return token.index
    return max(0, len(tokens) - 1)


__all__ = [
    "DurationMention",
    "OnsetMention",
    "extract_durations",
    "extract_onsets",
    "token_index_for_char",
]
