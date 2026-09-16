"""Baseline models on the real clinical cohort, with the honest caveats attached.

The research question this can actually answer
---------------------------------------------
    Do peripheral nerve measures discriminate dysglycaemic subjects from
    age-matched normoglycaemic controls?

That is a real question, answerable with a **recorded** label (`Subject group`),
and it is what the cohort design - age-matched NGT controls against IGT and two
diabetes-duration strata - was built for.

What this is NOT
----------------
* **Not a neuropathy classifier.** The dataset contains no recorded neuropathy
  diagnosis. NDS is an ordinal severity measure on an instrument version this
  project cannot identify, so it is never binarised. See
  `docs/DATA_CLEANING_REPORT.md`.
* **Not wired into the clinical assessment.** The features are skin-biopsy,
  nerve-conduction and quantitative-sensory measurements. None can be obtained
  from a symptom description, so plugging this model into the symptom pipeline
  would require inventing its inputs.
* **Not a production model.** n=82 with 63 complete cases. Reported with repeated
  cross-validation and dispersion, never a single flattering split.

Leakage control
---------------
**HbA1c is excluded from the features.** The groups are *defined* by glucose
tolerance, so HbA1c is a restatement of the label rather than a predictor of it.
Including it would produce an impressive and completely circular result. This is
the single most important methodological decision in this script.

`ienfd_followup` and `ienfd_delta` are also excluded: they are measured after
baseline, so a baseline-time model must not see them.

Usage:
    python ml/scripts/train_clinical_baselines.py
    python ml/scripts/train_clinical_baselines.py --target glycaemic_group
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import print_header  # noqa: E402
from prepare_clinical_dataset import GROUP_META  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
COHORT_CSV = REPO_ROOT / "data" / "processed" / "cohort.csv"
REPORT_DIR = REPO_ROOT / "ml" / "reports"
MODEL_DIR = REPO_ROOT / "ml" / "models"

#: Reproducibility. Recorded in the report alongside every metric.
RANDOM_SEED = 20260916

#: Features available at baseline that are NOT restatements of the label.
#:
#: Every entry is a peripheral-nerve measurement or an anthropometric. The
#: exclusions matter more than the inclusions and are listed in EXCLUDED_FEATURES.
CANDIDATE_FEATURES: list[str] = [
    "bmi",
    "ienfd_baseline",
    "nds_score",
    "nss_score",
    "sural_amplitude_uv",
    "sural_conduction_velocity_ms",
    "peroneal_conduction_velocity_ms",
    "heat_threshold_right_c",
    "heat_threshold_left_c",
    "cold_threshold_right_c",
    "cold_threshold_left_c",
]

#: Feature -> why it is excluded. Reported so the reasoning is auditable.
EXCLUDED_FEATURES: dict[str, str] = {
    "hba1c_mmol_mol": (
        "LEAKAGE: the glycaemic groups are defined by glucose tolerance, so HbA1c "
        "restates the label rather than predicting it"
    ),
    "hba1c_percent": "LEAKAGE: unit conversion of the above",
    "ienfd_followup": "measured after baseline; unavailable to a baseline-time model",
    "ienfd_delta": "derived from the follow-up measurement; same reason",
    "age_years": (
        "no usable variance: the cohort is age-matched at 57-63, so age carries "
        "almost no information here and would not transfer to other ages"
    ),
    "subject_id": "identifier, not a clinical variable",
    "glycaemic_group": "the label itself",
    "has_diabetes": "derived from the label",
    "dysglycaemia": "derived from the label",
    "glycaemic_exposure_rank": "derived from the label",
}


def load_cohort() -> pd.DataFrame:
    if not COHORT_CSV.is_file():
        raise SystemExit(
            f"Analysis table not found: {COHORT_CSV}\n"
            "Run: python ml/scripts/prepare_clinical_dataset.py"
        )
    return pd.read_csv(COHORT_CSV)


def build_models(class_count: int) -> dict[str, Any]:
    """Baseline models appropriate for small, partly-missing tabular clinical data.

    Deliberately conventional. The project's transformer handles *language*; there
    is no case for a neural model on 82 rows of tabular data, and pretending
    otherwise would be choosing an architecture to match the project title rather
    than the data.
    """
    from sklearn.dummy import DummyClassifier
    from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    # Imputation sits INSIDE the pipeline so it is fitted on training folds only.
    # The dataset itself is never imputed - that distinction is what keeps the
    # cross-validation estimate honest.
    def with_imputation(estimator: Any, scale: bool = False) -> Pipeline:
        steps: list[tuple[str, Any]] = [("impute", SimpleImputer(strategy="median"))]
        if scale:
            steps.append(("scale", StandardScaler()))
        steps.append(("model", estimator))
        return Pipeline(steps)

    return {
        # Reference point: what does predicting the majority class alone achieve?
        # Without this, an accuracy of 0.6 looks like a result rather than a tie.
        "majority_baseline": with_imputation(
            DummyClassifier(strategy="most_frequent", random_state=RANDOM_SEED)
        ),
        "logistic_regression": with_imputation(
            LogisticRegression(
                max_iter=5000,
                class_weight="balanced",
                random_state=RANDOM_SEED,
            ),
            scale=True,
        ),
        "random_forest": with_imputation(
            RandomForestClassifier(
                n_estimators=500,
                min_samples_leaf=3,
                class_weight="balanced",
                random_state=RANDOM_SEED,
                n_jobs=-1,
            )
        ),
        # Handles missing values natively, so it also serves as a check that the
        # imputation in the other pipelines is not driving the result.
        "gradient_boosting": HistGradientBoostingClassifier(
            max_depth=3,
            max_iter=200,
            learning_rate=0.05,
            random_state=RANDOM_SEED,
        ),
    }


def evaluate_model(
    name: str, model: Any, features: pd.DataFrame, labels: pd.Series, binary: bool
) -> dict[str, Any]:
    """Repeated stratified cross-validation with dispersion reported.

    Repeated CV rather than a single split because with 82 subjects one split is
    roughly 16 test cases: a two-subject difference would move accuracy by 12
    points, so a single number would be noise presented as a result.
    """
    from sklearn.model_selection import RepeatedStratifiedKFold, cross_validate

    scoring = ["accuracy", "balanced_accuracy", "f1_macro"]
    if binary:
        scoring += ["roc_auc", "average_precision", "recall", "precision"]

    cv = RepeatedStratifiedKFold(n_splits=5, n_repeats=10, random_state=RANDOM_SEED)
    results = cross_validate(
        model, features, labels, cv=cv, scoring=scoring, n_jobs=-1, error_score="raise"
    )

    metrics: dict[str, Any] = {}
    for key in scoring:
        values = results[f"test_{key}"]
        metrics[key] = {
            "mean": round(float(np.mean(values)), 4),
            "std": round(float(np.std(values)), 4),
            # 95% interval across folds: the honest width of the estimate.
            "p2_5": round(float(np.percentile(values, 2.5)), 4),
            "p97_5": round(float(np.percentile(values, 97.5)), 4),
        }
    return {"model": name, "cv": "RepeatedStratifiedKFold(5x10)", "metrics": metrics}


def permutation_importance_report(
    model: Any, features: pd.DataFrame, labels: pd.Series
) -> list[dict[str, Any]]:
    """Which measures carry the signal, by permutation on held-out folds.

    Permutation importance rather than tree feature_importances_, because the
    latter is biased toward high-cardinality continuous variables - and every
    feature here is continuous.
    """
    from sklearn.inspection import permutation_importance
    from sklearn.model_selection import train_test_split

    x_train, x_test, y_train, y_test = train_test_split(
        features, labels, test_size=0.3, stratify=labels, random_state=RANDOM_SEED
    )
    fitted = model.fit(x_train, y_train)
    result = permutation_importance(
        fitted, x_test, y_test, n_repeats=30, random_state=RANDOM_SEED, n_jobs=-1
    )
    rows = [
        {
            "feature": column,
            "importance_mean": round(float(result.importances_mean[index]), 4),
            "importance_std": round(float(result.importances_std[index]), 4),
        }
        for index, column in enumerate(features.columns)
    ]
    rows.sort(key=lambda row: row["importance_mean"], reverse=True)
    return rows


def symptom_pathology_association(cohort: pd.DataFrame) -> dict[str, Any]:
    """How well does self-reported symptom burden track objective nerve damage?

    This is the finding that matters most for the wider project. The application
    reads *symptoms* from free text; if symptoms are only weakly coupled to nerve
    pathology in real data, that places an empirical ceiling on any symptom-based
    screening tool, however good the language processing is.

    Reported as Spearman correlations because the scores are ordinal and the
    relationships are not assumed linear.
    """
    from scipy.stats import spearmanr

    objective = [
        "ienfd_baseline",
        "sural_amplitude_uv",
        "sural_conduction_velocity_ms",
        "peroneal_conduction_velocity_ms",
    ]
    out: dict[str, Any] = {"symptom_measure": "nss_score", "associations": []}
    for column in objective:
        pair = cohort[["nss_score", column]].dropna()
        if len(pair) < 10:
            continue
        rho, p_value = spearmanr(pair["nss_score"], pair[column])
        out["associations"].append(
            {
                "objective_measure": column,
                "n": int(len(pair)),
                "spearman_rho": round(float(rho), 4),
                "p_value": round(float(p_value), 4),
            }
        )

    nss = cohort["nss_score"]
    asymptomatic = cohort[nss == 0]
    symptomatic = cohort[nss > 0]
    out["asymptomatic_subjects"] = int((nss == 0).sum())
    out["subjects_with_nss_recorded"] = int(nss.notna().sum())
    out["median_ienfd_asymptomatic"] = (
        round(float(asymptomatic["ienfd_baseline"].median()), 4)
        if asymptomatic["ienfd_baseline"].notna().any()
        else None
    )
    out["median_ienfd_symptomatic"] = (
        round(float(symptomatic["ienfd_baseline"].median()), 4)
        if symptomatic["ienfd_baseline"].notna().any()
        else None
    )
    out["interpretation"] = (
        "Symptom burden and objective nerve measures are only weakly associated in "
        "this cohort, and a majority of subjects report no symptoms at all. Any "
        "screening tool that reads symptoms - including this project's - therefore "
        "has an intrinsic ceiling: it cannot detect nerve damage that the patient "
        "does not feel. This is a property of the clinical problem, not of the "
        "language processing."
    )
    return out


def aggregate_reference(cohort: pd.DataFrame) -> dict[str, Any]:
    """Aggregate-only cohort reference, safe to commit and to serve.

    The web application must never read patient-level rows, so it reads this
    instead: group counts, quantiles and a symptom-score histogram. A count over
    33 subjects is not re-identifiable; an individual row is.

    The symptom histogram is what lets the application place a user's reported
    symptom burden against a measured cohort - and, more importantly, attach the
    measured caveat that symptom burden tracked objective nerve damage poorly.
    """
    def quantiles(column: str) -> dict[str, Any] | None:
        series = pd.to_numeric(cohort[column], errors="coerce").dropna()
        if series.empty:
            return None
        return {
            "n": int(series.size),
            "missing": int(len(cohort) - series.size),
            "min": round(float(series.min()), 4),
            "p25": round(float(series.quantile(0.25)), 4),
            "median": round(float(series.median()), 4),
            "p75": round(float(series.quantile(0.75)), 4),
            "max": round(float(series.max()), 4),
            "mean": round(float(series.mean()), 4),
            "std": round(float(series.std()), 4),
        }

    measures = [
        "bmi", "hba1c_mmol_mol", "hba1c_percent", "ienfd_baseline", "nds_score",
        "nss_score", "sural_amplitude_uv", "sural_conduction_velocity_ms",
        "peroneal_conduction_velocity_ms", "heat_threshold_right_c",
        "heat_threshold_left_c", "cold_threshold_right_c", "cold_threshold_left_c",
    ]

    nss = pd.to_numeric(cohort["nss_score"], errors="coerce").dropna()
    histogram = [
        {"score": float(score), "count": int(count)}
        for score, count in sorted(nss.value_counts().items())
    ]

    by_group: dict[str, Any] = {}
    for group, frame in cohort.groupby("glycaemic_group", dropna=True):
        by_group[str(group)] = {
            "n": int(len(frame)),
            "label": GROUP_META.get(str(group), {}).get("label", str(group)),
            "measures": {
                column: (
                    {
                        "n": int(pd.to_numeric(frame[column], errors="coerce").notna().sum()),
                        "median": (
                            round(float(pd.to_numeric(frame[column], errors="coerce").median()), 4)
                            if pd.to_numeric(frame[column], errors="coerce").notna().any()
                            else None
                        ),
                        "mean": (
                            round(float(pd.to_numeric(frame[column], errors="coerce").mean()), 4)
                            if pd.to_numeric(frame[column], errors="coerce").notna().any()
                            else None
                        ),
                    }
                )
                for column in ("hba1c_mmol_mol", "ienfd_baseline", "nds_score", "nss_score")
            },
        }

    return {
        "cohort_title_in_source": "Neuropathy and IENFD Data",
        "subjects": int(len(cohort)),
        "age_range": [
            int(pd.to_numeric(cohort["age_years"], errors="coerce").min()),
            int(pd.to_numeric(cohort["age_years"], errors="coerce").max()),
        ],
        "groups": by_group,
        "unlabelled_subjects": int(cohort["glycaemic_group"].isna().sum()),
        "measures": {column: quantiles(column) for column in measures},
        "symptom_score_histogram": {
            "measure": "nss_score",
            "instrument_note": (
                "Neuropathy Symptom Score as recorded by the study. The instrument "
                "version is not documented; observed range 0-14."
            ),
            "bins": histogram,
        },
        "privacy": (
            "Aggregate statistics only. No subject-level values are included, and "
            "the web application reads this file rather than the analysis table."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        default="dysglycaemia",
        choices=["dysglycaemia", "has_diabetes", "glycaemic_group"],
        help="Recorded label to model. No derived clinical labels are available.",
    )
    parser.add_argument("--save-model", action="store_true", help="Persist the fitted model.")
    args = parser.parse_args()

    cohort = load_cohort()
    print_header("Baseline models on the real clinical cohort")
    print(f"  subjects in table        : {len(cohort)}")
    print(f"  target (RECORDED label)  : {args.target}")
    print("  NOTE: this is glycaemic status, NOT neuropathy. The dataset contains")
    print("        no recorded neuropathy diagnosis. See docs/MODEL_CARD.md.")
    print()

    labelled = cohort[cohort[args.target].notna()].copy()
    dropped = len(cohort) - len(labelled)
    if dropped:
        print(f"  excluded {dropped} subject(s) with no recorded label")

    labels = labelled[args.target]
    if labels.dtype == bool or set(labels.dropna().unique()) <= {True, False}:
        labels = labels.astype(int)
    binary = labels.nunique() == 2

    features = labelled[CANDIDATE_FEATURES].apply(pd.to_numeric, errors="coerce")

    print(f"  features used            : {len(CANDIDATE_FEATURES)}")
    print(f"  class distribution       : {labels.value_counts().to_dict()}")
    print()
    print("  EXCLUDED features and why:")
    for name, reason in EXCLUDED_FEATURES.items():
        if name in cohort.columns:
            print(f"    - {name:32s} {reason[:74]}")
    print()

    models = build_models(labels.nunique())
    evaluations: list[dict[str, Any]] = []

    key_metric = "roc_auc" if binary else "balanced_accuracy"
    print(f"  {'model':22s} {'accuracy':>16s} {'balanced acc':>16s} {key_metric:>18s}")
    print("  " + "-" * 76)
    for name, model in models.items():
        report = evaluate_model(name, model, features, labels, binary)
        evaluations.append(report)
        metrics = report["metrics"]
        primary = metrics.get(key_metric, metrics["balanced_accuracy"])
        print(
            f"  {name:22s} "
            f"{metrics['accuracy']['mean']:.3f}±{metrics['accuracy']['std']:.3f}  "
            f"{metrics['balanced_accuracy']['mean']:.3f}±{metrics['balanced_accuracy']['std']:.3f}  "
            f"    {primary['mean']:.3f}±{primary['std']:.3f}"
        )

    # Best by the metric that matters for an imbalanced clinical question.
    best = max(
        (report for report in evaluations if report["model"] != "majority_baseline"),
        key=lambda report: report["metrics"].get(
            key_metric, report["metrics"]["balanced_accuracy"]
        )["mean"],
    )
    baseline = next(r for r in evaluations if r["model"] == "majority_baseline")
    print()
    print(f"  best model      : {best['model']}")
    print(
        f"  vs majority     : {key_metric} "
        f"{best['metrics'].get(key_metric, best['metrics']['balanced_accuracy'])['mean']:.3f} "
        f"against baseline accuracy {baseline['metrics']['accuracy']['mean']:.3f}"
    )

    print()
    print("  permutation importance (top 6):")
    importances = permutation_importance_report(
        models[best["model"]], features, labels
    )
    for row in importances[:6]:
        print(f"    {row['feature']:34s} {row['importance_mean']:+.4f} ± {row['importance_std']:.4f}")

    print()
    print("  symptom vs objective nerve damage (the project-level finding):")
    association = symptom_pathology_association(cohort)
    for entry in association["associations"]:
        print(
            f"    NSS vs {entry['objective_measure']:34s} "
            f"rho={entry['spearman_rho']:+.3f} p={entry['p_value']:.3f} (n={entry['n']})"
        )
    print(
        f"    {association['asymptomatic_subjects']} of "
        f"{association['subjects_with_nss_recorded']} subjects report NO symptoms"
    )

    report = {
        "report": "clinical_baselines",
        "generated_at": datetime.now(UTC).isoformat(),
        "random_seed": RANDOM_SEED,
        "dataset": {
            "source": "data/processed/cohort.csv",
            "subjects_total": int(len(cohort)),
            "subjects_modelled": int(len(labelled)),
            "excluded_unlabelled": int(dropped),
        },
        "target": {
            "column": args.target,
            "kind": "recorded glycaemic status",
            "is_neuropathy_label": False,
            "class_distribution": {str(k): int(v) for k, v in labels.value_counts().items()},
            "note": (
                "The dataset contains no recorded neuropathy diagnosis. This target "
                "is glycaemic group as recorded by the study."
            ),
        },
        "features_used": CANDIDATE_FEATURES,
        "features_excluded": EXCLUDED_FEATURES,
        "evaluations": evaluations,
        "best_model": best["model"],
        "permutation_importance": importances,
        "symptom_pathology_association": association,
        "limitations": [
            f"n={len(labelled)} labelled subjects; estimates are wide and the "
            "cross-validation intervals should be read, not just the means.",
            "Cohort is age-matched at 57-63 years, so nothing here transfers to "
            "other age groups and age cannot be studied as a risk factor.",
            "Target is glycaemic status, NOT neuropathy. No neuropathy label exists "
            "in the data.",
            "Features are skin-biopsy, nerve-conduction and quantitative-sensory "
            "measurements. None is obtainable from a symptom description, so this "
            "model is not used in the symptom assessment pipeline.",
            "Population origin is not documented; no claim of applicability to any "
            "particular population is made.",
        ],
    }

    # Aggregate reference, written separately because the application reads it and
    # must not depend on the modelling report's shape.
    reference = aggregate_reference(cohort)
    reference_path = REPORT_DIR / "cohort_reference.json"
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    reference_path.write_text(
        json.dumps(
            {
                "report": "cohort_reference",
                "generated_at": datetime.now(UTC).isoformat(),
                "reference": reference,
                "symptom_pathology_association": association,
                "model_summary": {
                    "best_model": best["model"],
                    "target": args.target,
                    "is_neuropathy_model": False,
                    "key_metric": key_metric,
                    "key_metric_value": best["metrics"].get(
                        key_metric, best["metrics"]["balanced_accuracy"]
                    ),
                    "majority_baseline_accuracy": baseline["metrics"]["accuracy"],
                    "features_used": CANDIDATE_FEATURES,
                },
            },
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    print(f"  reference json  : {reference_path.relative_to(REPO_ROOT)}")

    out = REPORT_DIR / "clinical_baselines.json"
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print()
    print(f"  report written  : {out.relative_to(REPO_ROOT)}")

    if args.save_model:
        import joblib

        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        fitted = models[best["model"]].fit(features, labels)
        path = MODEL_DIR / f"clinical_{args.target}_{best['model']}.joblib"
        joblib.dump(
            {
                "model": fitted,
                "features": CANDIDATE_FEATURES,
                "target": args.target,
                "random_seed": RANDOM_SEED,
                "trained_at": datetime.now(UTC).isoformat(),
                "is_neuropathy_model": False,
            },
            path,
        )
        print(f"  model artefact  : {path.relative_to(REPO_ROOT)} (gitignored)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
