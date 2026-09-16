"""Language support and coverage reporting.

This endpoint exists because "we support six languages" is a claim that needs
evidence. It reports, per language and from live data:

* whether a localisation bundle exists, and whether it has been reviewed
* how many terminology variants exist, split by provenance level
* how many concepts are reachable in that language at all
* the measured encoder separation margin, when an evaluation report is present

The point is that a reader can see exactly where support is solid and where it is
thin, instead of inferring full parity from a row of language buttons. Coverage
figures are computed from the database, never hardcoded, and the encoder margins
are read from the evaluation report rather than asserted - if the evaluation has
not been run, the field says so.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter
from sqlalchemy import func, select

from app.api.deps import SessionDep, SettingsDep
from app.db.models import Assessment, TerminologyConcept, TerminologyVariant
from app.localization.resources import get_localization_catalogue
from app.nlp.languages import OUTPUT_LANGUAGES, SELECTABLE_LANGUAGES, Language
from app.nlp.resources import get_linguistic_resources

router = APIRouter(tags=["languages"])

#: Provenance levels that mean a human checked the term against a citable source.
ATTRIBUTED = ("supervisor_validated", "published_instrument")


@router.get(
    "/languages",
    summary="Supported languages, with measured coverage per language",
    response_model=None,
)
def list_languages(session: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    """Report language support with the evidence behind it."""
    catalogue = get_localization_catalogue()
    normalization = get_linguistic_resources().normalization
    # language name -> ISO code, inverted from the single declared mapping.
    code_for = {name: code for code, name in normalization.language_codes.items()}

    # -- terminology coverage, straight from the database ------------------
    variant_rows = session.execute(
        select(
            TerminologyVariant.language,
            TerminologyVariant.verification,
            func.count().label("count"),
            func.count(func.distinct(TerminologyVariant.concept_id)).label("concepts"),
        ).group_by(TerminologyVariant.language, TerminologyVariant.verification)
    ).all()

    matchable_concepts = (
        session.scalar(
            select(func.count())
            .select_from(TerminologyConcept)
            .where(TerminologyConcept.is_matchable.is_(True))
        )
        or 0
    )

    by_language: dict[str, dict[str, Any]] = {}
    for language_code, verification, count, concepts in variant_rows:
        entry = by_language.setdefault(
            language_code, {"variants": 0, "concepts": set(), "by_verification": {}}
        )
        entry["variants"] += int(count)
        entry["by_verification"][verification] = int(count)

    # Distinct concept counts need their own query: summing per-verification
    # distinct counts would double-count a concept that has variants at two
    # different provenance levels.
    concept_rows = session.execute(
        select(
            TerminologyVariant.language,
            func.count(func.distinct(TerminologyVariant.concept_id)),
        ).group_by(TerminologyVariant.language)
    ).all()
    concepts_for = {code: int(count) for code, count in concept_rows}

    # -- assessment volumes, for the research dashboard --------------------
    detected_rows = session.execute(
        select(Assessment.detected_language, func.count()).group_by(
            Assessment.detected_language
        )
    ).all()
    detected_counts = {str(name): int(count) for name, count in detected_rows}
    output_rows = session.execute(
        select(Assessment.output_language, func.count())
        .where(Assessment.output_language.is_not(None))
        .group_by(Assessment.output_language)
    ).all()
    output_counts = {str(name): int(count) for name, count in output_rows}

    # -- measured encoder margins, if an evaluation has been run -----------
    encoder_margins: dict[str, float] = {}
    encoder_report_note = (
        "Not evaluated yet. Run: python ml/scripts/compare_encoders.py"
    )
    report_path = settings.evaluation_report_dir / "encoder_comparison.json"
    if report_path.is_file():
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            # write_report nests the payload under "metrics"; accept either shape
            # so a report from an older run is still readable.
            body = report.get("metrics") or report
            selected = body.get("per_language_margin") or {}
            encoder_margins = {
                str(key): float(value) for key, value in selected.items()
            }
            if encoder_margins:
                encoder_report_note = (
                    "Separation margin = mean(synonym cosine) - mean(unrelated "
                    "cosine). Below about 0.15 the encoder cannot be thresholded "
                    "reliably for that language."
                )
        except (json.JSONDecodeError, OSError, TypeError, ValueError):
            encoder_report_note = "Evaluation report present but could not be read."

    languages: list[dict[str, Any]] = []
    for language in OUTPUT_LANGUAGES:
        name = str(language)
        code = code_for.get(name, name)
        bundle = catalogue.bundles.get(name)
        terminology = by_language.get(code, {})
        variant_total = int(terminology.get("variants", 0) or 0)
        verification_split = dict(terminology.get("by_verification", {}) or {})
        attributed = sum(verification_split.get(level, 0) for level in ATTRIBUTED)
        concept_total = concepts_for.get(code, 0)

        languages.append(
            {
                "language": name,
                "code": code,
                "display_name": bundle.language_name if bundle else name.title(),
                "endonym": bundle.language_endonym if bundle else name.title(),
                "selectable": language in SELECTABLE_LANGUAGES,
                "speech_locale": bundle.speech_locale if bundle else None,
                "interface": {
                    "has_bundle": bundle is not None,
                    "translation_status": bundle.translation_status if bundle else None,
                    "is_reviewed": bundle.is_reviewed if bundle else False,
                    "translation_source": bundle.translation_source if bundle else None,
                },
                "terminology": {
                    "variant_count": variant_total,
                    "concepts_covered": concept_total,
                    "matchable_concepts_total": matchable_concepts,
                    "concept_coverage_ratio": (
                        round(concept_total / matchable_concepts, 4)
                        if matchable_concepts
                        else None
                    ),
                    "by_verification": verification_split,
                    "attributed_variant_count": attributed,
                },
                "encoder_separation_margin": encoder_margins.get(name),
                "assessments": {
                    "detected_as": detected_counts.get(name, 0),
                    "rendered_in": output_counts.get(name, 0),
                },
            }
        )

    return {
        "languages": languages,
        "detection": {
            "method": (
                "Unicode script ratio for the five Indic-script languages, plus a "
                "romanised-Hindi marker lexicon to separate Hinglish from English. "
                "Confidence is scaled by how much text the decision rests on, so "
                "short inputs report low confidence rather than a fabricated one."
            ),
            "mixed_status_counts": {
                name: count
                for name, count in detected_counts.items()
                if name in {str(Language.MIXED), str(Language.UNKNOWN)}
            },
            "uncertain_below": normalization.language_uncertain_below,
        },
        "encoder": {
            "model": settings.retrieval_model_name,
            "revision": settings.retrieval_model_revision,
            "note": encoder_report_note,
        },
        "coverage_caveat": (
            "Terminology coverage is the honest limit on regional-language support. "
            "Variants are only marked supervisor_validated or published_instrument "
            "when a source can be cited; concepts without a validated variant in a "
            "language have no native term and fall back to an English label rather "
            "than an invented translation. Interface bundles marked "
            "project_authored_unreviewed have not been checked by a qualified "
            "translator."
        ),
    }


__all__ = ["router"]
