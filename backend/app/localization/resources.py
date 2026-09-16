"""Loader for the localisation bundles in ``knowledge/localization``.

Bundles are data, not code, for the same reason terminology is: adding a seventh
output language must not require touching Python. They are loaded once, validated
against the English reference bundle so a missing key is caught at startup rather
than as a blank label in front of a user, and cached process-wide.

What a bundle does and does not contain
--------------------------------------
Bundles carry **presentation strings only** - headings, connective phrasing, the
disclaimer. They deliberately do not carry symptom or body-part names. Those are
derived from the canonical terminology variant for the target language, which
already exists and already carries a provenance record. Duplicating them here
would create a second copy of the medical vocabulary that could drift away from
the one the extractor matches against, and would lose the provenance with it.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from app.core.errors import ConfigurationError
from app.core.logging import get_logger
from app.nlp.languages import OUTPUT_LANGUAGES, Language
from app.nlp.resources import file_sha, load_yaml

logger = get_logger(__name__)

#: The bundle every other bundle is validated against. English is the reference
#: because the source strings are authored in it.
REFERENCE_LOCALE = "en"

#: Provenance of a bundle's strings. Reported through the API so the interface can
#: be honest about what has and has not been professionally reviewed.
TRANSLATION_STATUSES: frozenset[str] = frozenset(
    {
        "reference",
        "professionally_reviewed",
        "project_authored",
        "project_authored_unreviewed",
    }
)


@dataclass(frozen=True, slots=True)
class LocaleBundle:
    """One language's presentation strings and metadata."""

    locale: str
    language: Language
    language_name: str
    language_endonym: str
    translation_status: str
    translation_source: str
    text_direction: str
    speech_locale: str
    strings: dict[str, str]
    disclaimer: str
    #: Authoritative English disclaimer, carried alongside an unreviewed
    #: translation. The disclaimer is safety-critical text, so the reader keeps
    #: access to the wording that was actually reviewed.
    disclaimer_en: str | None
    source_sha: str

    @property
    def is_reviewed(self) -> bool:
        return self.translation_status in {"reference", "professionally_reviewed"}

    def get(self, key: str, **substitutions: Any) -> str:
        """A localised string with ``{placeholder}`` substitution.

        A missing key raises rather than returning the key name: a blank or
        debug-looking label in a clinical interface is worse than a loud failure
        during development, and the startup validation makes it unreachable in
        practice.
        """
        try:
            template = self.strings[key]
        except KeyError as exc:
            raise ConfigurationError(
                f"Localisation key {key!r} is missing from bundle {self.locale!r}.",
                detail={"locale": self.locale, "key": key},
            ) from exc
        if not substitutions:
            return template
        try:
            return template.format(**substitutions)
        except (KeyError, IndexError) as exc:
            raise ConfigurationError(
                f"Localisation string {key!r} in bundle {self.locale!r} expects "
                f"placeholders that were not supplied.",
                detail={"locale": self.locale, "key": key, "template": template},
            ) from exc

    def metadata(self) -> dict[str, Any]:
        """Bundle provenance, for the API to expose without the strings."""
        return {
            "locale": self.locale,
            "language": str(self.language),
            "language_name": self.language_name,
            "language_endonym": self.language_endonym,
            "translation_status": self.translation_status,
            "translation_source": self.translation_source,
            "is_reviewed": self.is_reviewed,
            "text_direction": self.text_direction,
            "speech_locale": self.speech_locale,
            "string_count": len(self.strings),
        }


@dataclass(frozen=True, slots=True)
class LocalizationCatalogue:
    """Every loaded bundle, keyed by both locale code and language name."""

    bundles: dict[str, LocaleBundle] = field(default_factory=dict)
    fingerprint: str = ""

    def resolve(self, language: Language | str | None) -> LocaleBundle:
        """The bundle for a language, falling back to English.

        Falling back is correct rather than an error: ``MIXED`` and ``UNKNOWN``
        are legitimate detector outcomes with no bundle of their own, and an
        unsupported request should still produce a usable result page.
        """
        if language is not None:
            key = str(language)
            bundle = self.bundles.get(key)
            if bundle is not None:
                return bundle
            # Accept ISO codes as well as language names, since callers may hold
            # either form.
            for candidate in self.bundles.values():
                if candidate.locale == key:
                    return candidate
        return self.reference

    @property
    def reference(self) -> LocaleBundle:
        """The English bundle. Bundles are keyed by language name, not locale."""
        return self.bundles[str(Language.ENGLISH)]

    def available(self) -> list[dict[str, Any]]:
        """Metadata for every bundle, in the declared output-language order."""
        ordered: list[dict[str, Any]] = []
        for language in OUTPUT_LANGUAGES:
            bundle = self.bundles.get(str(language))
            if bundle is not None:
                ordered.append(bundle.metadata())
        return ordered


def _load_bundle(path: Path, language_codes: dict[str, str]) -> LocaleBundle:
    data = load_yaml(path)
    locale = str(data.get("locale") or path.stem)

    language_name = language_codes.get(locale, locale)
    try:
        language = Language(language_name)
    except ValueError as exc:
        raise ConfigurationError(
            f"Localisation bundle {path.name} declares locale {locale!r}, which does "
            "not map to a supported language.",
            detail={"path": str(path), "locale": locale},
        ) from exc

    status = str(data.get("translation_status", "project_authored_unreviewed"))
    if status not in TRANSLATION_STATUSES:
        raise ConfigurationError(
            f"Unknown translation_status {status!r} in {path.name}.",
            detail={"path": str(path), "allowed": sorted(TRANSLATION_STATUSES)},
        )

    strings = {str(key): str(value) for key, value in (data.get("strings") or {}).items()}
    disclaimer = str(data.get("disclaimer") or "").strip()
    if not disclaimer:
        raise ConfigurationError(
            f"Localisation bundle {path.name} has no disclaimer. Every supported "
            "language must carry the research-prototype disclaimer.",
            detail={"path": str(path)},
        )

    disclaimer_en = data.get("disclaimer_en")
    # Any bundle whose translation has NOT been reviewed must keep the reviewed
    # English wording with it, so the reader of safety-critical text is never left
    # with only an unverified rendering.
    #
    # The condition is "not reviewed" rather than one specific status value: an
    # earlier version keyed off project_authored_unreviewed alone, which let the
    # project_authored Hindi bundle ship without the fallback. Deriving the rule
    # from is_reviewed makes it hold for every status that is not reviewed.
    reviewed = status in {"reference", "professionally_reviewed"}
    if not reviewed and locale != REFERENCE_LOCALE and not disclaimer_en:
        raise ConfigurationError(
            f"Bundle {path.name} has translation_status {status!r}, which is not a "
            "reviewed status, but carries no disclaimer_en. Unreviewed disclaimer "
            "translations must ship the authoritative English wording alongside.",
            detail={"path": str(path), "translation_status": status},
        )

    return LocaleBundle(
        locale=locale,
        language=language,
        language_name=str(data.get("language_name") or language_name.title()),
        language_endonym=str(data.get("language_endonym") or language_name.title()),
        translation_status=status,
        translation_source=str(data.get("translation_source") or "").strip(),
        text_direction=str(data.get("text_direction") or "ltr"),
        speech_locale=str(data.get("speech_locale") or "en-IN"),
        strings=strings,
        disclaimer=disclaimer,
        disclaimer_en=str(disclaimer_en).strip() if disclaimer_en else None,
        source_sha=file_sha(path),
    )


def _build_catalogue(settings: Settings) -> LocalizationCatalogue:
    directory = settings.localization_dir
    if not directory.is_dir():
        raise ConfigurationError(
            f"Localisation directory not found: {directory}",
            detail={"directory": str(directory)},
        )

    # Locale code -> language name, from the same declaration the NLP layer uses,
    # so the two cannot disagree about what "te" means.
    from app.nlp.resources import get_linguistic_resources

    language_codes = dict(get_linguistic_resources().normalization.language_codes)

    paths = sorted(directory.glob("*.yaml"))
    if not paths:
        raise ConfigurationError(
            f"No localisation bundles found in {directory}",
            detail={"directory": str(directory)},
        )

    bundles: dict[str, LocaleBundle] = {}
    for path in paths:
        bundle = _load_bundle(path, {**language_codes, "hinglish": "hinglish"})
        bundles[str(bundle.language)] = bundle

    reference = next(
        (bundle for bundle in bundles.values() if bundle.locale == REFERENCE_LOCALE),
        None,
    )
    if reference is None:
        raise ConfigurationError(
            f"The reference localisation bundle ({REFERENCE_LOCALE}.yaml) is missing.",
            detail={"directory": str(directory)},
        )

    # Validate every bundle against the reference at load time. A key missing in
    # one language would otherwise surface as an empty heading in front of a user.
    expected = set(reference.strings)
    problems: list[str] = []
    for bundle in bundles.values():
        missing = expected - set(bundle.strings)
        extra = set(bundle.strings) - expected
        if missing:
            problems.append(f"{bundle.locale}: missing {sorted(missing)}")
        if extra:
            problems.append(f"{bundle.locale}: unknown {sorted(extra)}")
    if problems:
        raise ConfigurationError(
            "Localisation bundles are inconsistent with the English reference bundle.",
            detail={"problems": problems},
        )

    fingerprint = file_sha(directory / f"{REFERENCE_LOCALE}.yaml")[:16]
    logger.info(
        "localisation bundles loaded",
        extra={
            "locales": sorted(bundle.locale for bundle in bundles.values()),
            "string_count": len(expected),
            "reviewed": sorted(
                bundle.locale for bundle in bundles.values() if bundle.is_reviewed
            ),
        },
    )
    return LocalizationCatalogue(bundles=bundles, fingerprint=fingerprint)


@functools.lru_cache(maxsize=1)
def get_localization_catalogue() -> LocalizationCatalogue:
    """The process-wide localisation catalogue."""
    return _build_catalogue(get_settings())


def get_locale_bundle(language: Language | str | None) -> LocaleBundle:
    """The bundle for one language, falling back to English."""
    return get_localization_catalogue().resolve(language)


def invalidate_localization_cache() -> None:
    """Drop the cached catalogue; used by tests and by resource reloads."""
    get_localization_catalogue.cache_clear()


__all__ = [
    "REFERENCE_LOCALE",
    "TRANSLATION_STATUSES",
    "LocaleBundle",
    "LocalizationCatalogue",
    "get_locale_bundle",
    "get_localization_catalogue",
    "invalidate_localization_cache",
]
