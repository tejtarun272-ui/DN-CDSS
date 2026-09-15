#!/usr/bin/env python
"""Robustness evaluation across language, script and input-perturbation slices.

Usage
-----
::

    python ml/scripts/evaluate_robustness.py            # all splits combined
    python ml/scripts/evaluate_robustness.py --split test

Two complementary parts
-----------------------
**Slice analysis.** Concept-level F1 computed per dataset tag (hindi / hinglish /
english / code_mixed / negation / short / long / spelling_variant / out_of_scope
and the rest). This is where the central research question is answered: does the
system degrade when the same content is written in romanised Hindi rather than
Devanagari?

**Perturbation stability.** Each example is re-run under transformations that
should not change the clinical reading, and the extracted concept set is compared
against the unperturbed run:

===========================  =====================================================
perturbation                 what it tests
===========================  =====================================================
``whitespace``               tolerance to irregular spacing
``case``                     tolerance to capitalisation (Latin script only)
``punctuation_removed``      dependence on sentence punctuation
``character_repetition``     tolerance to emphasis spam ("dardddd")
``trailing_noise``           tolerance to an appended irrelevant clause
``devanagari_digits``        Devanagari numerals equivalent to ASCII digits
===========================  =====================================================

Stability is reported as the Jaccard similarity of the concept sets before and
after. A value below 1.0 is a real finding, not a failure of the script, and the
per-perturbation breakdown says which transformation caused it.

Also reported: latency percentiles, and behaviour on inputs that should yield
nothing (out-of-scope text must produce no scored indicator).
"""

from __future__ import annotations

import argparse
import re
import statistics
import time
from collections import defaultdict
from typing import Any, Callable

from _common import GoldExample, load_split, prf, print_header, write_report

_DEVANAGARI_DIGIT_MAP = str.maketrans("0123456789", "०१२३४५६७८९")


def _perturb_whitespace(text: str) -> str:
    return re.sub(r"\s+", "   ", text).strip()


def _perturb_case(text: str) -> str:
    return text.upper()


def _perturb_punctuation(text: str) -> str:
    return re.sub(r"[।॥.,;:!?\-]", " ", text)


def _perturb_repetition(text: str) -> str:
    """Triple the final character of the longest word, mimicking emphasis."""
    words = text.split()
    if not words:
        return text
    longest = max(range(len(words)), key=lambda index: len(words[index]))
    word = words[longest]
    words[longest] = word + word[-1] * 3
    return " ".join(words)


def _perturb_trailing_noise(text: str) -> str:
    return f"{text} धन्यवाद"


def _perturb_devanagari_digits(text: str) -> str:
    return text.translate(_DEVANAGARI_DIGIT_MAP)


PERTURBATIONS: dict[str, Callable[[str], str]] = {
    "whitespace": _perturb_whitespace,
    "case": _perturb_case,
    "punctuation_removed": _perturb_punctuation,
    "character_repetition": _perturb_repetition,
    "trailing_noise": _perturb_trailing_noise,
    "devanagari_digits": _perturb_devanagari_digits,
}


def _concept_set(entities: list[Any]) -> set[str]:
    return {
        entity.concept_key
        for entity in entities
        if entity.concept_key and not entity.is_negated
    }


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left and not right:
        return 1.0
    union = left | right
    return len(left & right) / len(union) if union else 1.0


def evaluate(examples: list[GoldExample]) -> dict[str, Any]:
    from app.core.config import get_settings
    from app.db.session import session_scope
    from app.nlp.extraction import extract_entities
    from app.nlp.normalizer import normalize_text
    from app.nlp.resources import get_linguistic_resources
    from app.nlp.terminology import get_terminology_index

    settings = get_settings()
    resources = get_linguistic_resources()

    by_slice: dict[str, dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    stability: dict[str, list[float]] = defaultdict(list)
    latencies: list[float] = []
    out_of_scope_failures: list[str] = []
    per_example: list[dict[str, Any]] = []

    with session_scope(settings) as session:
        index = get_terminology_index(session, settings)

        def run(text: str) -> tuple[set[str], float]:
            started = time.perf_counter()
            normalized = normalize_text(text, resources.normalization)
            result = extract_entities(normalized, index, resources, settings)
            elapsed = (time.perf_counter() - started) * 1000.0
            return _concept_set(result.entities), elapsed

        for example in examples:
            gold = {
                entity.concept_key
                for entity in example.entities
                if entity.concept_key and not entity.negated
            }
            baseline, elapsed = run(example.text)
            latencies.append(elapsed)

            # ---- slice accounting -------------------------------------
            slices = [f"language:{example.language}"] + [f"tag:{tag}" for tag in example.tags]
            for slice_name in slices:
                by_slice[slice_name]["tp"] += len(gold & baseline)
                by_slice[slice_name]["fp"] += len(baseline - gold)
                by_slice[slice_name]["fn"] += len(gold - baseline)

            # ---- out-of-scope inputs must stay silent -------------------
            if "out_of_scope" in example.tags or "irrelevant" in example.tags:
                if baseline:
                    out_of_scope_failures.append(
                        f"{example.id}: produced {sorted(baseline)}"
                    )

            # ---- perturbation stability --------------------------------
            example_stability: dict[str, float] = {}
            for name, transform in PERTURBATIONS.items():
                # Case perturbation is meaningless for Devanagari, which is unicameral.
                if name == "case" and not re.search(r"[A-Za-z]", example.text):
                    continue
                perturbed, _ = run(transform(example.text))
                score = _jaccard(baseline, perturbed)
                stability[name].append(score)
                example_stability[name] = round(score, 4)

            per_example.append(
                {
                    "id": example.id,
                    "language": example.language,
                    "gold_concepts": sorted(gold),
                    "baseline_concepts": sorted(baseline),
                    "latency_ms": round(elapsed, 2),
                    "stability": example_stability,
                }
            )

    ordered_latencies = sorted(latencies)

    def percentile(fraction: float) -> float:
        if not ordered_latencies:
            return 0.0
        position = min(
            len(ordered_latencies) - 1, int(round(fraction * (len(ordered_latencies) - 1)))
        )
        return round(ordered_latencies[position], 2)

    return {
        "metrics": {
            "slices": {
                name: prf(counts["tp"], counts["fp"], counts["fn"])
                for name, counts in sorted(by_slice.items())
            },
            "perturbation_stability": {
                name: {
                    "mean_jaccard": round(statistics.fmean(scores), 4),
                    "min_jaccard": round(min(scores), 4),
                    "examples_unchanged": sum(1 for score in scores if score == 1.0),
                    "examples": len(scores),
                }
                for name, scores in sorted(stability.items())
            },
            "out_of_scope": {
                "checked": sum(
                    1
                    for example in examples
                    if "out_of_scope" in example.tags or "irrelevant" in example.tags
                ),
                "failures": out_of_scope_failures,
                "clean": not out_of_scope_failures,
            },
            "latency_ms": {
                "count": len(latencies),
                "mean": round(statistics.fmean(latencies), 2) if latencies else 0.0,
                "p50": percentile(0.50),
                "p90": percentile(0.90),
                "p99": percentile(0.99),
                "max": round(max(latencies), 2) if latencies else 0.0,
                "note": "Extraction stage only (no retrieval, no database write).",
            },
        },
        "per_example": per_example,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split",
        default="all",
        choices=["train", "dev", "test", "all"],
        help="Robustness is most informative over all data; default is all.",
    )
    args = parser.parse_args()

    from app.core.logging import configure_logging

    configure_logging()

    print_header(f"Robustness evaluation - split={args.split}")
    if args.split == "all":
        examples = load_split("train") + load_split("dev") + load_split("test")
    else:
        examples = load_split(args.split)
    print(f"  examples: {len(examples)}")
    print(f"  perturbations: {', '.join(PERTURBATIONS)}")

    outcome = evaluate(examples)
    metrics = outcome["metrics"]

    print("-" * 78)
    print("  Concept-level F1 by language:")
    for name, block in metrics["slices"].items():
        if not name.startswith("language:"):
            continue
        print(
            f"    {name.split(':', 1)[1]:<12} P={block['precision']:.3f} "
            f"R={block['recall']:.3f} F1={block['f1']:.3f} support={block['support']}"
        )

    print("  Concept-level F1 by tag (support >= 3):")
    for name, block in metrics["slices"].items():
        if not name.startswith("tag:") or block["support"] < 3:
            continue
        print(
            f"    {name.split(':', 1)[1]:<22} P={block['precision']:.3f} "
            f"R={block['recall']:.3f} F1={block['f1']:.3f} support={block['support']}"
        )

    print("-" * 78)
    print("  Perturbation stability (Jaccard of concept sets vs unperturbed):")
    for name, block in metrics["perturbation_stability"].items():
        print(
            f"    {name:<22} mean={block['mean_jaccard']:.4f} min={block['min_jaccard']:.4f} "
            f"unchanged={block['examples_unchanged']}/{block['examples']}"
        )

    out_of_scope = metrics["out_of_scope"]
    print("-" * 78)
    print(
        f"  Out-of-scope inputs: {out_of_scope['checked']} checked, "
        f"{'clean' if out_of_scope['clean'] else str(len(out_of_scope['failures'])) + ' produced concepts'}"
    )
    for failure in out_of_scope["failures"]:
        print(f"    {failure}")

    latency = metrics["latency_ms"]
    print(
        f"  Extraction latency: p50={latency['p50']}ms p90={latency['p90']}ms "
        f"p99={latency['p99']}ms max={latency['max']}ms"
    )

    path = write_report(
        "robustness_evaluation",
        metrics,
        {
            "split": args.split,
            "example_count": len(examples),
            "perturbations": list(PERTURBATIONS),
            "per_example": outcome["per_example"],
        },
    )
    print("=" * 78)
    print(f"Report written to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
