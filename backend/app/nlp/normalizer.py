"""Offset-preserving text normalisation, tokenisation and language identification.

Why offsets matter
------------------
Normalisation rewrites the text (removes zero-width characters, folds nukta
forms, collapses whitespace). If we then extract an entity from the *normalised*
string and report its character offsets, those offsets will not line up with what
the user actually typed, and the UI will highlight the wrong substring.

So :func:`normalize_text` returns a :class:`NormalizedText` carrying an
``offset_map``: for every character position in the normalised string it records
the index of the character it came from in the original. Every span the pipeline
produces is translated back through that map before being stored, which is why
the frontend can highlight the exact original substring.

Language identification design
------------------------------
A transparent script-ratio plus function-word classifier is used rather than a
black-box language ID model. Three classes must be separated - Devanagari Hindi,
romanised Hindi (Hinglish) and English - and script ratio alone settles the
first, while a small marker lexicon settles the second. The result is explainable
in the UI ("62% Devanagari characters"), which a neural language ID score is not.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

from app.nlp.resources import NormalizationResource

# Devanagari block, including the extended vowel signs and Vedic marks.
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F\uA8E0-\uA8FF]")
#: Combining nukta. Unicode excludes base+nukta from composition, so these
#: sequences always arrive as two codepoints and are folded in the main loop.
NUKTA = "\u093c"
_LATIN_RE = re.compile(r"[A-Za-z]")
#: Word tokeniser: runs of Devanagari or Latin letters/digits, or single
#: punctuation marks (punctuation is kept because negation scope terminates on it).
_TOKEN_RE = re.compile(r"[\u0900-\u097F\uA8E0-\uA8FFA-Za-z0-9]+|[^\s\u0900-\u097FA-Za-z0-9]")


class Language(StrEnum):
    """Detected input language class."""

    HINDI = "hindi"
    HINGLISH = "hinglish"
    ENGLISH = "english"
    MIXED = "mixed"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class NormalizedText:
    """Result of surface normalisation.

    Attributes
    ----------
    original:
        Exactly what the user submitted.
    text:
        Normalised text used for all downstream processing.
    offset_map:
        ``offset_map[i]`` is the index in ``original`` that produced
        ``text[i]``. Length equals ``len(text)``.
    """

    original: str
    text: str
    offset_map: tuple[int, ...]

    def to_original_span(self, start: int, end: int) -> tuple[int, int]:
        """Translate a span on ``text`` back to a span on ``original``.

        ``end`` is exclusive. Returns a clamped, ordered span so a caller can
        always slice ``original`` safely.
        """
        if not self.offset_map:
            return (0, 0)
        length = len(self.offset_map)
        start = max(0, min(start, length - 1))
        end = max(start + 1, min(end, length))
        original_start = self.offset_map[start]
        # The last consumed character maps to its own original index; +1 makes
        # the returned span exclusive on the original string.
        original_end = self.offset_map[end - 1] + 1
        if original_end <= original_start:
            original_end = original_start + 1
        return (original_start, min(original_end, len(self.original)))

    def original_slice(self, start: int, end: int) -> str:
        """The original substring behind a normalised span."""
        o_start, o_end = self.to_original_span(start, end)
        return self.original[o_start:o_end]


@dataclass(frozen=True, slots=True)
class Token:
    """A word token with offsets into the *normalised* text."""

    text: str
    start: int
    end: int
    index: int

    @property
    def lower(self) -> str:
        return self.text.lower()


@dataclass(frozen=True, slots=True)
class ScriptProfile:
    """Character composition of the input, reported in the UI and stored."""

    total_characters: int
    alphabetic_characters: int
    devanagari_characters: int
    latin_characters: int
    digit_characters: int

    @property
    def devanagari_ratio(self) -> float:
        return self.devanagari_characters / self.alphabetic_characters if self.alphabetic_characters else 0.0

    @property
    def latin_ratio(self) -> float:
        return self.latin_characters / self.alphabetic_characters if self.alphabetic_characters else 0.0

    def to_dict(self) -> dict[str, float | int]:
        return {
            "total_characters": self.total_characters,
            "alphabetic_characters": self.alphabetic_characters,
            "devanagari_characters": self.devanagari_characters,
            "latin_characters": self.latin_characters,
            "digit_characters": self.digit_characters,
            "devanagari_ratio": round(self.devanagari_ratio, 4),
            "latin_ratio": round(self.latin_ratio, 4),
        }


@dataclass(frozen=True, slots=True)
class LanguageIdentification:
    """Outcome of language identification, with the evidence behind it."""

    language: Language
    confidence: float
    script_profile: ScriptProfile
    hinglish_marker_count: int
    hinglish_marker_ratio: float
    reason: str


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------
def normalize_text(raw: str, resource: NormalizationResource) -> NormalizedText:
    """Apply the configured surface normalisation, tracking character origins.

    The transformation is a single left-to-right pass so the offset map stays
    exact. Steps, in order:

    1. Unicode normal form (NFC by default) - applied to the whole string first
       because it can change string length; the map is built against the
       *NFC-normalised* original, and ``original`` is stored in that form so
       slicing remains consistent.
    2. Drop configured invisible characters.
    3. Drop the combining nukta after configured base consonants.
    4. Apply the digit + character translation table.
    5. Collapse character runs longer than ``max_repeated_characters``.
    6. Collapse whitespace runs to a single space and trim.
    """
    normalized_source = unicodedata.normalize(resource.unicode_form, raw)

    out_chars: list[str] = []
    out_map: list[int] = []

    # Track the previous emitted character and how many times it has repeated,
    # so emphasis spam ("dardddddd") is collapsed without touching legitimate
    # doubled consonants.
    previous_char: str | None = None
    repeat_count = 0
    pending_whitespace = False

    for source_index, char in enumerate(normalized_source):
        if char in resource.remove_characters:
            continue

        # Drop the nukta on Perso-Arabic loan consonants so "ज़्यादा" and
        # "ज्यादा" normalise together. Deleting one character keeps the offset
        # map consistent. ड़ / ढ़ are excluded by configuration because they are
        # distinct Hindi phonemes.
        if char == NUKTA and previous_char in resource.drop_nukta_after:
            continue

        if char.isspace():
            if resource.collapse_whitespace:
                # Defer emitting: avoids trailing whitespace and multiple spaces.
                pending_whitespace = bool(out_chars)
                continue
            replacement = char
        else:
            replacement = resource.translation_table.get(ord(char), char)

        if pending_whitespace:
            out_chars.append(" ")
            out_map.append(source_index)
            pending_whitespace = False
            previous_char = " "
            repeat_count = 1

        for out_char in replacement:
            if out_char == previous_char:
                repeat_count += 1
                # Whitespace is already collapsed above; only fold repeats of
                # non-space characters.
                if not out_char.isspace() and repeat_count > resource.max_repeated_characters:
                    continue
            else:
                previous_char = out_char
                repeat_count = 1
            out_chars.append(out_char)
            out_map.append(source_index)

    return NormalizedText(
        original=normalized_source,
        text="".join(out_chars),
        offset_map=tuple(out_map),
    )


def fold_roman(text: str, resource: NormalizationResource) -> str:
    """Script-aware folding used by the orthographic similarity channel.

    For **Latin-script** text the configured phonetic rules are applied, so an
    unseen Hinglish spelling ("soonapaan") lands near a known variant
    ("sunnapan"). The rules are lossy by design and are never used as model
    input or shown to the user.

    For **Devanagari** text the rules are skipped and the string is returned
    lower-cased only. This matters: the rule list ends with a
    ``[^a-z0-9 ] -> ""`` clean-up, which would delete every Devanagari
    character and silently zero the orthographic channel for all Hindi input.
    Devanagari is already canonicalised by :func:`normalize_text` (nukta forms,
    digits, invisible characters), so no further folding is needed.
    """
    lowered = text.lower() if resource.folding_lowercase else text
    if _DEVANAGARI_RE.search(lowered):
        return lowered.strip()
    folded = lowered
    for rule in resource.folding_rules:
        folded = rule.pattern.sub(rule.replace, folded)
    return folded.strip()


def content_tokens(text: str, stopwords: frozenset[str]) -> tuple[str, ...]:
    """Lower-cased alphanumeric tokens with function words removed.

    Used to compare the *informational* length of a span against a terminology
    variant. Counting raw tokens would make "raat ko" (one content word plus a
    postposition) look longer than it is.
    """
    return tuple(
        token.lower
        for token in tokenize(text)
        if is_word_token(token) and token.lower not in stopwords
    )


# ---------------------------------------------------------------------------
# Tokenisation
# ---------------------------------------------------------------------------
def tokenize(text: str) -> list[Token]:
    """Split normalised text into word tokens with offsets.

    This is *word* tokenisation for span-candidate generation and negation
    scoping - deliberately not the transformer's subword tokenisation, which
    happens inside the encoder. Keeping them separate means candidate spans are
    linguistically meaningful words rather than subword fragments.
    """
    return [
        Token(text=match.group(0), start=match.start(), end=match.end(), index=position)
        for position, match in enumerate(_TOKEN_RE.finditer(text))
    ]


def is_word_token(token: Token) -> bool:
    """True for alphanumeric tokens, False for punctuation."""
    return bool(token.text and (token.text[0].isalnum()))


# ---------------------------------------------------------------------------
# Language identification
# ---------------------------------------------------------------------------
def build_script_profile(text: str) -> ScriptProfile:
    """Count characters by script."""
    devanagari = len(_DEVANAGARI_RE.findall(text))
    latin = len(_LATIN_RE.findall(text))
    digits = sum(1 for char in text if char.isdigit())
    return ScriptProfile(
        total_characters=len(text),
        alphabetic_characters=devanagari + latin,
        devanagari_characters=devanagari,
        latin_characters=latin,
        digit_characters=digits,
    )


def identify_language(
    text: str, tokens: list[Token], resource: NormalizationResource
) -> LanguageIdentification:
    """Classify the input as Hindi, Hinglish, English, mixed or unknown.

    Decision order:

    1. No alphabetic characters at all -> ``UNKNOWN``.
    2. Devanagari share above ``devanagari_dominant_ratio`` -> ``HINDI``
       (or ``MIXED`` when a substantial Latin share is also present).
    3. Otherwise the text is Latin-script; the share of tokens matching the
       Hinglish marker lexicon decides ``HINGLISH`` vs ``ENGLISH``.

    Confidence is the margin by which the deciding ratio cleared its threshold,
    mapped onto ``[0.5, 1.0]`` - a genuine, explainable quantity rather than a
    fabricated probability.
    """
    profile = build_script_profile(text)

    if profile.alphabetic_characters == 0:
        return LanguageIdentification(
            language=Language.UNKNOWN,
            confidence=0.0,
            script_profile=profile,
            hinglish_marker_count=0,
            hinglish_marker_ratio=0.0,
            reason="No alphabetic characters were found in the input.",
        )

    word_tokens = [token for token in tokens if is_word_token(token)]
    marker_hits = sum(1 for token in word_tokens if token.lower in resource.hinglish_markers)
    marker_ratio = marker_hits / len(word_tokens) if word_tokens else 0.0

    devanagari_ratio = profile.devanagari_ratio
    latin_ratio = profile.latin_ratio

    if devanagari_ratio >= resource.devanagari_dominant_ratio:
        if latin_ratio > resource.devanagari_minimal_ratio * 4:
            language = Language.MIXED
            reason = (
                f"{devanagari_ratio:.0%} of letters are Devanagari with a further "
                f"{latin_ratio:.0%} Latin, indicating code-mixed text."
            )
        else:
            language = Language.HINDI
            reason = f"{devanagari_ratio:.0%} of letters are Devanagari."
        margin = (devanagari_ratio - resource.devanagari_dominant_ratio) / max(
            1e-9, 1.0 - resource.devanagari_dominant_ratio
        )
    elif devanagari_ratio > resource.devanagari_minimal_ratio:
        language = Language.MIXED
        reason = (
            f"Devanagari and Latin scripts are both present "
            f"({devanagari_ratio:.0%} Devanagari), indicating code-mixed text."
        )
        margin = devanagari_ratio
    elif marker_ratio >= resource.hinglish_marker_ratio:
        language = Language.HINGLISH
        reason = (
            f"{marker_hits} of {len(word_tokens)} words match the romanised Hindi "
            f"marker lexicon ({marker_ratio:.0%})."
        )
        margin = (marker_ratio - resource.hinglish_marker_ratio) / max(
            1e-9, 1.0 - resource.hinglish_marker_ratio
        )
    else:
        language = Language.ENGLISH
        reason = (
            "Text is Latin-script with no romanised Hindi markers "
            f"({marker_hits} of {len(word_tokens)} words matched)."
        )
        margin = 1.0 - marker_ratio / max(1e-9, resource.hinglish_marker_ratio)

    confidence = round(min(1.0, 0.5 + 0.5 * max(0.0, min(1.0, margin))), 4)
    return LanguageIdentification(
        language=language,
        confidence=confidence,
        script_profile=profile,
        hinglish_marker_count=marker_hits,
        hinglish_marker_ratio=round(marker_ratio, 4),
        reason=reason,
    )


__all__ = [
    "Language",
    "LanguageIdentification",
    "NormalizedText",
    "ScriptProfile",
    "Token",
    "build_script_profile",
    "content_tokens",
    "fold_roman",
    "identify_language",
    "is_word_token",
    "normalize_text",
    "tokenize",
]
