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
    "sentence-transformers/LaBSE",
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    "google/muril-base-cased",
]

#: Supervisor-validated surface forms per concept per language. These are the only
#: regional-language terms used anywhere in the evaluation - nothing here is
#: translated by a model, which is what makes the per-language margins meaningful
#: rather than circular.
CONCEPT_FORMS: dict[str, dict[str, str]] = {
    "burning": {
        "english": "burning",
        "hindi": "जलन",
        "telugu": "మంట",
        "kannada": "ಉರಿ",
        "malayalam": "കത്തുന്ന പോലെ",
        "tamil": "எரிச்சல்",
    },
    "numbness": {
        "english": "numbness",
        "hindi": "सुन्नपन",
        "telugu": "తిమ్మిరి",
        "kannada": "ಮರಗಟ್ಟುವಿಕೆ",
        "malayalam": "മരവിപ്പ്",
        "tamil": "உணര്‍വിന്‍മൈ",
    },
    "feet": {
        "english": "feet",
        "hindi": "पैर",
        "telugu": "కాళ్లు",
        "kannada": "ಕಾಲುಗಳು",
        "malayalam": "കാലുകൾ",
        "tamil": "கால்கள்",
    },
}
# Correct the Malayalam/Tamil numbness forms to the validated spellings.
CONCEPT_FORMS["numbness"]["tamil"] = "உணர்வின்மை"


def per_language_pairs() -> list[tuple[str, str, str, str]]:
    """(left, right, relationship, language) covering each Indic language.

    Synonyms cross into English for the same concept, which is the canonical
    alignment the grounding stage depends on. Unrelated pairs contrast different
    concepts *within* the same language, which is the discrimination it depends on.
    Measuring both is what distinguishes "the tokeniser handles this script" from
    "the embeddings mean anything in this language".
    """
    pairs: list[tuple[str, str, str, str]] = []
    languages = ("hindi", "telugu", "kannada", "malayalam", "tamil")
    for language in languages:
        for concept, forms in CONCEPT_FORMS.items():
            pairs.append((forms[language], forms["english"], "synonym", language))
        pairs.append(
            (CONCEPT_FORMS["burning"][language], CONCEPT_FORMS["numbness"][language],
             "unrelated", language)
        )
        pairs.append(
            (CONCEPT_FORMS["burning"][language], CONCEPT_FORMS["feet"]["english"],
             "unrelated", language)
        )
        pairs.append(
            (CONCEPT_FORMS["numbness"][language], CONCEPT_FORMS["feet"]["english"],
             "unrelated", language)
        )
    return pairs

#: Terms embedded by every model. Kept small and fixed so runs are comparable.
TERMS: list[str] = [
    # Dravidian and Hindi forms are appended below from CONCEPT_FORMS, so the
    # two never drift apart.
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

# Append every supervisor-validated form, de-duplicated, so per-language pairs can
# be scored from the same embedding pass.
for _forms in CONCEPT_FORMS.values():
    for _form in _forms.values():
        if _form not in TERMS:
            TERMS.append(_form)

TOKENIZATION_PROBES = [
    "मेरे पैरों में जलन और सुन्नपन है",
    "mere pair mein burning aur sunnpan hai",
    "raat ko pair bahut jalte hain",
    # One supervisor-validated sentence per Dravidian language, so tokeniser
    # fertility can be compared across scripts. A tokeniser that shreds Telugu
    # into many fragments per word cannot support the language regardless of what
    # the model card claims.
    "గత మూడు నెలలుగా నా కాళ్లలో మంట మరియు తిమ్మిరి ఉంది.",
    "ಕಳೆದ ಮೂರು ತಿಂಗಳಿಂದ ನನ್ನ ಕಾಲುಗಳಲ್ಲಿ ಉರಿ ಮತ್ತು ಮರಗಟ್ಟುವಿಕೆ ಇದೆ.",
    "കഴിഞ്ഞ മൂന്ന് മാസമായി എന്റെ കാലുകളിൽ കത്തുന്ന പോലെ വേദനയും മരവിപ്പും അനുഭവപ്പെടുന്നു.",
    "கடந்த மூன்று மாதங்களாக என் கால்களில் எரிச்சலும் உணர்வின்மையும் உள்ளது.",
    "நா feet ல burning மற்றும் numbness இருக்கு",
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

    # Per-language margins: the decisive per-language number. A model can have a
    # healthy overall margin while being unusable in one language, which is
    # exactly what the previous default encoder turned out to be.
    per_language: dict[str, dict[str, list[float]]] = {}
    for left, right, relationship, language in per_language_pairs():
        score = float(similarity[position[left]][position[right]])
        per_language.setdefault(language, {}).setdefault(relationship, []).append(score)
    per_language_margin: dict[str, float] = {}
    for language, buckets in per_language.items():
        synonyms = buckets.get("synonym") or []
        unrelateds = buckets.get("unrelated") or []
        if synonyms and unrelateds:
            per_language_margin[language] = round(
                statistics.fmean(synonyms) - statistics.fmean(unrelateds), 4
            )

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
            "per_language_margin": per_language_margin,
            "worst_language_margin": (
                min(per_language_margin.values()) if per_language_margin else None
            ),
            "worst_language": (
                min(per_language_margin, key=per_language_margin.get)
                if per_language_margin
                else None
            ),
            "unrelated_pairs_above_weakest_synonym": overlap,
            # The headline verdict is the WORST per-language margin, not the
            # pooled one. A multilingual system applies a single configured
            # threshold across every supported language, so it is only as good as
            # its weakest language. Judging by the pooled margin is actively
            # misleading here: it rates the old MiniLM encoder "usable" on the
            # strength of Hindi while its Telugu, Kannada and Malayalam margins are
            # negative, meaning unrelated terms outscore synonyms.
            "usable_for_zero_shot_similarity": (
                min(per_language_margin.values()) > 0.15
                if per_language_margin
                else (synonym_mean - unrelated_mean) > 0.15
            ),
            "pooled_margin_note": (
                "separation_margin pools the legacy Hindi/Hinglish pair set, which "
                "includes short romanised terms. It is retained for comparability "
                "with earlier runs but is NOT the selection criterion."
            ),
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
        margins = summary.get("per_language_margin") or {}
        if margins:
            print("  per-language margin (usable above about +0.15):")
            for language in ("hindi", "telugu", "kannada", "malayalam", "tamil"):
                if language in margins:
                    value = margins[language]
                    verdict = "usable" if value > 0.15 else "TOO WEAK"
                    print(f"    {language:10s} {value:+.4f}  {verdict}")
        print(
            f"  unrelated pairs scoring above the weakest synonym: "
            f"{summary['unrelated_pairs_above_weakest_synonym']} of "
            f"{sum(1 for p in PAIRS if p[2] == 'unrelated')}"
        )
        print(
            f"  usable across ALL supported languages: "
            f"{'YES' if summary['usable_for_zero_shot_similarity'] else 'NO'}"
            + (
                f"  (worst: {summary['worst_language']} "
                f"{summary['worst_language_margin']:+.4f})"
                if summary.get("worst_language")
                else ""
            )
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
    print(f"  usable in EVERY supported language : {usable or 'none of the candidates'}")
    print(
        "  Models with a near-zero separation margin are unusable for similarity "
        "regardless of threshold, but may still be strong bases for supervised "
        "fine-tuning, where the model learns its own decision boundary."
    )

    # Hoist the configured model's per-language margins to the top level, so
    # /api/languages can report measured coverage without needing to know how the
    # candidate list was ordered on the run that produced the report.
    from app.core.config import get_settings

    configured = get_settings().retrieval_model_name
    selected = next(
        (entry for entry in results if entry.get("model") == configured), None
    )
    path = write_report(
        "encoder_comparison",
        {
            "models": results,
            "term_count": len(TERMS),
            "pair_count": len(PAIRS),
            "per_language_pair_count": len(per_language_pairs()),
            "usable_for_zero_shot": usable,
            "criterion": (
                "min(per_language_margin) > 0.15 - the weakest supported language "
                "decides, because one configured threshold serves all of them"
            ),
            "configured_model": configured,
            "per_language_margin": (
                (selected.get("summary") or {}).get("per_language_margin") or {}
                if selected
                else {}
            ),
            "per_language_note": (
                "Margin = mean(synonym cosine) - mean(unrelated cosine), measured "
                "per language on supervisor-validated terms only. Synonym pairs "
                "cross into English for the same concept; unrelated pairs contrast "
                "different concepts within the same language. A negative margin "
                "means unrelated terms score higher than synonyms, so no threshold "
                "can separate them."
            ),
        },
    )
    print(f"Report written to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
