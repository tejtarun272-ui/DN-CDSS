#!/usr/bin/env python
"""Evaluate clinical entity extraction against the gold annotation.

Usage
-----
::

    python ml/scripts/evaluate_ner.py                 # test split
    python ml/scripts/evaluate_ner.py --split dev
    python ml/scripts/evaluate_ner.py --backend token_classification

Matching criteria
-----------------
Two schemes are reported, because they answer different questions:

``strict``
    A prediction counts only if the entity type matches AND the character span is
    identical AND (where the gold has one) the concept key matches. This is the
    demanding measure a NER paper would report.

``relaxed``
    Type and concept must match, and the spans need only overlap. This is closer
    to what matters downstream: the decision engine consumes *concepts*, not
    offsets, so a mention found with slightly different boundaries is still
    clinically correct.

Additionally reported:

* per-entity-type breakdown, so it is visible whether errors concentrate in one
  category;
* per-language breakdown (Hindi / Hinglish / English / code-mixed), which is the
  central research question;
* concept-level set agreement, ignoring spans entirely;
* negation accuracy, evaluated only on entities both gold and system found,
  because a negation label is meaningless for a mention that was missed.

Optional gold entities (annotated but not required, e.g. multi-word phrasings the
lexicon may express differently) are excluded from the recall denominator and
never counted as false positives. That choice is stated in the report.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from typing import Any

from _common import GoldExample, load_split, prf, print_header, write_report


def _spans_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and a_end > b_start


def evaluate(examples: list[GoldExample], backend: str) -> dict[str, Any]:
    from app.core.config import get_settings
    from app.db.session import session_scope
    from app.nlp.extraction import extract_entities
    from app.nlp.normalizer import normalize_text
    from app.nlp.resources import get_linguistic_resources
    from app.nlp.terminology import get_terminology_index

    settings = get_settings()
    if backend:
        # Overriding here (rather than editing .env) keeps a single run
        # self-contained and records the override in the report configuration.
        object.__setattr__(settings, "extraction_backend", backend)
    resources = get_linguistic_resources()

    strict = Counter({"tp": 0, "fp": 0, "fn": 0})
    relaxed = Counter({"tp": 0, "fp": 0, "fn": 0})
    concept_level = Counter({"tp": 0, "fp": 0, "fn": 0})

    by_type: dict[str, Counter[str]] = defaultdict(Counter)
    by_language: dict[str, Counter[str]] = defaultdict(Counter)
    negation_total = 0
    negation_correct = 0
    per_example: list[dict[str, Any]] = []

    with session_scope(settings) as session:
        index = get_terminology_index(session, settings)

        for example in examples:
            normalized = normalize_text(example.text, resources.normalization)
            result = extract_entities(normalized, index, resources, settings)
            predicted = result.entities

            gold_scoreable = [
                entity
                for entity in example.entities
                if not example.exclude_from_ner and not entity.optional
            ]
            gold_all = [] if example.exclude_from_ner else list(example.entities)

            # ---- strict / relaxed span matching --------------------------
            used_predictions: set[int] = set()
            matched_strict = 0
            matched_relaxed = 0

            for gold in gold_scoreable:
                strict_hit = None
                relaxed_hit = None
                for position, prediction in enumerate(predicted):
                    if position in used_predictions:
                        continue
                    if prediction.entity_type != gold.entity_type:
                        continue
                    concept_ok = (
                        gold.concept_key is None or prediction.concept_key == gold.concept_key
                    )
                    if not concept_ok:
                        continue
                    if (
                        prediction.char_start == gold.char_start
                        and prediction.char_end == gold.char_end
                    ):
                        strict_hit = position
                        relaxed_hit = position
                        break
                    if relaxed_hit is None and _spans_overlap(
                        gold.char_start, gold.char_end, prediction.char_start, prediction.char_end
                    ):
                        relaxed_hit = position

                if strict_hit is not None:
                    strict["tp"] += 1
                    matched_strict += 1
                    by_type[gold.entity_type]["tp"] += 1
                    by_language[example.language]["tp"] += 1
                else:
                    strict["fn"] += 1
                    by_type[gold.entity_type]["fn"] += 1
                    by_language[example.language]["fn"] += 1

                if relaxed_hit is not None:
                    relaxed["tp"] += 1
                    matched_relaxed += 1
                    used_predictions.add(relaxed_hit)
                    # Negation is only meaningful for a mention that was found.
                    negation_total += 1
                    if predicted[relaxed_hit].is_negated == gold.negated:
                        negation_correct += 1
                else:
                    relaxed["fn"] += 1

            # Predictions that matched nothing. Predictions overlapping an
            # *optional* gold entity are ignored rather than penalised.
            optional_spans = [
                (entity.char_start, entity.char_end)
                for entity in gold_all
                if entity.optional
            ]
            for position, prediction in enumerate(predicted):
                if position in used_predictions:
                    continue
                if any(
                    _spans_overlap(start, end, prediction.char_start, prediction.char_end)
                    for start, end in optional_spans
                ):
                    continue
                strict["fp"] += 1
                relaxed["fp"] += 1
                by_type[prediction.entity_type]["fp"] += 1
                by_language[example.language]["fp"] += 1

            # ---- concept-set agreement (span-free) -----------------------
            gold_concepts = {
                entity.concept_key
                for entity in gold_all
                if entity.concept_key and not entity.negated
            }
            predicted_concepts = {
                entity.concept_key
                for entity in predicted
                if entity.concept_key and not entity.is_negated
            }
            concept_level["tp"] += len(gold_concepts & predicted_concepts)
            concept_level["fp"] += len(predicted_concepts - gold_concepts)
            concept_level["fn"] += len(gold_concepts - predicted_concepts)

            per_example.append(
                {
                    "id": example.id,
                    "language": example.language,
                    "gold_scoreable": len(gold_scoreable),
                    "predicted": len(predicted),
                    "strict_matched": matched_strict,
                    "relaxed_matched": matched_relaxed,
                    "gold_concepts": sorted(concept for concept in gold_concepts if concept),
                    "predicted_concepts": sorted(
                        concept for concept in predicted_concepts if concept
                    ),
                }
            )

    metrics: dict[str, Any] = {
        "strict": prf(strict["tp"], strict["fp"], strict["fn"]),
        "relaxed": prf(relaxed["tp"], relaxed["fp"], relaxed["fn"]),
        "concept_set": prf(concept_level["tp"], concept_level["fp"], concept_level["fn"]),
        "negation": {
            "evaluated_on": negation_total,
            "correct": negation_correct,
            "accuracy": round(negation_correct / negation_total, 4) if negation_total else 0.0,
            "note": (
                "Evaluated only on gold entities the system also found; a negation "
                "label is undefined for a missed mention."
            ),
        },
        "by_entity_type": {
            entity_type: prf(counts["tp"], counts["fp"], counts["fn"])
            for entity_type, counts in sorted(by_type.items())
        },
        "by_language": {
            language: prf(counts["tp"], counts["fp"], counts["fn"])
            for language, counts in sorted(by_language.items())
        },
        "matching_policy": {
            "strict": "entity type + exact span + concept key",
            "relaxed": "entity type + overlapping span + concept key",
            "optional_gold_entities": "excluded from recall; overlapping predictions not penalised",
        },
    }
    return {"metrics": metrics, "per_example": per_example}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", default="test", choices=["train", "dev", "test"])
    parser.add_argument(
        "--backend",
        default="",
        choices=["", "embedding_similarity", "token_classification", "hybrid"],
        help="Override EXTRACTION_BACKEND for this run.",
    )
    args = parser.parse_args()

    from app.core.logging import configure_logging

    configure_logging()

    print_header(f"NER evaluation - split={args.split} backend={args.backend or 'from config'}")
    examples = load_split(args.split)
    print(f"  examples: {len(examples)}")

    outcome = evaluate(examples, args.backend)
    metrics = outcome["metrics"]

    for scheme in ("strict", "relaxed", "concept_set"):
        block = metrics[scheme]
        print(
            f"  {scheme:<12} P={block['precision']:.4f} R={block['recall']:.4f} "
            f"F1={block['f1']:.4f}  (tp={block['true_positive']} fp={block['false_positive']} "
            f"fn={block['false_negative']})"
        )
    negation = metrics["negation"]
    print(
        f"  negation     accuracy={negation['accuracy']:.4f} "
        f"({negation['correct']}/{negation['evaluated_on']})"
    )

    print("-" * 78)
    print("  by entity type (relaxed-equivalent counts):")
    for entity_type, block in metrics["by_entity_type"].items():
        print(
            f"    {entity_type:<18} P={block['precision']:.3f} R={block['recall']:.3f} "
            f"F1={block['f1']:.3f} support={block['support']}"
        )
    print("  by language:")
    for language, block in metrics["by_language"].items():
        print(
            f"    {language:<18} P={block['precision']:.3f} R={block['recall']:.3f} "
            f"F1={block['f1']:.3f} support={block['support']}"
        )

    path = write_report(
        "ner_evaluation",
        metrics,
        {
            "split": args.split,
            "example_count": len(examples),
            "backend_override": args.backend or None,
            "per_example": outcome["per_example"],
            "dataset_note": (
                "Constructed examples authored for this project; not real clinical data."
            ),
        },
    )
    print("=" * 78)
    print(f"Report written to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
