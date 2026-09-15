#!/usr/bin/env python
"""Reproduce the encoder-selection experiment.

Usage
-----
::

    python ml/scripts/compare_encoders.py
    python ml/scripts/compare_encoders.py --models google/muril-base-cased

Why this script exists
----------------------
The Model Information page states that raw masked-language-model embeddings are too
anisotropic to use for zero-shot concept similarity, and that a contrastively
trained sentence encoder is not. That claim drove the architecture, so it has to be
reproducible rather than asserted.

The experiment: embed a fixed set of Hindi / Hinglish / English clinical terms with
each candidate encoder and measure cosine similarity on pairs whose relationship is
known in advance.

* ``synonym`` pairs should score high (same concept, possibly different script).
* ``unrelated`` pairs should score low (different clinical concepts).

The decisive statistic is the **separation margin**: mean(synonym) minus
mean(unrelated). An encoder with a margin near zero cannot be thresholded, no
matter where the threshold is placed - which is exactly the failure mode that
excluded MuRIL from the zero-shot path.

The script also reports each model's tokenisation of Hindi and Hinglish, which is
the reason MuRIL is still used as the base for supervised fine-tuning.
"""

from __future__ import annotations

import argparse
import statistics
import time
from typing import Any

from _common import print_header, write_report

DEFAULT_MODELS = [
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    "google/muril-base-cased",
]

#: Terms embedded by every model. Kept small and fixed so runs are comparable.
TERMS: list[str] = [
    "जलन",
    "jalan",
    "burning sensation",
    "सुन्नपन",
    "sunnpan",
    "numbness",
    "झनझनाहट",
    "jhanjhanahat",
    "tingling",
    "सिरदर्द",
    "headache",
    "बुखार",
    "fever",
    "पैर",
    "pair",
    "foot",
    "चलने से",
    "walk",
    "रात में",
    "raat mein",
]

#: (left, right, relationship). "synonym" = same clinical concept.
PAIRS: list[tuple[str, str, str]] = [
    # same concept, within script
    ("जलन", "जलन", "synonym"),
    ("सुन्नपन", "सुन्नपन", "synonym"),
    # same concept, Devanagari <-> romanised
    ("जलन", "jalan", "synonym"),
    ("सुन्नपन", "sunnpan", "synonym"),
    ("झनझनाहट", "jhanjhanahat", "synonym"),
    ("पैर", "pair", "synonym"),
    ("रात में", "raat mein", "synonym"),
    # same concept, Devanagari/romanised <-> English
    ("जलन", "burning sensation", "synonym"),
    ("सुन्नपन", "numbness", "synonym"),
    ("झनझनाहट", "tingling", "synonym"),
    ("पैर", "foot", "synonym"),
    # different clinical concepts - must score clearly lower
    ("जलन", "सिरदर्द", "unrelated"),
    ("जलन", "headache", "unrelated"),
    ("सुन्नपन", "बुखार", "unrelated"),
    ("सुन्नपन", "fever", "unrelated"),
    ("जलन", "पैर", "unrelated"),
    ("झनझनाहट", "सिरदर्द", "unrelated"),
    # the specific cross-script confusions that were observed in evaluation
    ("रात में", "raat mein", "synonym"),
    ("चलने से", "walk", "synonym"),
    ("बुखार", "burning sensation", "unrelated"),
]

TOKENIZATION_PROBES = [
    "मेरे पैरों में जलन और सुन्नपन है",
    "mere pair mein burning aur sunnpan hai",
    "raat ko pair bahut jalte hain",
]


def probe_model(name: str) -> dict[str, Any]:
    import torch
    from transformers import AutoModel, AutoTokenizer

    from app.core.config import get_settings
    from app.nlp.encoder import _resolve_device

    settings = get_settings()
    load_kwargs: dict[str, Any] = {}
    if settings.model_cache_dir is not None:
        load_kwargs["cache_dir"] = str(settings.model_cache_dir)

    started = time.perf_counter()
    tokenizer = AutoTokenizer.from_pretrained(name, **load_kwargs)
    model = AutoModel.from_pretrained(name, **load_kwargs)
    load_seconds = time.perf_counter() - started

    device = _resolve_device(settings.model_device)
    model.eval()
    model.to(device)

    encoded = tokenizer(
        TERMS, padding=True, truncation=True, max_length=64, return_tensors="pt"
    )
    encoded = {key: value.to(device) for key, value in encoded.items()}
    inference_started = time.perf_counter()
    with torch.inference_mode():
        output = model(**encoded)
        mask = encoded["attention_mask"].unsqueeze(-1).to(output.last_hidden_state.dtype)
        pooled = (output.last_hidden_state * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1e-9)
        pooled = torch.nn.functional.normalize(pooled, p=2, dim=1)
    inference_ms = (time.perf_counter() - inference_started) * 1000.0

    similarity = (pooled @ pooled.T).to("cpu").tolist()
    position = {term: index for index, term in enumerate(TERMS)}

    measured: list[dict[str, Any]] = []
    synonym_scores: list[float] = []
    unrelated_scores: list[float] = []
    for left, right, relationship in PAIRS:
        score = float(similarity[position[left]][position[right]])
        measured.append(
            {"left": left, "right": right, "relationship": relationship, "cosine": round(score, 4)}
        )
        (synonym_scores if relationship == "synonym" else unrelated_scores).append(score)

    synonym_mean = statistics.fmean(synonym_scores)
    unrelated_mean = statistics.fmean(unrelated_scores)
    overlap = sum(
        1
        for unrelated in unrelated_scores
        if unrelated >= min(synonym_scores)
    )

    return {
        "model": name,
        "architecture": type(model).__name__,
        "num_parameters": sum(parameter.numel() for parameter in model.parameters()),
        "hidden_size": int(getattr(model.config, "hidden_size", 0)),
        "vocab_size": int(getattr(tokenizer, "vocab_size", 0)),
        "device": device,
        "load_seconds": round(load_seconds, 2),
        "inference_ms_for_all_terms": round(inference_ms, 1),
        "pairs": measured,
        "summary": {
            "synonym_mean": round(synonym_mean, 4),
            "synonym_min": round(min(synonym_scores), 4),
            "unrelated_mean": round(unrelated_mean, 4),
            "unrelated_max": round(max(unrelated_scores), 4),
            # The decisive number: a small margin means no threshold can separate
            # related from unrelated terms.
            "separation_margin": round(synonym_mean - unrelated_mean, 4),
            "unrelated_pairs_above_weakest_synonym": overlap,
            "usable_for_zero_shot_similarity": (synonym_mean - unrelated_mean) > 0.15,
        },
        "tokenization": {
            text: tokenizer.tokenize(text) for text in TOKENIZATION_PROBES
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--models",
        nargs="*",
        default=DEFAULT_MODELS,
        help="Hugging Face model ids to compare.",
    )
    args = parser.parse_args()

    from app.core.logging import configure_logging

    configure_logging()
    print_header("Encoder comparison for zero-shot clinical concept similarity")
    print(f"  terms: {len(TERMS)}   pairs: {len(PAIRS)}")

    results: list[dict[str, Any]] = []
    for name in args.models:
        print("-" * 78)
        print(f"MODEL: {name}")
        try:
            result = probe_model(name)
        except Exception as exc:  # noqa: BLE001 - a failed candidate is a result
            print(f"  FAILED: {type(exc).__name__}: {exc}")
            results.append({"model": name, "error": f"{type(exc).__name__}: {exc}"})
            continue
        results.append(result)
        summary = result["summary"]
        print(
            f"  params={result['num_parameters'] / 1e6:.1f}M  dim={result['hidden_size']}  "
            f"vocab={result['vocab_size']}  device={result['device']}"
        )
        print(
            f"  synonym   mean={summary['synonym_mean']:.4f} min={summary['synonym_min']:.4f}"
        )
        print(
            f"  unrelated mean={summary['unrelated_mean']:.4f} max={summary['unrelated_max']:.4f}"
        )
        print(f"  SEPARATION MARGIN = {summary['separation_margin']:+.4f}")
        print(
            f"  unrelated pairs scoring above the weakest synonym: "
            f"{summary['unrelated_pairs_above_weakest_synonym']} of "
            f"{sum(1 for p in PAIRS if p[2] == 'unrelated')}"
        )
        print(
            f"  usable for zero-shot similarity: "
            f"{'YES' if summary['usable_for_zero_shot_similarity'] else 'NO'}"
        )
        print("  tokenisation of Devanagari and romanised Hindi:")
        for text, tokens in result["tokenization"].items():
            print(f"    {text[:44]!r}\n      {tokens[:14]}")

    usable = [
        result["model"]
        for result in results
        if result.get("summary", {}).get("usable_for_zero_shot_similarity")
    ]
    print("=" * 78)
    print("Conclusion")
    print(f"  usable for zero-shot grounding : {usable or 'none of the candidates'}")
    print(
        "  Models with a near-zero separation margin are unusable for similarity "
        "regardless of threshold, but may still be strong bases for supervised "
        "fine-tuning, where the model learns its own decision boundary."
    )

    path = write_report(
        "encoder_comparison",
        {
            "models": results,
            "term_count": len(TERMS),
            "pair_count": len(PAIRS),
            "usable_for_zero_shot": usable,
            "criterion": "separation_margin > 0.15",
        },
    )
    print(f"Report written to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
