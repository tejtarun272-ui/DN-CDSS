#!/usr/bin/env python
"""Evaluate knowledge retrieval.

Usage
-----
::

    python ml/scripts/evaluate_retrieval.py
    python ml/scripts/evaluate_retrieval.py --split dev --k 6

Where the relevance judgements come from
----------------------------------------
There is no human relevance annotation for this corpus, and inventing one would be
worse than having none. Instead relevance is derived from a declaration that
already exists for an independent reason: each knowledge document lists the
terminology concepts it is about (``related_concepts`` in the corpus YAML, written
when the document was authored and cited).

A retrieved document counts as relevant for an example when it declares at least
one concept that the gold annotation marks as present (and not negated) in that
example's text. This is a *distant supervision* signal, not a human judgement, and
the report says so. It is still meaningful: it measures whether retrieval surfaces
documents about the concepts actually present, which is precisely what the
decision-support step needs.

Metrics
-------
* precision@k, recall@k, F1@k over documents;
* mean reciprocal rank of the first relevant document;
* nDCG@k with binary gains;
* the share of examples with at least one relevant hit;
* score distribution, and how often the corpus returned nothing above threshold.
"""

from __future__ import annotations

import argparse
import math
from typing import Any

from _common import GoldExample, load_split, print_header, write_report


def _relevant_doc_keys(
    example: GoldExample, doc_concepts: dict[str, set[str]]
) -> set[str]:
    """Documents whose declared concepts intersect the example's gold concepts."""
    gold_concepts = {
        entity.concept_key
        for entity in example.entities
        if entity.concept_key and not entity.negated
    }
    if not gold_concepts:
        return set()
    return {
        doc_key
        for doc_key, concepts in doc_concepts.items()
        if concepts & gold_concepts
    }


def evaluate(examples: list[GoldExample], top_k: int) -> dict[str, Any]:
    from sqlalchemy import select

    from app.core.config import get_settings
    from app.db.models import KnowledgeDocument
    from app.db.session import session_scope
    from app.knowledge.retriever import build_queries, retrieve
    from app.nlp.extraction import extract_entities
    from app.nlp.normalizer import normalize_text
    from app.nlp.resources import get_linguistic_resources
    from app.nlp.terminology import get_terminology_index

    settings = get_settings()
    resources = get_linguistic_resources()

    precisions: list[float] = []
    recalls: list[float] = []
    reciprocal_ranks: list[float] = []
    ndcgs: list[float] = []
    hit_count = 0
    empty_result_count = 0
    scored_examples = 0
    all_scores: list[float] = []
    per_example: list[dict[str, Any]] = []

    with session_scope(settings) as session:
        doc_concepts: dict[str, set[str]] = {
            document.doc_key: set(
                (document.extra_metadata or {}).get("related_concepts", [])
            )
            for document in session.execute(
                select(KnowledgeDocument).where(KnowledgeDocument.is_active.is_(True))
            ).scalars()
        }
        index = get_terminology_index(session, settings)

        for example in examples:
            relevant = _relevant_doc_keys(example, doc_concepts)

            # Queries are built from the *predicted* concepts, matching production
            # behaviour: evaluating retrieval on gold concepts would measure a
            # component the running system never sees.
            normalized = normalize_text(example.text, resources.normalization)
            extraction = extract_entities(normalized, index, resources, settings)
            concept_labels: list[tuple[str, str]] = []
            for entity in extraction.entities:
                if entity.concept_key and entity.concept_label_en and not entity.is_negated:
                    pair = (entity.concept_key, entity.concept_label_en)
                    if pair not in concept_labels:
                        concept_labels.append(pair)

            queries = build_queries(concept_labels, normalized.text)
            outcome = retrieve(session, queries, settings)

            retrieved_docs: list[str] = []
            for evidence in outcome.evidence[:top_k]:
                if evidence.chunk.doc_key not in retrieved_docs:
                    retrieved_docs.append(evidence.chunk.doc_key)
            all_scores.extend(evidence.score for evidence in outcome.evidence)
            if not outcome.evidence:
                empty_result_count += 1

            if not relevant:
                # No gold concepts, so no relevance judgement is possible. Recorded
                # but excluded from the averages rather than scored as zero.
                per_example.append(
                    {
                        "id": example.id,
                        "scored": False,
                        "reason": "no gold concepts, no relevance judgement possible",
                        "retrieved": retrieved_docs,
                    }
                )
                continue

            scored_examples += 1
            hits = [doc_key in relevant for doc_key in retrieved_docs]
            true_positive = sum(hits)
            precision = true_positive / len(retrieved_docs) if retrieved_docs else 0.0
            recall = true_positive / len(relevant)
            precisions.append(precision)
            recalls.append(recall)
            if true_positive:
                hit_count += 1
                reciprocal_ranks.append(1.0 / (hits.index(True) + 1))
            else:
                reciprocal_ranks.append(0.0)

            dcg = sum(
                1.0 / math.log2(position + 2)
                for position, is_hit in enumerate(hits)
                if is_hit
            )
            ideal = sum(
                1.0 / math.log2(position + 2)
                for position in range(min(len(relevant), len(retrieved_docs) or top_k))
            )
            ndcgs.append(dcg / ideal if ideal else 0.0)

            per_example.append(
                {
                    "id": example.id,
                    "scored": True,
                    "relevant_docs": sorted(relevant),
                    "retrieved": retrieved_docs,
                    "hits": true_positive,
                    "precision": round(precision, 4),
                    "recall": round(recall, 4),
                }
            )

    def mean(values: list[float]) -> float:
        return round(sum(values) / len(values), 4) if values else 0.0

    precision_at_k = mean(precisions)
    recall_at_k = mean(recalls)
    f1 = (
        round(2 * precision_at_k * recall_at_k / (precision_at_k + recall_at_k), 4)
        if (precision_at_k + recall_at_k) > 0
        else 0.0
    )

    return {
        "metrics": {
            "k": top_k,
            "scored_examples": scored_examples,
            "unscored_examples": len(examples) - scored_examples,
            "precision_at_k": precision_at_k,
            "recall_at_k": recall_at_k,
            "f1_at_k": f1,
            "mean_reciprocal_rank": mean(reciprocal_ranks),
            "ndcg_at_k": mean(ndcgs),
            "hit_rate": round(hit_count / scored_examples, 4) if scored_examples else 0.0,
            "examples_with_no_results": empty_result_count,
            "similarity_distribution": {
                "count": len(all_scores),
                "min": round(min(all_scores), 4) if all_scores else 0.0,
                "mean": mean(all_scores),
                "max": round(max(all_scores), 4) if all_scores else 0.0,
            },
            "relevance_judgement": (
                "Distant supervision: a document is relevant to an example when its "
                "declared related_concepts intersect the example's gold concepts. "
                "Not a human relevance annotation."
            ),
        },
        "per_example": per_example,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", default="test", choices=["train", "dev", "test"])
    parser.add_argument("--k", type=int, default=0, help="Override top-k (default: config).")
    args = parser.parse_args()

    from app.core.config import get_settings
    from app.core.logging import configure_logging

    configure_logging()
    settings = get_settings()
    top_k = args.k or settings.retrieval_top_k

    print_header(f"Retrieval evaluation - split={args.split} k={top_k}")
    examples = load_split(args.split)
    print(f"  examples: {len(examples)}")

    outcome = evaluate(examples, top_k)
    metrics = outcome["metrics"]

    print(f"  scored           : {metrics['scored_examples']} (unscored {metrics['unscored_examples']})")
    print(f"  precision@{top_k}      : {metrics['precision_at_k']:.4f}")
    print(f"  recall@{top_k}         : {metrics['recall_at_k']:.4f}")
    print(f"  F1@{top_k}             : {metrics['f1_at_k']:.4f}")
    print(f"  MRR              : {metrics['mean_reciprocal_rank']:.4f}")
    print(f"  nDCG@{top_k}           : {metrics['ndcg_at_k']:.4f}")
    print(f"  hit rate         : {metrics['hit_rate']:.4f}")
    print(f"  empty results    : {metrics['examples_with_no_results']}")
    distribution = metrics["similarity_distribution"]
    print(
        f"  similarity       : min={distribution['min']:.3f} "
        f"mean={distribution['mean']:.3f} max={distribution['max']:.3f} "
        f"(n={distribution['count']})"
    )
    print(f"  judgement        : {metrics['relevance_judgement']}")

    path = write_report(
        "retrieval_evaluation",
        metrics,
        {
            "split": args.split,
            "example_count": len(examples),
            "per_example": outcome["per_example"],
        },
    )
    print("=" * 78)
    print(f"Report written to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
