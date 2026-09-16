# Model Strategy

Which transformer, why, and what was measured to decide. The short version: the
encoder was changed because the previous one is **unusable for Telugu, Kannada,
Malayalam and Tamil**, and that was established by measurement rather than
inferred from a model card.

## Configured models

| Role | Model | Params | Dim | Licence | Config key |
|---|---|---|---|---|---|
| Grounding + retrieval | `sentence-transformers/LaBSE` | 471 M | 768 | Apache-2.0 | `RETRIEVAL_MODEL_NAME` |
| Token classification (optional path) | `google/muril-base-cased` | 238 M | 768 | Apache-2.0 | `CLINICAL_MODEL_NAME` |

LaBSE revision is pinned to `836121a0533e5664b21c7aacc5d22951f2b8b25b`. Pinning
matters here: an upstream re-upload would change embeddings underneath the vectors
already stored in the database, silently degrading retrieval with no error.

- **Model**: LaBSE, *Language-agnostic BERT Sentence Embedding*
- **Source**: [sentence-transformers/LaBSE](https://huggingface.co/sentence-transformers/LaBSE)
- **Paper**: Feng et al., [Language-agnostic BERT Sentence Embedding](https://aclanthology.org/2022.acl-long.62/), ACL 2022 ([arXiv:2007.01852](https://arxiv.org/abs/2007.01852))
- **Declared languages**: 109, including all six required here
- **Task as used**: sentence/phrase embedding for similarity. No fine-tuning.

*Content above was rephrased for compliance with licensing restrictions.*

## The measurement that decided it

The decisive statistic is the **separation margin**: mean cosine of synonym pairs
minus mean cosine of unrelated pairs, computed **per language**. Below roughly
0.15 no similarity threshold can separate the two classes.

Reproduce with `python ml/scripts/compare_encoders.py`
→ `ml/reports/encoder_comparison.json`.

| Model | hi | te | kn | ml | ta | worst |
|---|---|---|---|---|---|---|
| paraphrase-multilingual-MiniLM-L12-v2 *(previous default)* | +0.3241 | **−0.0486** | **−0.1380** | **−0.1654** | +0.0662 | **−0.1654** |
| intfloat/multilingual-e5-base | +0.0591 | +0.0168 | +0.0167 | +0.0480 | +0.0342 | +0.0167 |
| l3cube-pune/indic-sentence-similarity-sbert | +0.3160 | +0.1953 | +0.2381 | +0.4245 | +0.3150 | +0.1953 |
| l3cube-pune/indic-sentence-bert-nli | +0.2863 | +0.0819 | +0.1645 | +0.3275 | +0.2100 | +0.0819 |
| **sentence-transformers/LaBSE** *(selected)* | +0.2677 | +0.2584 | +0.2692 | +0.2705 | +0.2381 | **+0.2381** |

A **negative** margin means unrelated terms score *higher* than synonyms — worse
than chance, and unfixable by tuning. Three of the four Dravidian languages were
in that state under the previous default.

### The finding worth understanding

MiniLM tokenises all six scripts with **zero `<unk>` tokens**. Its tokeniser is
fine. Its *embeddings* are not aligned for Dravidian languages, because those
languages were absent from the parallel corpus it was distilled on. Hindi, Gujarati
and Marathi were included; Telugu, Kannada, Malayalam and Tamil were not.

The practical lesson: **tokeniser coverage does not imply semantic coverage.**
Checking for `<unk>` tokens would have produced a false pass. This is the same
class of error as the earlier MuRIL finding, where excellent Hindi tokenisation
coexisted with anisotropic embeddings (all pairs ≈ 0.998 cosine) that made
similarity meaningless.

LaBSE avoids it for a structural reason: it is trained with a translation-ranking
objective over parallel sentences, which is *precisely* the "same concept across
languages" alignment the canonical-concept layer depends on.

### Why the pooled margin is not the criterion

LaBSE's pooled margin across the legacy Hindi/Hinglish pair set is only +0.0840 —
lower than MiniLM's +0.2701 — because LaBSE is anisotropic on very short romanised
Latin tokens. Judging by that number rates MiniLM the winner and is actively
misleading. The selection criterion is therefore `min(per_language_margin)`,
because one configured threshold serves every language and the system is only as
good as its weakest one.

### Tokeniser fertility (subwords per whitespace word)

| Language | MiniLM | LaBSE | `<unk>` |
|---|---|---|---|
| Hindi | 1.55 | 1.27 | 0 |
| Telugu | 1.89 | 1.89 | 0 |
| Kannada | 2.00 | 1.78 | 0 |
| Malayalam | 1.80 | 2.20 | 0 |
| Tamil | 2.12 | 2.12 | 0 |
| Code-mixed | 1.43 | 1.29 | 0 |

Both are acceptable. Malayalam is the most fragmented under LaBSE (2.20), which is
consistent with it being the language needing the most morphological help.

### The agglutination check

Dravidian languages suffix case markers onto nouns, so the form in the text differs
from the terminology variant by a suffix rather than a separate word. Margin of
inflected-vs-base similarity over base-vs-different-concept:

| Language | MiniLM | LaBSE |
|---|---|---|
| Hindi | +0.4836 | +0.2971 |
| Telugu | +0.1202 | +0.3811 |
| Kannada | +0.1053 | +0.3710 |
| Malayalam | **−0.0153** | +0.2360 |
| Tamil | +0.2081 | +0.3425 |

LaBSE bridges inflected → base semantically in every language. That is why
morphological suffix stripping is a *secondary* channel here rather than a
prerequisite (see `docs/REGIONAL_LANGUAGE_NLP.md`).

## Downstream consequences of the switch

Changing encoder is not a config-only edit:

1. **Re-embedding required.** 768 dimensions instead of 384. Run
   `python scripts/init_knowledge.py --reembed`.
2. **Threshold recalibration required.** LaBSE places cosines higher, so the
   MiniLM-era `extraction_min_similarity=0.62` was too permissive. Re-derived to
   **0.84** by `ml/scripts/calibrate_threshold.py` on pooled train+dev (60
   examples, test held out): strict F1 peaks at 0.9270 with false positives
   falling 17 → 9 while false negatives hold at 11, then recall degrades sharply
   beyond 0.84.
3. **Memory cost.** 471 M parameters versus 118 M.

Selecting on `dev` alone (13 examples) was tried first and was misleading — strict
F1 was flat across the entire 0.50–0.90 range there. Pooling train+dev produced a
genuine curve with a clear maximum.

## Honest statement of Hindi impact

Hindi is the primary research language named in the project title, so a regression
there would matter. Measured on all 73 labelled examples (nothing is trained at
this stage, so pooling splits is legitimate for a zero-shot comparison):

| Encoder | best strict F1 | best relaxed F1 | false negatives |
|---|---|---|---|
| MiniLM | 0.8929 | 0.9186 | 21–25 |
| LaBSE | **0.9213** | **0.9368** | **15–17** |

LaBSE is better on Hindi/Hinglish too, with materially better recall. On the
15-example **test** split alone LaBSE at 0.84 scores strict F1 0.8986 against the
committed MiniLM baseline of 0.9444 — but that difference is 3 entities out of 37,
and the same split ranks the thresholds in the opposite order to the 60-example
selection set. **With 15 test examples, differences of two or three entities are
not meaningful**, and the pooled comparison is the one to read.

## What is *not* claimed

- Not "the transformer understands all six languages perfectly". It has a usable
  separation margin in each, measured on a small validated term set.
- Not fine-tuned. Grounding is zero-shot similarity against terminology variants.
- Not evaluated for per-language clinical accuracy. That needs a
  clinician-annotated corpus per language, which does not exist for this project.
  See `docs/MULTILINGUAL_EVALUATION.md` and `docs/LIMITATIONS.md`.

## Model lifecycle

Loaded once per process into a thread-safe registry (`app/nlp/encoder.py`),
reused across requests, run under `torch.inference_mode()`. Terminology and
knowledge embeddings are computed at ingest and stored in Postgres, so a request
embeds only the candidate spans from that one input.

If a model cannot be loaded, `/api/health` reports the component as unavailable and
assessment returns an error status. There is no example-result fallback: a fake
result is worse than an honest failure in a clinical tool.

## Reproducing every number here

```bash
python ml/scripts/compare_encoders.py          # per-language margins, fertility
python ml/scripts/calibrate_threshold.py --splits train,dev --metric strict_f1
python ml/scripts/evaluate_ner.py --split test
python ml/scripts/evaluate_cross_language.py   # cross-language agreement
```
