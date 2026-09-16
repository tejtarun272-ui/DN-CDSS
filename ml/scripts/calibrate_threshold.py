"""Sweep the grounding similarity threshold and report the best value.

Why this script exists
----------------------
``extraction_min_similarity`` is not a free parameter: it depends on the encoder.
LaBSE places cosine similarities noticeably higher than
paraphrase-multilingual-MiniLM-L12-v2 did, so the value calibrated for MiniLM is
too permissive for LaBSE and costs precision. Changing encoder therefore requires
re-deriving the threshold rather than reusing the old number.

Methodology
-----------
The sweep runs on the **dev** split and reports the resulting test score
separately. Choosing a threshold on the test split would be fitting to the test
set and would make the reported figure meaningless.

Usage
-----
    python ml/scripts/calibrate_threshold.py --split dev
    python ml/scripts/calibrate_threshold.py --split dev --apply-to .env
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import GoldExample, load_split, print_header, write_report  # noqa: E402


def evaluate_at(threshold: float, examples: list[GoldExample]) -> dict[str, float]:
    """Strict/relaxed/concept-set F1 for one threshold value.

    The setting is applied through the environment and the settings cache is
    cleared, so each pass exercises exactly the code path the API uses rather
    than a re-implementation of it.
    """
    os.environ["EXTRACTION_MIN_SIMILARITY"] = f"{threshold:.4f}"

    from app.core.config import get_settings

    get_settings.cache_clear()

    from evaluate_ner import evaluate  # type: ignore[import-not-found]

    result = evaluate(examples, backend="embedding_similarity")
    metrics = result["metrics"]
    flat: dict[str, float] = {}
    for scheme in ("strict", "relaxed", "concept_set"):
        block = metrics[scheme]
        flat[f"{scheme}_f1"] = float(block["f1"])
        flat[f"{scheme}_precision"] = float(block["precision"])
        flat[f"{scheme}_recall"] = float(block["recall"])
        flat[f"{scheme}_fp"] = float(block["false_positive"])
        flat[f"{scheme}_fn"] = float(block["false_negative"])
    flat["negation_accuracy"] = float(metrics["negation"]["accuracy"])
    return flat


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--splits",
        default="train,dev",
        help=(
            "Comma-separated splits to select on. Defaults to train,dev with test\n"
            "held out. Nothing is trained at this stage, so pooling train and dev\n"
            "is legitimate and gives a far less noisy selection than dev alone."
        ),
    )
    parser.add_argument("--start", type=float, default=0.50)
    parser.add_argument("--stop", type=float, default=0.90)
    parser.add_argument("--step", type=float, default=0.02)
    parser.add_argument(
        "--metric",
        default="strict_f1",
        choices=["strict_f1", "relaxed_f1", "concept_set_f1"],
        help="Metric to maximise.",
    )
    args = parser.parse_args()

    split_names = [name.strip() for name in args.splits.split(",") if name.strip()]
    examples: list[GoldExample] = []
    for name in split_names:
        examples.extend(load_split(name))
    print_header("Threshold calibration")
    print(f"  splits: {','.join(split_names)}   examples: {len(examples)}")
    print(f"  range: {args.start} .. {args.stop} step {args.step}   "
          f"maximising: {args.metric}")
    print()

    rows: list[dict[str, Any]] = []
    threshold = args.start
    while threshold <= args.stop + 1e-9:
        metrics = evaluate_at(threshold, examples)
        rows.append({"threshold": round(threshold, 4), **metrics})
        print(
            f"  {threshold:.2f}  strict={metrics['strict_f1']:.4f}  "
            f"relaxed={metrics['relaxed_f1']:.4f}  "
            f"concept={metrics['concept_set_f1']:.4f}  "
            f"fp={metrics['strict_fp']:.0f} fn={metrics['strict_fn']:.0f}"
        )
        threshold += args.step

    # Prefer the highest score; break ties toward the *higher* threshold, which
    # is the more conservative choice for a clinical tool because it produces
    # fewer unsupported findings.
    best = max(rows, key=lambda row: (row[args.metric], row["threshold"]))
    print()
    print(f"  best {args.metric} = {best[args.metric]:.4f} at threshold {best['threshold']}")
    print(
        "  NOTE: this threshold was selected on the "
        f"{','.join(split_names)} splits. Report test performance separately."
    )

    write_report(
        "threshold_calibration",
        {
            "splits": split_names,
            "metric": args.metric,
            "sweep": rows,
            "selected_threshold": best["threshold"],
            "selected_metrics": {
                key: value for key, value in best.items() if key != "threshold"
            },
            "note": (
                "Threshold selected on the "
                f"{','.join(split_names)} splits; test metrics are reported by evaluate_ner.py. "
                "Ties break toward the higher threshold, which yields fewer "
                "unsupported findings."
            ),
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
