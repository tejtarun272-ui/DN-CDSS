"""Access to the real clinical cohort, aggregate-only.

Reads ``ml/reports/cohort_reference.json`` - group counts, quantiles and a symptom
score histogram - and never the subject-level analysis table. That boundary is
deliberate and structural: the served application has no code path that can reach
patient rows, so no request can return one.

What this layer is for
----------------------
Placing a user's reported symptom burden against a measured cohort, and carrying
the measured caveat that comes with it. In this cohort, symptom score was **not
significantly associated** with any objective nerve measure (Spearman rho -0.18 to
+0.02, all p > 0.12) and 46 of 80 subjects reported no symptoms at all.

That caveat is the honest contribution of the dataset to the assessment. It is
attached to results as context, not converted into a risk score.

What this layer deliberately does NOT do
----------------------------------------
It does not produce a neuropathy prediction. The cohort has no recorded neuropathy
diagnosis, and its features - skin-biopsy nerve fibre density, nerve conduction,
quantitative sensory thresholds - cannot be obtained from a symptom description.
A model trained on it is reported as a research artefact in
``docs/MODEL_CARD.md``; it is not consulted during an assessment.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

#: Filename inside the evaluation report directory.
REFERENCE_REPORT = "cohort_reference.json"
BASELINES_REPORT = "clinical_baselines.json"
PREPARATION_REPORT = "dataset_preparation.json"


@dataclass(frozen=True, slots=True)
class SymptomPercentile:
    """Where a symptom count sits in the reference cohort's distribution."""

    score: float
    percentile: float
    subjects_at_or_below: int
    cohort_size: int
    #: True when the cohort's own data does not support reading much into this.
    interpretation_is_limited: bool
    note: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "percentile": round(self.percentile, 1),
            "subjects_at_or_below": self.subjects_at_or_below,
            "cohort_size": self.cohort_size,
            "interpretation_is_limited": self.interpretation_is_limited,
            "note": self.note,
        }


@dataclass(frozen=True, slots=True)
class CohortReference:
    """The loaded aggregate reference, or a clear absence of it."""

    available: bool
    reason: str | None = None
    reference: dict[str, Any] | None = None
    association: dict[str, Any] | None = None
    model_summary: dict[str, Any] | None = None
    generated_at: str | None = None

    # -- symptom placement -------------------------------------------------
    def symptom_percentile(self, symptom_count: int) -> SymptomPercentile | None:
        """Percentile of ``symptom_count`` in the cohort's symptom-score histogram.

        Returns ``None`` when the reference is unavailable, rather than a made-up
        number. The caller renders nothing in that case.

        A caveat on comparability, stated because it is easy to overlook: the
        cohort's score is the study's Neuropathy Symptom Score, while the
        application counts distinct extracted symptom concepts. Both are ordinal
        symptom-burden measures on a similar range, but they are not the same
        instrument, so the percentile is indicative and is labelled as such.
        """
        if not self.available or not self.reference:
            return None
        histogram = (self.reference.get("symptom_score_histogram") or {}).get("bins")
        if not histogram:
            return None

        total = sum(int(entry["count"]) for entry in histogram)
        if total == 0:
            return None
        at_or_below = sum(
            int(entry["count"]) for entry in histogram if float(entry["score"]) <= symptom_count
        )
        percentile = 100.0 * at_or_below / total

        return SymptomPercentile(
            score=float(symptom_count),
            percentile=percentile,
            subjects_at_or_below=at_or_below,
            cohort_size=total,
            # Always limited, for a reason the data itself established.
            interpretation_is_limited=True,
            note=(
                "Indicative only. The reference measure is the study's Neuropathy "
                "Symptom Score, not this application's extracted concept count, and "
                "in this cohort symptom burden was not significantly associated with "
                "objective nerve damage."
            ),
        )

    def symptom_caveat(self) -> dict[str, Any] | None:
        """The measured symptom-vs-pathology caveat, ready to display."""
        if not self.available or not self.association:
            return None
        associations = self.association.get("associations") or []
        if not associations:
            return None
        strongest = max(associations, key=lambda entry: abs(float(entry["spearman_rho"])))
        return {
            "cohort_size": self.reference.get("subjects") if self.reference else None,
            "asymptomatic_subjects": self.association.get("asymptomatic_subjects"),
            "subjects_with_symptom_score": self.association.get(
                "subjects_with_symptom_score"
            )
            or self.association.get("subjects_with_nss_recorded"),
            "strongest_association": {
                "objective_measure": strongest["objective_measure"],
                "spearman_rho": strongest["spearman_rho"],
                "p_value": strongest["p_value"],
                "n": strongest["n"],
            },
            "all_associations": associations,
            "interpretation": self.association.get("interpretation"),
        }

    def to_dict(self) -> dict[str, Any]:
        if not self.available:
            return {"available": False, "reason": self.reason}
        return {
            "available": True,
            "generated_at": self.generated_at,
            "reference": self.reference,
            "symptom_pathology_association": self.association,
            "model_summary": self.model_summary,
        }


def _load(settings: Settings) -> CohortReference:
    path = settings.evaluation_report_dir / REFERENCE_REPORT
    if not path.is_file():
        # An absent dataset is a legitimate state, not an error: the application
        # runs without it and says so. Fabricating cohort figures would be far
        # worse than reporting their absence.
        return CohortReference(
            available=False,
            reason=(
                "Clinical cohort reference not generated yet. Run: "
                "python ml/scripts/prepare_clinical_dataset.py && "
                "python ml/scripts/train_clinical_baselines.py"
            ),
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("cohort reference unreadable", extra={"path": str(path)})
        return CohortReference(
            available=False, reason=f"Cohort reference could not be read: {exc}"
        )

    reference = payload.get("reference")
    if not isinstance(reference, dict) or not reference.get("subjects"):
        return CohortReference(
            available=False, reason="Cohort reference is present but has no subject count."
        )

    # Guard the privacy boundary in code, not only by convention: if a
    # subject-level field ever appears in this file, refuse to serve it.
    serialised = json.dumps(payload)
    for forbidden in ("subject_id", "Subject ID"):
        if forbidden in serialised:
            logger.error(
                "cohort reference contains subject-level fields; refusing to load",
                extra={"path": str(path), "field": forbidden},
            )
            return CohortReference(
                available=False,
                reason=(
                    "Cohort reference unexpectedly contains subject-level fields and "
                    "was not loaded. Regenerate it with the current pipeline."
                ),
            )

    logger.info(
        "clinical cohort reference loaded",
        extra={
            "subjects": reference.get("subjects"),
            "groups": list((reference.get("groups") or {}).keys()),
        },
    )
    return CohortReference(
        available=True,
        reference=reference,
        association=payload.get("symptom_pathology_association"),
        model_summary=payload.get("model_summary"),
        generated_at=payload.get("generated_at"),
    )


@functools.lru_cache(maxsize=1)
def get_cohort_reference() -> CohortReference:
    """The process-wide cohort reference."""
    return _load(get_settings())


def invalidate_cohort_reference() -> None:
    """Drop the cached reference; used by tests and after regenerating reports."""
    get_cohort_reference.cache_clear()


def load_report(name: str) -> dict[str, Any] | None:
    """Read one evaluation report by filename, or ``None`` if absent."""
    path = get_settings().evaluation_report_dir / name
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


__all__ = [
    "BASELINES_REPORT",
    "PREPARATION_REPORT",
    "REFERENCE_REPORT",
    "CohortReference",
    "SymptomPercentile",
    "get_cohort_reference",
    "invalidate_cohort_reference",
    "load_report",
]
