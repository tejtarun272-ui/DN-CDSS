#!/usr/bin/env python
"""Evaluate the decision engine.

Usage
-----
::

    python ml/scripts/evaluate_decision.py                # test split
    python ml/scripts/evaluate_decision.py --split dev --mode both

Two distinct modes, because they measure different things
---------------------------------------------------------
``gold`` (default)
    Runs the engine on the **gold annotated entities**. This isolates the engine:
    it asks "given a correct clinical reading, does the engine implement the
    documented MNSI item mapping and banding?". Errors here are engine bugs or
    annotation-expectation disagreements, never extraction errors. This is the
    measurement that justifies calling the engine correct.

``pipeline``
    Runs the full pipeline from raw text. This is end-to-end system accuracy, and
    it necessarily compounds extraction error with engine behaviour.

Reporting both separates "is the clinical logic right?" from "is the reading
right?", which is the distinction a reader of the dissertation needs.

Metrics
-------
* indicator-level precision / recall / F1 (which screening items fired);
* band classification accuracy plus a full confusion matrix;
* exact-score agreement and mean absolute score error;
* determinism check: the engine is run twice on identical input and the outputs
  must be byte-identical, which is the property the whole design rests on.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from typing import Any

from _common import GoldExample, load_split, prf, print_header, write_report

#: Band ordering, used to lay out the confusion matrix consistently.
BAND_ORDER = [
    "insufficient_information",
    "limited",
    "moderate",
    "substantial",
    "extensive",
]


def _gold_entities_to_extracted(example: GoldExample) -> list[Any]:
    """Convert gold annotations into the engine's input type.

    The engine consumes ``ExtractedEntity``, so gold labels are wrapped in that
    type with confidence 1.0. This is the only place in the project where an
    entity is constructed by hand, and it exists solely for evaluation.
    """
    from app.nlp.extraction import ExtractedEntity

    entities: list[ExtractedEntity] = []
    for gold in example.entities:
        normalized_value: dict[str, Any] | None = None
        if gold.duration_days is not None:
            normalized_value = {
                "duration_days": gold.duration_days,
                "unit": "day",
                "value": gold.duration_days,
                "approximate": False,
            }
        elif gold.onset:
            normalized_value = {"onset": gold.onset}

        entities.append(
            ExtractedEntity(
                entity_type=gold.entity_type,
                mention_text=gold.mention,
                char_start=gold.char_start,
                char_end=gold.char_end,
                # Gold labels are by definition certain; the engine's confidence
                # floor must not filter them out.
                confidence=1.0,
                extraction_method="gold_annotation",
                concept_key=gold.concept_key,
                concept_label_en=gold.concept_key,
                normalized_value=normalized_value,
                is_negated=gold.negated,
            )
        )
    return entities


def _evaluate_mode(
    examples: list[GoldExample], mode: str
) -> dict[str, Any]:
    from app.core.config import get_settings
    from app.db.session import session_scope
    from app.decision.engine import evaluate as evaluate_ruleset
    from app.nlp.pipeline import load_active_ruleset, run_pipeline

    settings = get_settings()
    indicator_counts = Counter({"tp": 0, "fp": 0, "fn": 0})
    per_indicator: dict[str, Counter[str]] = defaultdict(Counter)
    confusion: dict[str, Counter[str]] = defaultdict(Counter)

    band_correct = 0
    score_exact = 0
    absolute_errors: list[float] = []
    determinism_failures: list[str] = []
    per_example: list[dict[str, Any]] = []

    with session_scope(settings) as session:
        ruleset = load_active_ruleset(session)

        for example in examples:
            if mode == "gold":
                entities = _gold_entities_to_extracted(example)
                outcome = evaluate_ruleset(
                    entities,
                    ruleset.definition,
                    ruleset_key=ruleset.ruleset_key,
                    ruleset_version=ruleset.version,
                )
                # Determinism: identical input must give an identical result.
                repeat = evaluate_ruleset(
                    _gold_entities_to_extracted(example),
                    ruleset.definition,
                    ruleset_key=ruleset.ruleset_key,
                    ruleset_version=ruleset.version,
                )
                first = json.dumps(
                    [item.to_dict() for item in outcome.indicators], sort_keys=True
                )
                second = json.dumps(
                    [item.to_dict() for item in repeat.indicators], sort_keys=True
                )
                if first != second or outcome.indicator_score != repeat.indicator_score:
                    determinism_failures.append(example.id)
            else:
                result = run_pipeline(session, example.text, settings)
                outcome = result.decision

            fired = {
                indicator.key for indicator in outcome.indicators if indicator.fired
            }
            expected = set(example.expected_indicators)

            for key in expected & fired:
                indicator_counts["tp"] += 1
                per_indicator[key]["tp"] += 1
            for key in fired - expected:
                indicator_counts["fp"] += 1
                per_indicator[key]["fp"] += 1
            for key in expected - fired:
                indicator_counts["fn"] += 1
                per_indicator[key]["fn"] += 1

            expected_band = example.expected_band or "insufficient_information"
            confusion[expected_band][outcome.evidence_strength] += 1
            if outcome.evidence_strength == expected_band:
                band_correct += 1

            expected_score = float(
                sum(
                    float(item.get("points", 0))
                    for item in ruleset.definition.get("indicators", [])
                    if str(item.get("key")) in expected
                )
            )
            if abs(outcome.indicator_score - expected_score) < 1e-9:
                score_exact += 1
            absolute_errors.append(abs(outcome.indicator_score - expected_score))

            per_example.append(
                {
                    "id": example.id,
                    "language": example.language,
                    "expected_indicators": sorted(expected),
                    "fired_indicators": sorted(fired),
                    "missed": sorted(expected - fired),
                    "spurious": sorted(fired - expected),
                    "expected_band": expected_band,
                    "actual_band": outcome.evidence_strength,
                    "expected_score": expected_score,
                    "actual_score": outcome.indicator_score,
                    "band_correct": outcome.evidence_strength == expected_band,
                }
            )

    total = len(examples) or 1
    metrics: dict[str, Any] = {
        "mode": mode,
        "indicator_level": prf(
            indicator_counts["tp"], indicator_counts["fp"], indicator_counts["fn"]
        ),
        "per_indicator": {
            key: prf(counts["tp"], counts["fp"], counts["fn"])
            for key, counts in sorted(per_indicator.items())
        },
        "band_accuracy": round(band_correct / total, 4),
        "band_correct": band_correct,
        "band_total": len(examples),
        "confusion_matrix": {
            expected: {
                actual: confusion[expected].get(actual, 0)
                for actual in BAND_ORDER
                if confusion[expected].get(actual, 0) or actual == expected
            }
            for expected in BAND_ORDER
            if expected in confusion
        },
        "score_exact_match": round(score_exact / total, 4),
        "score_mean_absolute_error": round(
            sum(absolute_errors) / len(absolute_errors), 4
        )
        if absolute_errors
        else 0.0,
    }
    if mode == "gold":
        metrics["determinism"] = {
            "checked": len(examples),
            "failures": determinism_failures,
            "deterministic": not determinism_failures,
            "note": (
                "The engine was executed twice per example on identical input; "
                "outputs must be identical."
            ),
        }
    return {"metrics": metrics, "per_example": per_example}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", default="test", choices=["train", "dev", "test"])
    parser.add_argument(
        "--mode",
        default="both",
        choices=["gold", "pipeline", "both"],
        help="gold = engine only; pipeline = end-to-end; both = run each.",
    )
    args = parser.parse_args()

    from app.core.logging import configure_logging

    configure_logging()

    print_header(f"Decision engine evaluation - split={args.split} mode={args.mode}")
    examples = load_split(args.split)
    print(f"  examples: {len(examples)}")

    modes = ["gold", "pipeline"] if args.mode == "both" else [args.mode]
    results: dict[str, Any] = {}

    for mode in modes:
        print("-" * 78)
        print(f"MODE: {mode}")
        outcome = _evaluate_mode(examples, mode)
        metrics = outcome["metrics"]
        results[mode] = outcome

        block = metrics["indicator_level"]
        print(
            f"  indicators   P={block['precision']:.4f} R={block['recall']:.4f} "
            f"F1={block['f1']:.4f}  (tp={block['true_positive']} fp={block['false_positive']} "
            f"fn={block['false_negative']})"
        )
        print(
            f"  band accuracy {metrics['band_accuracy']:.4f} "
            f"({metrics['band_correct']}/{metrics['band_total']})"
        )
        print(
            f"  score exact   {metrics['score_exact_match']:.4f}  "
            f"MAE={metrics['score_mean_absolute_error']:.4f}"
        )
        if "determinism" in metrics:
            det = metrics["determinism"]
            print(
                f"  determinism   {'PASS' if det['deterministic'] else 'FAIL'} "
                f"({det['checked']} examples checked)"
            )
        print("  confusion matrix (rows = expected, columns = produced):")
        for expected, row in metrics["confusion_matrix"].items():
            rendered = ", ".join(f"{actual}={count}" for actual, count in row.items())
            print(f"    {expected:<26} -> {rendered}")

        mismatches = [
            item for item in outcome["per_example"] if not item["band_correct"]
        ]
        if mismatches:
            print(f"  band mismatches ({len(mismatches)}):")
            for item in mismatches:
                print(
                    f"    {item['id']:<8} expected {item['expected_band']}"
                    f"({item['expected_score']:g}) got {item['actual_band']}"
                    f"({item['actual_score']:g})"
                    f" missed={item['missed']} spurious={item['spurious']}"
                )

    primary = "gold" if "gold" in results else modes[0]
    path = write_report(
        "decision_evaluation",
        {
            **results[primary]["metrics"],
            "modes": {mode: results[mode]["metrics"] for mode in results},
        },
        {
            "split": args.split,
            "example_count": len(examples),
            "per_example": {mode: results[mode]["per_example"] for mode in results},
            "dataset_note": (
                "Expected indicators and bands were written from the published MNSI "
                "item specification, independently of engine output."
            ),
        },
    )
    print("=" * 78)
    print(f"Report written to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
