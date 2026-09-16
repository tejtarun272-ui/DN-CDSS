"""Loading and caching of declarative linguistic resources.

Why this file exists
--------------------
Every rule the NLP layer applies - normalisation maps, stopwords, negation cues,
numerals, duration units - lives in ``knowledge/linguistics/*.yaml``. This module
is the single place that reads those files, validates their shape, and turns them
into fast lookup structures (dicts, frozensets, compiled regexes).

Two properties matter:

*Fail loudly at boot, not silently at inference.* A malformed resource file
raises :class:`~app.core.errors.ConfigurationError` with the offending path, so a
typo cannot degrade extraction quality unnoticed.

*Compile once.* Regexes and sorted cue lists are built at load time and cached,
because they are used on every request.
"""

from __future__ import annotations

import functools
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.core.config import Settings, get_settings
from app.core.errors import ConfigurationError
from app.core.logging import get_logger
from app.nlp.languages import VIRAMAS, Language, Script

logger = get_logger(__name__)


def load_yaml(path: Path) -> dict[str, Any]:
    """Read one YAML document, with actionable errors."""
    if not path.exists():
        raise ConfigurationError(
            f"Required resource file is missing: {path}",
            detail={"path": str(path)},
        )
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        raise ConfigurationError(
            f"Resource file is not valid YAML: {path}",
            detail={"path": str(path), "cause": str(exc)},
        ) from exc
    if not isinstance(data, dict):
        raise ConfigurationError(
            f"Resource file must contain a YAML mapping at the top level: {path}",
            detail={"path": str(path), "found_type": type(data).__name__},
        )
    return data


def file_sha(path: Path) -> str:
    """SHA-256 of a resource file, used for version fingerprinting."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def content_sha(text: str) -> str:
    """SHA-256 of a string."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ===========================================================================
# Normalisation resource
# ===========================================================================
@dataclass(frozen=True, slots=True)
class FoldingRule:
    """One compiled regex substitution used by the phonetic folder."""

    pattern: re.Pattern[str]
    replace: str


@dataclass(frozen=True, slots=True)
class NormalizationResource:
    """Parsed ``normalization.yaml``."""

    version: str
    unicode_form: str
    remove_characters: frozenset[str]
    translation_table: dict[int, str]
    max_repeated_characters: int
    collapse_whitespace: bool
    min_single_token_chars: int
    #: Base consonants whose combining nukta (U+093C) should be dropped.
    drop_nukta_after: frozenset[str]
    folding_lowercase: bool
    folding_rules: tuple[FoldingRule, ...]
    stopwords: frozenset[str]
    stopwords_by_language: dict[str, frozenset[str]]
    #: Share of alphabetic characters in one Indic script above which that
    #: script's language is taken as the input language.
    indic_dominant_ratio: float
    #: Share above which an Indic script counts as *present* (code-mixing).
    indic_minimal_ratio: float
    hinglish_marker_ratio: float
    hinglish_markers: frozenset[str]
    #: ISO code -> language name, so resource files may key per-language
    #: lists by either form without the two conventions drifting apart.
    language_codes: dict[str, str]
    #: Script name -> language name. Project policy, not a Unicode fact: the
    #: Devanagari block also writes Marathi and Nepali, so the mapping is a
    #: configured choice rather than something to hardcode.
    script_languages: dict[str, str]
    #: Evidence floors that keep confidence honest on very short input.
    min_indic_characters: int
    min_tokens_for_confidence: int
    #: Below this confidence the detector reports itself uncertain and the UI
    #: offers a manual language choice.
    language_uncertain_below: float
    #: Case/postposition suffixes per language, longest-first, used to reduce
    #: agglutinated Dravidian surface forms to their base for span matching.
    morphology_suffixes: dict[str, tuple[str, ...]]
    morphology_min_stem_chars: int
    morphology_max_rounds: int
    #: Languages whose orthography permits a virama-final word. Tamil does
    #: (கால்), Telugu/Kannada/Malayalam effectively do not, so a stem ending in a
    #: virama there means the suffix match cut through a consonant cluster.
    morphology_allow_virama_final: frozenset[str]
    source_sha: str

    def script_language(self, script: str) -> Language | None:
        """The language a script implies, or ``None`` when unmapped."""
        name = self.script_languages.get(script)
        if not name:
            return None
        try:
            return Language(name)
        except ValueError:
            return None

    def suffixes_for(self, language: str) -> tuple[str, ...]:
        return self.morphology_suffixes.get(language, ())

    def resolve_language(self, key: str) -> Language | None:
        """Map an ISO code or a language name onto a :class:`Language`.

        The resource files use short ISO codes for per-language lists
        (``stopwords.te``, ``suffixes.ta``) because that is the conventional and
        compact key, while :class:`Language` values are full names. Rather than
        letting the two conventions drift, the mapping is declared once in
        ``normalization.yaml`` and resolved here, so either form works wherever
        a language is named.
        """
        if not key:
            return None
        candidate = self.language_codes.get(key, key)
        try:
            return Language(candidate)
        except ValueError:
            return None

    def virama_for(self, language: str) -> str | None:
        """The virama of the script this language is written in, if Indic.

        Accepts either an ISO code or a language name.
        """
        resolved = self.resolve_language(language)
        if resolved is None:
            return None
        for script, name in self.script_languages.items():
            if name != str(resolved):
                continue
            try:
                return VIRAMAS.get(Script(script))
            except ValueError:
                return None
        return None

    @classmethod
    def from_file(cls, path: Path) -> NormalizationResource:
        data = load_yaml(path)
        surface = data.get("surface") or {}
        folding = data.get("romanization_folding") or {}
        stopword_map: dict[str, frozenset[str]] = {}
        for language, words in (data.get("stopwords") or {}).items():
            stopword_map[str(language)] = frozenset(str(word) for word in (words or []))
        all_stopwords = frozenset().union(*stopword_map.values()) if stopword_map else frozenset()

        # One translation table covering digits and character equivalences: a
        # single str.translate pass is both faster and easier to reason about
        # than chained replaces.
        table: dict[int, str] = {}
        for source, target in (surface.get("digit_map") or {}).items():
            if len(source) == 1:
                table[ord(source)] = str(target)
        for source, target in (surface.get("character_map") or {}).items():
            if len(source) == 1:
                table[ord(source)] = str(target)

        rules: list[FoldingRule] = []
        for entry in folding.get("rules") or []:
            try:
                rules.append(
                    FoldingRule(pattern=re.compile(entry["pattern"]), replace=str(entry["replace"]))
                )
            except (KeyError, re.error) as exc:
                raise ConfigurationError(
                    f"Invalid romanization_folding rule in {path}: {entry!r}",
                    detail={"path": str(path), "cause": str(exc)},
                ) from exc

        span_generation = data.get("span_generation") or {}
        language_id = data.get("language_identification") or {}
        morphology = data.get("morphology") or {}
        return cls(
            version=str(data.get("resource_version", "unknown")),
            unicode_form=str(surface.get("unicode_form", "NFC")),
            remove_characters=frozenset(surface.get("remove_characters") or []),
            translation_table=table,
            max_repeated_characters=int(surface.get("max_repeated_characters", 3)),
            collapse_whitespace=bool(surface.get("collapse_whitespace", True)),
            min_single_token_chars=int(span_generation.get("min_single_token_chars", 1)),
            drop_nukta_after=frozenset(
                str(base)[0] for base in (surface.get("drop_nukta_after") or []) if str(base)
            ),
            folding_lowercase=bool(folding.get("lowercase", True)),
            folding_rules=tuple(rules),
            stopwords=all_stopwords,
            stopwords_by_language=stopword_map,
            # The multilingual names are preferred; the Devanagari-era names are
            # still accepted so an older resource file keeps working unchanged.
            indic_dominant_ratio=float(
                language_id.get(
                    "indic_dominant_ratio",
                    language_id.get("devanagari_dominant_ratio", 0.5),
                )
            ),
            indic_minimal_ratio=float(
                language_id.get(
                    "indic_minimal_ratio",
                    language_id.get("devanagari_minimal_ratio", 0.05),
                )
            ),
            hinglish_marker_ratio=float(language_id.get("hinglish_marker_ratio", 0.12)),
            hinglish_markers=frozenset(
                str(marker).lower() for marker in (language_id.get("hinglish_markers") or [])
            ),
            language_codes={
                str(code): str(name)
                for code, name in (language_id.get("language_codes") or {}).items()
            },
            script_languages={
                str(script): str(language)
                for script, language in (language_id.get("script_languages") or {}).items()
            },
            min_indic_characters=int(language_id.get("min_indic_characters", 3)),
            min_tokens_for_confidence=int(language_id.get("min_tokens_for_confidence", 4)),
            language_uncertain_below=float(language_id.get("uncertain_below", 0.65)),
            morphology_suffixes={
                str(language): tuple(
                    # Longest first so "లలో" is stripped before "లో" and the
                    # longer, more specific match wins.
                    sorted((str(s) for s in (suffixes or [])), key=len, reverse=True)
                )
                for language, suffixes in (morphology.get("suffixes") or {}).items()
            },
            morphology_min_stem_chars=int(morphology.get("min_stem_chars", 3)),
            morphology_max_rounds=int(morphology.get("max_rounds", 3)),
            morphology_allow_virama_final=frozenset(
                str(language) for language in (morphology.get("allow_virama_final") or [])
            ),
            source_sha=file_sha(path),
        )


# ===========================================================================
# Negation resource
# ===========================================================================
@dataclass(frozen=True, slots=True)
class NegationCue:
    """A negation or uncertainty trigger and the direction of its scope.

    ``scope='preceding'`` means the cue negates tokens *before* it, which is the
    normal Hindi pattern (``जलन नहीं है``). ``scope='following'`` is the English
    pattern (``no burning``).
    """

    form: str
    tokens: tuple[str, ...]
    scope: str
    window: int
    language: str

    @property
    def length(self) -> int:
        return len(self.tokens)


@dataclass(frozen=True, slots=True)
class NegationResource:
    """Parsed ``negation.yaml``."""

    version: str
    default_window: int
    negation_cues: tuple[NegationCue, ...]
    uncertainty_cues: tuple[NegationCue, ...]
    scope_terminators: frozenset[str]
    pseudo_negations: tuple[tuple[str, ...], ...]
    uncertainty_multiplier: float
    #: Entity types a negation scope is allowed to flip. A BODY_LOCATION or
    #: DURATION is not a clinical assertion and must not be marked negated.
    negatable_entity_types: frozenset[str]
    source_sha: str

    @staticmethod
    def _parse_cues(
        entries: list[dict[str, Any]], default_window: int, path: Path
    ) -> tuple[NegationCue, ...]:
        cues: list[NegationCue] = []
        for entry in entries or []:
            form = str(entry.get("form", "")).strip()
            if not form:
                raise ConfigurationError(
                    f"Negation cue without a 'form' in {path}", detail={"entry": str(entry)}
                )
            scope = str(entry.get("scope", "following"))
            if scope not in {"preceding", "following", "both"}:
                raise ConfigurationError(
                    f"Unknown negation scope {scope!r} in {path}",
                    detail={"form": form, "allowed": ["preceding", "following", "both"]},
                )
            cues.append(
                NegationCue(
                    form=form,
                    tokens=tuple(form.lower().split()),
                    scope=scope,
                    window=int(entry.get("window", default_window)),
                    language=str(entry.get("language", "unknown")),
                )
            )
        # Longest cue first so "नहीं होता" wins over "नहीं".
        cues.sort(key=lambda cue: cue.length, reverse=True)
        return tuple(cues)

    @classmethod
    def from_file(cls, path: Path) -> NegationResource:
        data = load_yaml(path)
        default_window = int(data.get("default_window_tokens", 5))
        return cls(
            version=str(data.get("resource_version", "unknown")),
            default_window=default_window,
            negation_cues=cls._parse_cues(data.get("negation_cues"), default_window, path),
            uncertainty_cues=cls._parse_cues(data.get("uncertainty_cues"), default_window, path),
            scope_terminators=frozenset(
                str(token).lower() for token in (data.get("scope_terminators") or [])
            ),
            pseudo_negations=tuple(
                tuple(str(phrase).lower().split()) for phrase in (data.get("pseudo_negations") or [])
            ),
            uncertainty_multiplier=float(data.get("uncertainty_confidence_multiplier", 0.8)),
            negatable_entity_types=frozenset(
                str(item).strip().upper() for item in (data.get("negatable_entity_types") or [])
            ),
            source_sha=file_sha(path),
        )


# ===========================================================================
# Temporal resource
# ===========================================================================
@dataclass(frozen=True, slots=True)
class TimeUnit:
    unit: str
    days: float


@dataclass(frozen=True, slots=True)
class VagueDuration:
    tokens: tuple[str, ...]
    approx_days: float
    label: str


@dataclass(frozen=True, slots=True)
class OnsetPattern:
    onset: str
    label_en: str
    label_hi: str
    tokens: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TemporalResource:
    """Parsed ``temporal.yaml``.

    The duration regex is *composed here* from the lexicons, so no time-unit
    vocabulary is written into Python source.
    """

    version: str
    number_words: dict[str, float]
    fraction_words: dict[str, float]
    additive_half_markers: frozenset[str]
    unit_lookup: dict[str, TimeUnit]
    prefixes: frozenset[str]
    connectors: frozenset[str]
    approximate_markers: frozenset[str]
    vague_durations: tuple[VagueDuration, ...]
    onset_patterns: tuple[OnsetPattern, ...]
    duration_pattern: re.Pattern[str]
    source_sha: str

    @classmethod
    def from_file(cls, path: Path) -> TemporalResource:
        data = load_yaml(path)

        number_words = {
            str(word).lower(): float(value) for word, value in (data.get("number_words") or {}).items()
        }
        fraction_words = {
            str(word).lower(): float(value)
            for word, value in (data.get("fraction_words") or {}).items()
        }

        unit_lookup: dict[str, TimeUnit] = {}
        for entry in data.get("units") or []:
            try:
                unit = TimeUnit(unit=str(entry["unit"]), days=float(entry["days"]))
            except (KeyError, TypeError, ValueError) as exc:
                raise ConfigurationError(
                    f"Invalid time unit entry in {path}: {entry!r}", detail={"cause": str(exc)}
                ) from exc
            for form in entry.get("forms") or []:
                unit_lookup[str(form).lower()] = unit
        if not unit_lookup:
            raise ConfigurationError(f"No time units defined in {path}")

        prefixes = frozenset(str(word).lower() for word in (data.get("prefixes") or []))
        connectors = frozenset(str(word).lower() for word in (data.get("connectors") or []))

        vague = tuple(
            VagueDuration(
                tokens=tuple(str(form).lower().split()),
                approx_days=float(entry["approx_days"]),
                label=str(entry.get("label", "")),
            )
            for entry in (data.get("vague_durations") or [])
            for form in entry.get("forms") or []
        )

        onsets = tuple(
            OnsetPattern(
                onset=str(entry["onset"]),
                label_en=str(entry.get("label_en", "")),
                label_hi=str(entry.get("label_hi", "")),
                tokens=tuple(str(form).lower().split()),
            )
            for entry in (data.get("onset_patterns") or [])
            for form in entry.get("forms") or []
        )

        # ---- compose the duration regex from the lexicons -----------------
        # Shape: [prefix]* (number | number-word | fraction-word) <unit> [connector]*
        def alternation(words: list[str] | frozenset[str]) -> str:
            escaped = sorted((re.escape(word) for word in words), key=len, reverse=True)
            return "|".join(escaped)

        quantity_words = sorted(
            set(number_words) | set(fraction_words), key=len, reverse=True
        )
        pattern = (
            r"(?P<prefix>(?:(?:" + alternation(prefixes) + r")\s+){0,2})"
            r"(?P<quantity>\d+(?:\.\d+)?|" + alternation(quantity_words) + r")"
            r"\s*"
            r"(?P<unit>" + alternation(list(unit_lookup)) + r")"
            r"(?P<suffix>(?:\s+(?:" + alternation(connectors) + r")){0,2})"
        )
        try:
            compiled = re.compile(pattern, re.IGNORECASE | re.UNICODE)
        except re.error as exc:  # pragma: no cover - guards resource typos
            raise ConfigurationError(
                f"Composed duration regex failed to compile from {path}",
                detail={"cause": str(exc)},
            ) from exc

        return cls(
            version=str(data.get("resource_version", "unknown")),
            number_words=number_words,
            fraction_words=fraction_words,
            additive_half_markers=frozenset(
                str(word).lower() for word in (data.get("additive_half_markers") or [])
            ),
            unit_lookup=unit_lookup,
            prefixes=prefixes,
            connectors=connectors,
            approximate_markers=frozenset(
                str(word).lower() for word in (data.get("approximate_markers") or [])
            ),
            vague_durations=vague,
            onset_patterns=onsets,
            duration_pattern=compiled,
            source_sha=file_sha(path),
        )


# ===========================================================================
# Aggregate
# ===========================================================================
@dataclass(frozen=True, slots=True)
class LinguisticResources:
    """All linguistic resources plus a combined version fingerprint."""

    normalization: NormalizationResource
    negation: NegationResource
    temporal: TemporalResource
    fingerprint: str = field(default="")

    @classmethod
    def load(cls, settings: Settings | None = None) -> LinguisticResources:
        settings = settings or get_settings()
        directory = settings.linguistic_resource_dir
        normalization = NormalizationResource.from_file(directory / "normalization.yaml")
        negation = NegationResource.from_file(directory / "negation.yaml")
        temporal = TemporalResource.from_file(directory / "temporal.yaml")
        combined = content_sha(
            normalization.source_sha + negation.source_sha + temporal.source_sha
        )[:16]
        logger.info(
            "linguistic resources loaded",
            extra={
                "directory": str(directory),
                "normalization_version": normalization.version,
                "negation_cues": len(negation.negation_cues),
                "time_units": len(set(u.unit for u in temporal.unit_lookup.values())),
                "fingerprint": combined,
            },
        )
        return cls(
            normalization=normalization,
            negation=negation,
            temporal=temporal,
            fingerprint=combined,
        )


@functools.lru_cache(maxsize=1)
def get_linguistic_resources() -> LinguisticResources:
    """Process-wide cached resources. Call ``.cache_clear()`` in tests."""
    return LinguisticResources.load()


__all__ = [
    "FoldingRule",
    "LinguisticResources",
    "NegationCue",
    "NegationResource",
    "NormalizationResource",
    "OnsetPattern",
    "TemporalResource",
    "TimeUnit",
    "VagueDuration",
    "content_sha",
    "file_sha",
    "get_linguistic_resources",
    "load_yaml",
]
