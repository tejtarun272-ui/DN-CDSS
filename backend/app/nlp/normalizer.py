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
black-box language ID model. The classifier answers only "what script and
language is this?" - never "what does it mean medically?", which is the
extraction layer's job. Keeping the two apart is why a mis-detected language
degrades the *presentation* language but not the clinical result.

Script alone settles the five Indic-script languages, because Devanagari,
Telugu, Kannada, Malayalam and Tamil occupy disjoint Unicode blocks. Script
cannot settle romanised input, so a marker lexicon separates romanised Hindi
(Hinglish) from English. The result is explainable in the UI ("62% Devanagari
characters"), which a neural language ID score is not.

Adding a language is a data change: a Unicode block entry in ``_SCRIPT_BLOCKS``
and a ``script_language`` mapping in ``normalization.yaml``. There is no
per-language branch anywhere in this module.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


from app.nlp.languages import (
    ALL_VIRAMAS,
    ALL_LETTER_CLASS,
    INDIC_RE,
    INDIC_SCRIPTS,
    LATIN_RE,
    OUTPUT_LANGUAGES,
    SCRIPT_RES,
    SELECTABLE_LANGUAGES,
    Language,
    Script,
    is_indic,
    script_of,
)
from app.nlp.resources import NormalizationResource

#: Combining nukta. Unicode excludes base+nukta from composition, so these
#: sequences always arrive as two codepoints and are folded in the main loop.
NUKTA = "\u093c"

#: Word tokeniser: runs of letters/digits in any supported script, or single
#: punctuation marks (punctuation is kept because negation scope terminates on
#: it). Built from the shared script table, so a new script is covered without
#: touching this pattern.
_TOKEN_RE = re.compile(f"[{ALL_LETTER_CLASS}0-9]+|[^\\s{ALL_LETTER_CLASS}0-9]")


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
    """Character composition of the input, reported in the UI and stored.

    Counts are held in a mapping keyed by :class:`Script` so a new script needs
    no new field here, in the API schema, or in the stored JSON.
    """

    total_characters: int
    alphabetic_characters: int
    digit_characters: int
    counts: dict[Script, int] = field(default_factory=dict)

    def count(self, script: Script) -> int:
        return self.counts.get(script, 0)

    def ratio(self, script: Script) -> float:
        """Share of *alphabetic* characters written in ``script``."""
        if not self.alphabetic_characters:
            return 0.0
        return self.count(script) / self.alphabetic_characters

    @property
    def indic_characters(self) -> int:
        return sum(self.count(script) for script in INDIC_SCRIPTS)

    @property
    def indic_ratio(self) -> float:
        if not self.alphabetic_characters:
            return 0.0
        return self.indic_characters / self.alphabetic_characters

    @property
    def dominant_indic_script(self) -> Script | None:
        """The Indic script with the most characters, or ``None`` if no Indic.

        Used instead of "is it Devanagari?" throughout. Ties break on the block
        table order, which is deterministic.
        """
        best: Script | None = None
        best_count = 0
        for script in INDIC_SCRIPTS:
            count = self.count(script)
            if count > best_count:
                best, best_count = script, count
        return best

    # -- backwards-compatible accessors -------------------------------------
    # The Hindi-era API used these names; keeping them means the stored
    # ``script_profile`` JSON and the existing UI keep working unchanged.
    @property
    def devanagari_characters(self) -> int:
        return self.count(Script.DEVANAGARI)

    @property
    def latin_characters(self) -> int:
        return self.count(Script.LATIN)

    @property
    def devanagari_ratio(self) -> float:
        return self.ratio(Script.DEVANAGARI)

    @property
    def latin_ratio(self) -> float:
        return self.ratio(Script.LATIN)

    def to_dict(self) -> dict[str, float | int | dict[str, float | int]]:
        dominant = self.dominant_indic_script
        return {
            "total_characters": self.total_characters,
            "alphabetic_characters": self.alphabetic_characters,
            "digit_characters": self.digit_characters,
            # Only scripts actually present, so the payload stays small and a
            # reader can see at a glance which writing systems were used.
            "script_counts": {
                str(script): self.count(script)
                for script in Script
                if self.count(script)
            },
            "script_ratios": {
                str(script): round(self.ratio(script), 4)
                for script in Script
                if self.count(script)
            },
            "dominant_indic_script": str(dominant) if dominant else None,
            "indic_ratio": round(self.indic_ratio, 4),
            # Retained for compatibility with the pre-multilingual payload.
            "devanagari_characters": self.devanagari_characters,
            "latin_characters": self.latin_characters,
            "devanagari_ratio": round(self.devanagari_ratio, 4),
            "latin_ratio": round(self.latin_ratio, 4),
        }


@dataclass(frozen=True, slots=True)
class LanguageComponent:
    """One language detected inside the input, with the share it accounts for."""

    language: Language
    share: float

    def to_dict(self) -> dict[str, float | str]:
        return {"language": str(self.language), "share": round(self.share, 4)}


@dataclass(frozen=True, slots=True)
class LanguageIdentification:
    """Outcome of language identification, with the evidence behind it."""

    language: Language
    confidence: float
    script_profile: ScriptProfile
    hinglish_marker_count: int
    hinglish_marker_ratio: float
    reason: str
    #: Languages present, most significant first. Length > 1 means code-mixed.
    components: tuple[LanguageComponent, ...] = ()
    #: The language whose localisation bundle should render the result. For
    #: code-mixed input this is the dominant *non-English* language, because a
    #: Hindi+English speaker is better served by Hindi output than by English.
    primary_language: Language = Language.UNKNOWN
    #: True when the detector is not confident enough to pick the output
    #: language on its own; the UI offers a manual selector in that case.
    is_uncertain: bool = False

    @property
    def is_mixed(self) -> bool:
        return len(self.components) > 1

    def to_dict(self) -> dict[str, object]:
        return {
            "language": str(self.language),
            "primary_language": str(self.primary_language),
            "confidence": self.confidence,
            "is_mixed": self.is_mixed,
            "is_uncertain": self.is_uncertain,
            "components": [component.to_dict() for component in self.components],
            "script_profile": self.script_profile.to_dict(),
            "hinglish_marker_count": self.hinglish_marker_count,
            "hinglish_marker_ratio": self.hinglish_marker_ratio,
            "reason": self.reason,
        }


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

    For text in **any supported Indic script** the rules are skipped and the
    string is returned lower-cased only. This matters: the rule list ends with a
    ``[^a-z0-9 ] -> ""`` clean-up, which would delete every non-Latin character
    and silently zero the orthographic channel for Hindi, Telugu, Kannada,
    Malayalam and Tamil alike. Those scripts are already canonicalised by
    :func:`normalize_text` (nukta forms, digits, invisible characters), so no
    further folding is needed.

    The check is ``any Indic script`` rather than ``Devanagari`` specifically -
    that one-word generalisation is what extends the fix from Hindi to all four
    Dravidian languages.
    """
    lowered = text.lower() if resource.folding_lowercase else text
    if INDIC_RE.search(lowered):
        return lowered.strip()
    folded = lowered
    for rule in resource.folding_rules:
        folded = rule.pattern.sub(rule.replace, folded)
    return folded.strip()


def morphological_forms(
    text: str, resource: NormalizationResource, language: str
) -> tuple[str, ...]:
    """The surface form plus successively de-suffixed stems, most specific first.

    Telugu, Kannada, Malayalam and Tamil attach case and number markers directly
    to the noun, so the form in the text differs from the terminology variant by
    a suffix rather than by a separate word::

        కాళ్లు  + లో   ->  కాళ్లలో      (Telugu locative)
        ಕಾಲುಗಳು + ಅಲ್ಲಿ ->  ಕಾಲುಗಳಲ್ಲಿ   (Kannada locative)
        கால்கள் + இல்  ->  கால்களில்    (Tamil locative)

    Because agglutination *stacks* morphemes, stripping is applied iteratively
    with atomic suffixes rather than by matching one long composite: ``ಕಾಲುಗಳಲ್ಲಿ``
    loses the locative ``ಲ್ಲಿ`` to give ``ಕಾಲುಗಳ``, then the plural ``ಗಳ`` to give
    ``ಕಾಲು``. Listing composite suffixes instead invites false boundaries -
    ``ಗಳಿಂದ`` matches inside ``ತಿಂಗಳಿಂದ`` and would wrongly yield ``ತಿಂ``.

    Crucially this **returns every form including the original** rather than
    replacing it. The caller scores all of them and keeps the best match, so an
    over-eager strip can only add a form that fails to match - it can never
    corrupt a match that the surface form would have made. That property is what
    makes approximate morphology safe to use in a clinical pipeline.

    A stem is only produced when it stays at least ``morphology_min_stem_chars``
    long and does not end in a dangling virama, unless the language allows
    virama-final words (Tamil does: ``கால்`` is a complete word; Telugu, Kannada
    and Malayalam do not).

    Languages with no configured suffixes - Hindi, English and Hinglish, which
    mark case with separate postpositions - yield just the surface form.
    """
    surface = text.strip()
    suffixes = resource.suffixes_for(language)
    if not suffixes or not surface:
        return (surface,)

    allow_virama = language in resource.morphology_allow_virama_final
    virama = resource.virama_for(language)
    forms: list[str] = [surface]
    current = surface
    # Bounded so a pathological suffix set cannot loop; three rounds covers
    # case + number + adverbial stacking, which is the deepest form observed.
    for _ in range(resource.morphology_max_rounds):
        for suffix in suffixes:  # longest-first within each round
            if len(current) <= len(suffix) or not current.endswith(suffix):
                continue
            stem = current[: -len(suffix)]
            if len(stem) < resource.morphology_min_stem_chars:
                continue
            if not allow_virama and stem[-1] in ALL_VIRAMAS:
                continue
            if stem not in forms:
                forms.append(stem)
            # Attaching a vowel sign *displaces* the virama on the consonant it
            # attaches to: Tamil கள் + ாக is written களாக, with the pulli gone.
            # So when the stripped suffix begins with a dependent vowel sign,
            # the base form is the stem with its virama restored - that is how
            # மாதங்களாக reaches மாதங்கள் rather than the bare மாதங்கள.
            if allow_virama and virama and unicodedata.category(suffix[0]) in ("Mn", "Mc"):
                restored = stem + virama
                if restored not in forms:
                    forms.append(restored)
            current = stem
            break
        else:
            break
    return tuple(forms)


def strip_morphology(text: str, resource: NormalizationResource, language: str) -> str:
    """The most reduced stem for ``text``; convenience wrapper for diagnostics.

    Prefer :func:`morphological_forms` in matching code, so the surface form
    stays available and an incorrect strip cannot lose a correct match.
    """
    return morphological_forms(text, resource, language)[-1]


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
    """Count characters by script across every supported writing system."""
    counts: dict[Script, int] = {}
    for script, pattern in SCRIPT_RES.items():
        count = len(pattern.findall(text))
        if count:
            counts[script] = count
    digits = sum(1 for char in text if char.isdigit())
    return ScriptProfile(
        total_characters=len(text),
        alphabetic_characters=sum(counts.values()),
        digit_characters=digits,
        counts=counts,
    )


def _script_display(script: Script) -> str:
    return str(script).capitalize()


def identify_language(
    text: str, tokens: list[Token], resource: NormalizationResource
) -> LanguageIdentification:
    """Classify the input by script and marker lexicon.

    Decision order, identical in shape to the Hindi-only version but driven by
    the dominant Indic script rather than by Devanagari specifically:

    1. No alphabetic characters at all -> ``UNKNOWN``.
    2. A dominant Indic script whose share clears ``indic_dominant_ratio`` ->
       the language that script implies (``MIXED`` status when a substantial
       Latin share is also present, e.g. English medical terms inside a Tamil
       sentence).
    3. An Indic script present but below the dominant threshold -> ``MIXED``.
    4. Otherwise the text is Latin-script; the share of tokens matching the
       romanised-Hindi marker lexicon decides ``HINGLISH`` vs ``ENGLISH``.

    Confidence has two factors, both real and both explainable:

    * **margin** - how far the deciding ratio cleared its threshold, on [0, 1].
    * **evidence** - how much text the decision rests on. One word matching the
      marker lexicon yields ``marker_ratio == 1.0``, which must not become
      confidence 1.0. Short inputs are therefore damped, which is why "jalan"
      reports low confidence and sets :attr:`is_uncertain`.

    The two are multiplied and mapped onto ``[0, 1]``. Nothing here is a
    fabricated probability, and no branch depends on the *meaning* of the words.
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
            components=(),
            primary_language=Language.UNKNOWN,
            is_uncertain=True,
        )

    word_tokens = [token for token in tokens if is_word_token(token)]
    marker_hits = sum(1 for token in word_tokens if token.lower in resource.hinglish_markers)
    marker_ratio = marker_hits / len(word_tokens) if word_tokens else 0.0

    latin_ratio = profile.latin_ratio
    dominant = profile.dominant_indic_script
    dominant_ratio = profile.ratio(dominant) if dominant else 0.0
    # Which language an Indic script implies is project policy, so it comes from
    # the resource file rather than from a branch here.
    script_language = resource.script_language(str(dominant)) if dominant else None
    mixed_latin_floor = resource.indic_minimal_ratio * 4

    components: tuple[LanguageComponent, ...]

    if dominant and script_language and dominant_ratio >= resource.indic_dominant_ratio:
        script_name = _script_display(dominant)
        if latin_ratio > mixed_latin_floor:
            language = Language.MIXED
            components = (
                LanguageComponent(script_language, dominant_ratio),
                LanguageComponent(Language.ENGLISH, latin_ratio),
            )
            reason = (
                f"{dominant_ratio:.0%} of letters are {script_name} with a further "
                f"{latin_ratio:.0%} Latin, indicating code-mixed text."
            )
        else:
            language = script_language
            components = (LanguageComponent(script_language, dominant_ratio),)
            reason = f"{dominant_ratio:.0%} of letters are {script_name}."
        margin = (dominant_ratio - resource.indic_dominant_ratio) / max(
            1e-9, 1.0 - resource.indic_dominant_ratio
        )
        # Script identity is near-deterministic, but a single stray character
        # must not decide a language, so require a few characters of evidence.
        evidence = min(1.0, profile.indic_characters / max(1, resource.min_indic_characters))
    elif dominant and script_language and dominant_ratio > resource.indic_minimal_ratio:
        language = Language.MIXED
        components = (
            LanguageComponent(script_language, dominant_ratio),
            LanguageComponent(Language.ENGLISH, latin_ratio),
        )
        reason = (
            f"{_script_display(dominant)} and Latin scripts are both present "
            f"({dominant_ratio:.0%} {_script_display(dominant)}), indicating code-mixed text."
        )
        margin = dominant_ratio
        evidence = min(1.0, profile.indic_characters / max(1, resource.min_indic_characters))
    elif marker_ratio >= resource.hinglish_marker_ratio:
        language = Language.HINGLISH
        components = (LanguageComponent(Language.HINGLISH, 1.0),)
        reason = (
            f"{marker_hits} of {len(word_tokens)} words match the romanised Hindi "
            f"marker lexicon ({marker_ratio:.0%})."
        )
        margin = (marker_ratio - resource.hinglish_marker_ratio) / max(
            1e-9, 1.0 - resource.hinglish_marker_ratio
        )
        # The lexicon channel needs words to be trustworthy.
        evidence = min(1.0, len(word_tokens) / max(1, resource.min_tokens_for_confidence))
    else:
        language = Language.ENGLISH
        components = (LanguageComponent(Language.ENGLISH, 1.0),)
        reason = (
            "Text is Latin-script with no romanised Hindi markers "
            f"({marker_hits} of {len(word_tokens)} words matched)."
        )
        margin = 1.0 - marker_ratio / max(1e-9, resource.hinglish_marker_ratio)
        evidence = min(1.0, len(word_tokens) / max(1, resource.min_tokens_for_confidence))

    margin = max(0.0, min(1.0, margin))
    confidence = round(max(0.0, min(1.0, (0.5 + 0.5 * margin) * evidence)), 4)

    # For code-mixed input, present the result in the dominant non-English
    # language: a Hindi+English speaker is better served by Hindi than English.
    primary = next(
        (component.language for component in components if component.language is not Language.ENGLISH),
        Language.ENGLISH,
    )
    uncertain = confidence < resource.language_uncertain_below
    if uncertain:
        reason = (
            f"{reason} Confidence is low ({confidence:.2f}) because the input is short; "
            "the language can be set manually."
        )
    return LanguageIdentification(
        language=language,
        confidence=confidence,
        script_profile=profile,
        hinglish_marker_count=marker_hits,
        hinglish_marker_ratio=round(marker_ratio, 4),
        reason=reason,
        components=components,
        primary_language=primary,
        is_uncertain=uncertain,
    )


__all__ = [
    "INDIC_SCRIPTS",
    "SELECTABLE_LANGUAGES",
    "Language",
    "LanguageComponent",
    "LanguageIdentification",
    "NormalizedText",
    "Script",
    "ScriptProfile",
    "Token",
    "build_script_profile",
    "content_tokens",
    "fold_roman",
    "identify_language",
    "is_word_token",
    "normalize_text",
    "script_of",
    "strip_morphology",
    "tokenize",
]
