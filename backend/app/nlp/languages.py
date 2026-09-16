"""Shared script and language vocabulary.

This module exists to break an import cycle and to give the project a single
place where "which languages does this system support?" is answered. Both
:mod:`app.nlp.normalizer` (which detects language) and :mod:`app.nlp.resources`
(which loads per-language configuration) depend on these names, so they cannot
live in either one.

It deliberately contains **no logic beyond script arithmetic**. Which language a
script implies, which markers signal romanised Hindi, and which suffixes to strip
are all project decisions and live in ``knowledge/linguistics/normalization.yaml``.

Adding a seventh language is therefore: one Unicode block entry here, one
``script_languages`` line in the resource, one terminology variant set, one
locale bundle. No code branches anywhere.
"""

from __future__ import annotations

import re
from enum import StrEnum


class Script(StrEnum):
    """Writing systems the pipeline can distinguish.

    These are *scripts*, not languages. One script can write several languages
    (Devanagari writes Hindi, Marathi and Nepali) and one language can use
    several scripts (Hindi in Devanagari, or romanised as Hinglish). Keeping the
    two vocabularies separate is what lets the same Hindi concept be reached
    from either script.
    """

    DEVANAGARI = "devanagari"
    TELUGU = "telugu"
    KANNADA = "kannada"
    MALAYALAM = "malayalam"
    TAMIL = "tamil"
    LATIN = "latin"


class Language(StrEnum):
    """Detected input language class.

    ``MIXED`` is a *composition* status rather than a language: when it is
    returned, the detector also reports which languages are present, so the UI
    can say "Hindi + English" instead of the unhelpful "mixed".
    """

    ENGLISH = "english"
    HINDI = "hindi"
    TELUGU = "telugu"
    KANNADA = "kannada"
    MALAYALAM = "malayalam"
    TAMIL = "tamil"
    HINGLISH = "hinglish"
    MIXED = "mixed"
    UNKNOWN = "unknown"


#: Languages a user may explicitly request, and which therefore need a complete
#: localisation bundle. ``MIXED`` and ``UNKNOWN`` are detector outcomes, not
#: choices. ``HINGLISH`` is detectable and has an output bundle but is not
#: offered as a manual selection, because a user who wants Hindi output picks
#: Hindi.
SELECTABLE_LANGUAGES: tuple[Language, ...] = (
    Language.ENGLISH,
    Language.HINDI,
    Language.TELUGU,
    Language.KANNADA,
    Language.MALAYALAM,
    Language.TAMIL,
)

#: Every language that can render a result, including detector-only outcomes.
OUTPUT_LANGUAGES: tuple[Language, ...] = (*SELECTABLE_LANGUAGES, Language.HINGLISH)

#: Unicode block ranges per script, inclusive, taken from the Unicode Standard
#: code charts. This is reference data, not project policy, which is why it is
#: code: the ranges are facts about the encoding. Which *language* a script
#: implies is a project decision and lives in the resource file.
SCRIPT_BLOCKS: tuple[tuple[int, int, Script], ...] = (
    (0x0900, 0x097F, Script.DEVANAGARI),  # Devanagari
    (0xA8E0, 0xA8FF, Script.DEVANAGARI),  # Devanagari Extended
    (0x0B80, 0x0BFF, Script.TAMIL),  # Tamil
    (0x0C00, 0x0C7F, Script.TELUGU),  # Telugu
    (0x0C80, 0x0CFF, Script.KANNADA),  # Kannada
    (0x0D00, 0x0D7F, Script.MALAYALAM),  # Malayalam
    (0x0041, 0x005A, Script.LATIN),  # Basic Latin, uppercase
    (0x0061, 0x007A, Script.LATIN),  # Basic Latin, lowercase
)

#: Every script that is not Latin. Wherever the Hindi-only code asked "is this
#: Devanagari?", the multilingual code asks "is this any Indic script?".
INDIC_SCRIPTS: frozenset[Script] = frozenset(
    script for _, _, script in SCRIPT_BLOCKS if script is not Script.LATIN
)


def _character_class(ranges: tuple[tuple[int, int, Script], ...]) -> str:
    """Build the body of a regex character class covering ``ranges``."""
    return "".join(f"\\u{low:04x}-\\u{high:04x}" for low, high, _ in ranges)


INDIC_RANGES = tuple(entry for entry in SCRIPT_BLOCKS if entry[2] is not Script.LATIN)
INDIC_CLASS = _character_class(INDIC_RANGES)
#: Character class matching a letter in any supported script.
ALL_LETTER_CLASS = f"{INDIC_CLASS}A-Za-z"

INDIC_RE = re.compile(f"[{INDIC_CLASS}]")
LATIN_RE = re.compile(r"[A-Za-z]")

#: Per-script matchers derived from the block table, so adding a script to
#: :data:`SCRIPT_BLOCKS` is the only edit needed.
SCRIPT_RES: dict[Script, re.Pattern[str]] = {
    script: re.compile(
        "[" + _character_class(tuple(e for e in SCRIPT_BLOCKS if e[2] is script)) + "]"
    )
    for script in Script
}


#: The virama (vowel-suppressing sign) for each Indic script, from the Unicode
#: code charts. A virama says "this consonant has no inherent vowel and expects
#: another consonant", so a string ending in one is a broken orthographic
#: cluster rather than a word - except in Tamil, where the same sign (pulli)
#: legitimately ends consonant-final words such as கால். Whether a language
#: permits virama-final words is therefore configured per language in
#: ``normalization.yaml``, not decided here.
VIRAMAS: dict[Script, str] = {
    Script.DEVANAGARI: "\u094d",
    Script.TELUGU: "\u0c4d",
    Script.KANNADA: "\u0ccd",
    Script.MALAYALAM: "\u0d4d",
    Script.TAMIL: "\u0bcd",
}

#: All viramas, for the common "does this string end mid-cluster?" check.
ALL_VIRAMAS: frozenset[str] = frozenset(VIRAMAS.values())


def script_of(text: str) -> Script | None:
    """The dominant script of a string, or ``None`` when it has no letters.

    Used by the extraction layer to decide whether a candidate span and a
    terminology variant are written in the same script, which is what prevents a
    Tamil span from being grounded against a Telugu variant.
    """
    best: Script | None = None
    best_count = 0
    for script, pattern in SCRIPT_RES.items():
        count = len(pattern.findall(text))
        if count > best_count:
            best, best_count = script, count
    return best


def is_indic(text: str) -> bool:
    """True when the text contains any supported Indic-script character."""
    return INDIC_RE.search(text) is not None


__all__ = [
    "ALL_VIRAMAS",
    "VIRAMAS",
    "ALL_LETTER_CLASS",
    "INDIC_CLASS",
    "INDIC_RANGES",
    "INDIC_RE",
    "INDIC_SCRIPTS",
    "LATIN_RE",
    "OUTPUT_LANGUAGES",
    "SCRIPT_BLOCKS",
    "SCRIPT_RES",
    "SELECTABLE_LANGUAGES",
    "Language",
    "Script",
    "is_indic",
    "script_of",
]
