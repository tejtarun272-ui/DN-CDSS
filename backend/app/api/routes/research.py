"""Research endpoints over the real clinical cohort.

Serves **aggregate statistics only**. There is no endpoint that returns a
subject-level record, and the underlying service reads an aggregate report rather
than the analysis table, so no request can reach patient data.

Every figure returned here is computed by the pipeline in ``ml/scripts`` from the
provided spreadsheet. When the dataset has not been prepared, the endpoints say so
and return no numbers, rather than substituting placeholders.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.api.deps import SettingsDep
from app.research.cohort import (
    BASELINES_REPORT,
    PREPARATION_REPORT,
    get_cohort_reference,
    load_report,
)

router = APIRouter(tags=["research"])


@router.get(
    "/research/cohort",
    summary="Aggregate statistics for the real clinical cohort",
    response_model=None,
)
def cohort_statistics() -> dict[str, Any]:
    """Group sizes, measure distributions and the symptom-pathology caveat.

    Returns ``available: false`` with a reproduction command when the dataset has
    not been prepared locally. It never returns fabricated figures.
    """
    reference = get_cohort_reference()
    if not reference.available:
        return {
            "available": False,
            "reason": reference.reason,
            "note": (
                "No cohort figures are shown because none have been computed. See "
                "data/README.md for how to obtain and prepare the dataset."
            ),
        }

    payload = reference.to_dict()
    payload["privacy"] = (
        "Aggregate statistics only. Subject-level records are never served, and the "
        "service reads a pre-computed aggregate report rather than the analysis table."
    )
    payload["provenance_caveat"] = (
        "The origin, recruiting institution and country of this cohort are NOT "
        "documented in the supplied material. No claim is made about which "
        "population it represents. See docs/DATASET_PROFILE.md."
    )
    return payload


@router.get(
    "/research/cohort/model",
    summary="Baseline model trained on the cohort, with its limits",
    response_model=None,
)
def cohort_model(settings: SettingsDep) -> dict[str, Any]:
    """Metrics for the baseline models, and a plain statement of what they are not.

    The prominent field is ``predicts_neuropathy: false``. The cohort contains no
    recorded neuropathy diagnosis, so the target is glycaemic status, and a reader
    skimming metrics must not mistake this for a neuropathy classifier.
    """
    report = load_report(BASELINES_REPORT)
    if report is None:
        return {
            "available": False,
            "reason": (
                "Baseline models have not been trained. Run: "
                "python ml/scripts/train_clinical_baselines.py"
            ),
        }

    target = report.get("target") or {}
    return {
        "available": True,
        "generated_at": report.get("generated_at"),
        "random_seed": report.get("random_seed"),
        "dataset": report.get("dataset"),
        "target": target,
        # Repeated deliberately, and first: this is the field most likely to be
        # misread if it were buried.
        "predicts_neuropathy": False,
        "used_in_symptom_assessment": False,
        "why_not_used_in_assessment": (
            "Its features are skin-biopsy nerve fibre density, nerve conduction "
            "velocities and quantitative sensory thresholds. None of these can be "
            "obtained from a symptom description, so using this model during an "
            "assessment would require inventing its inputs."
        ),
        "features_used": report.get("features_used"),
        "features_excluded": report.get("features_excluded"),
        "evaluations": report.get("evaluations"),
        "best_model": report.get("best_model"),
        "permutation_importance": report.get("permutation_importance"),
        "limitations": report.get("limitations"),
    }


@router.get(
    "/research/cohort/preparation",
    summary="Dataset provenance, checksums and cleaning operations",
    response_model=None,
)
def cohort_preparation() -> dict[str, Any]:
    """The audit trail: source checksums and every cleaning decision."""
    report = load_report(PREPARATION_REPORT)
    if report is None:
        return {
            "available": False,
            "reason": (
                "Dataset has not been prepared. Run: "
                "python ml/scripts/prepare_clinical_dataset.py"
            ),
        }
    return {"available": True, **report}


__all__ = ["router"]
