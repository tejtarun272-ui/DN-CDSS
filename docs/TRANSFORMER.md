# The transformer component

## 1. What is used, and where

| Role | Checkpoint (default) | Used for | Loaded when |
|---|---|---|---|
| `retrieval` | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | embedding knowledge chunks and retrieval queries | first analysis, or at startup if `MODEL_LOAD_ON_STARTUP=true` |
| `concept` | same as above (configurable separately) | embedding candidate spans and terminology variants | shared instance with `retrieval` |
| `clinical` | `google/muril-base-cased` | base for supervised BIO fine-tuning | **only** if the supervised backend is enabled |

All configurable: `RETRIEVAL_MODEL_NAME`, `CONCEPT_MODEL_NAME`,
`CLINICAL_MODEL_NAME`, plus per-role `_REVISION` for pinning. Nothing in the code
hardcodes a model name.

Because the concept and retrieval roles resolve to the same checkpoint by default,
the registry deduplicates them and the default configuration holds **one** model in
memory — and never downloads MuRIL at all unless you ask for it.

## 2. Model selection: the experiment that decided the architecture

Reproduce with:

```bash
python ml/scripts/compare_encoders.py
```

The method: embed a fixed set of Hindi / Hinglish / English clinical terms with each
candidate, then measure cosine similarity on pairs whose relationship is known in
advance — `synonym` (same clinical concept, possibly different script) versus
`unrelated` (different concepts). The decisive statistic is the **separation
margin**: `mean(synonym) − mean(unrelated)`.

### Result

| | MiniLM (sentence encoder) | MuRIL (masked LM) |
|---|---|---|
| Parameters | 117.7 M | 237.6 M |
| Hidden size | 384 | 768 |
| mean cosine, synonym pairs | 0.6856 | 0.9942 |
| mean cosine, unrelated pairs | 0.4155 | 0.9939 |
| **separation margin** | **+0.2701** | **+0.0003** |
| usable for zero-shot similarity | **yes** | **no** |

MuRIL places *everything* at ~0.994 cosine. `जलन` (burning) versus `सिरदर्द`
(headache) scores 0.998 — indistinguishable from a true synonym pair. This is the
well-documented **anisotropy / representation degeneration** problem in raw
masked-language-model embeddings: the learned vectors occupy a narrow cone, so
cosine similarity carries almost no discriminative information.

The practical consequence is absolute: **no threshold can work**. There is no value
of `EXTRACTION_MIN_SIMILARITY` that separates 0.9942 from 0.9939.

### But MuRIL's tokenizer is clearly better for this data

The same script prints tokenisations:

```
MuRIL   'मेरे पैरों में जलन और सुन्नपन है'
        ['मेरे', 'पैरों', 'में', 'जलन', 'और', 'सुन्न', '##पन', 'है']
        'raat ko pair bahut jalte hain'
        ['raat', 'ko', 'pair', 'bahut', 'jal', '##te', 'hain']

MiniLM  'मेरे पैरों में जलन और सुन्नपन है'
        ['▁मेरे', '▁पैर', 'ों', '▁में', '▁जल', 'न', '▁और', '▁सुन्न', 'पन', '▁है']
        'raat ko pair bahut jalte hain'
        ['▁ra', 'at', '▁ko', '▁pair', '▁bahut', '▁ja', 'lte', '▁hain']
```

MuRIL keeps `जलन`, `पैरों`, `raat`, `pair`, `bahut` as whole words; MiniLM
fragments them (`▁ra` + `at`). MuRIL is pretrained on Devanagari **and romanised**
Indic text, which is exactly this project's input distribution.

### The resulting split of responsibilities

- **Zero-shot grounding and retrieval → MiniLM.** Needs a metric space where cosine
  means something. Contrastive training provides it.
- **Supervised token classification → MuRIL.** Needs a good tokenizer and good
  contextual representations, and learns its own decision boundary, so anisotropy is
  irrelevant.

This is not a compromise; it matches each model to the property it actually has.
It is also a genuine, reproducible finding worth reporting in the dissertation.

## 3. The cross-script consequence

The same anisotropy issue reappears *across scripts*, where the orthographic channel
contributes nothing by construction. From the same experiment:

- genuine synonym `numbness` / `सुन्नपन` → **0.82**
- unrelated `walk` / `चलने से` → **0.93**
- unrelated `रहती` / `raat mein` → **0.84**

The false pairs score *higher* than the true one. Cross-script span matching is
therefore disabled by default (`EXTRACTION_ALLOW_CROSS_SCRIPT_MATCH=false`), which
measurably improved all three data splits. See [`NLP_PIPELINE.md`](NLP_PIPELINE.md).

## 4. Lifecycle and performance

`backend/app/nlp/encoder.py` is the only module that imports `torch`.

**Load once.** `ModelRegistry` keys instances by
`(checkpoint, revision, max_length, pooling)` behind a re-checked `RLock`, so
concurrent first requests cannot race into two copies of the weights.

**Lazy by role.** Nothing loads at import time. `MODEL_LOAD_ON_STARTUP=true` warms
the encoder during the FastAPI lifespan with one dummy forward pass — which matters
on Apple Silicon, where the first `mps` kernel compilation costs seconds that would
otherwise land on a user's first request.

**No gradients.** All inference is inside `torch.inference_mode()`, which is
stronger than `no_grad()`: it also skips version-counter bookkeeping.

**Device selection.** `MODEL_DEVICE=auto` prefers `mps`, then `cuda`, then CPU — and
*probes* `mps` with a real allocation before committing, because some builds report
availability then raise on first use.

### Measured latency (Apple M-series, `mps`, 118M encoder)

| | |
|---|---|
| First analysis after start (includes kernel compilation) | 5–10 s |
| Subsequent analysis, extraction stage p50 | **17 ms** |
| p90 / p99 | 33 ms / 137 ms |
| Full request end-to-end (typical) | 100–400 ms |

From `ml/reports/robustness_evaluation.json`.

### Resource requirements

| | |
|---|---|
| Model download (default config) | ~470 MB |
| Additional if the supervised backend is enabled | ~950 MB (MuRIL) |
| Process RSS with one encoder loaded | ~1.2 GB |
| Minimum practical RAM | 4 GB |

## 5. Failure handling

A missing download, a bad revision or an offline machine raises
`ModelUnavailableError`, which the API converts to **HTTP 503** with the remediation
command — never a 500 with a traceback. The frontend maps the `model_unavailable`
code to a message plus `python scripts/download_models.py`.

Inference failures are wrapped the same way, so a transient CUDA/MPS error degrades
the request rather than the process.

## 6. The supervised backend

`EXTRACTION_BACKEND=token_classification` (or `hybrid`) uses a fine-tuned BIO tagger.

```bash
python ml/scripts/train_ner.py
# then in .env:
#   CLINICAL_MODEL_LOCAL_PATH=./ml/artifacts/ner-clinical
#   EXTRACTION_BACKEND=token_classification
```

**Honest unavailability.** With no checkpoint configured, this backend returns *no
entities plus an explanatory note*. It never falls back to guessing, and
`GET /api/model/info` reports `available: false` with the training command. The
Model Information page shows this verbatim.

`DURATION` and `ONSET` are deliberately excluded from the tag set: the deterministic
parser recovers the *value* as well as the span, which a tagger cannot.

**Expect overfitting.** The seed dataset is 73 author-constructed examples. The
purpose of this path is to make the comparison real and runnable —
`ml/scripts/evaluate_ner.py --backend token_classification` measures it on identical
inputs — not to ship a validated clinical NER model.

## 7. Is this "really" a transformer system?

Worth answering directly, because it is a likely viva question.

- A multilingual transformer encoder runs a forward pass on **every** request, over
  candidate spans generated from the user's own text. (471M parameters since the
  LaBSE switch; the latency table above was measured on the earlier 118M encoder.)
- The subword tokens it produced are stored per assessment and displayed in the UI,
  so the tokenisation is inspectable evidence.
- Retrieval is dense: knowledge chunks are transformer embeddings, and search is
  cosine similarity in that space.
- Extraction generalises beyond string matching — it is what allows
  `sunnpan` / `sunnapan` / `soonapaan` to reach the same concept.
- A second, larger transformer (MuRIL) is fine-tunable through a provided script.

What the transformer deliberately does **not** do is decide the clinical outcome.
That is the deterministic engine's job, by design: a language model must not be
free to invent a risk level. See [`DECISION_SUPPORT.md`](DECISION_SUPPORT.md).

---

# Update: encoder change

The grounding and retrieval encoder is now **`sentence-transformers/LaBSE`**, pinned
to revision `836121a0533e5664b21c7aacc5d22951f2b8b25b`, Apache-2.0.

It replaced `paraphrase-multilingual-MiniLM-L12-v2` because that model has
**negative** per-language separation margins for Telugu, Kannada and Malayalam —
unrelated terms scoring higher than synonyms, which no threshold can fix.

The finding worth carrying forward: MiniLM tokenises all six scripts with **zero
`<unk>` tokens**, so a tokeniser-coverage check passes while the embeddings are
unaligned. Its distillation corpus included Hindi, Gujarati and Marathi and excluded
the four Dravidian languages. **Tokeniser coverage does not imply semantic coverage** —
the same class of error as the earlier MuRIL finding, where excellent Hindi
tokenisation coexisted with anisotropic embeddings at ≈0.998 cosine.

Practical consequences: 471M parameters instead of 118M, 768 dimensions instead of
384 (full re-embed required), and `extraction_min_similarity` recalibrated from 0.62
to 0.84 because LaBSE places cosines higher.

MuRIL remains configured as `CLINICAL_MODEL_NAME` for the supervised
token-classification path, where the model learns its own decision boundary and
anisotropy is not disqualifying.

Full measurements, candidate comparison, tokeniser fertility and the Hindi impact
assessment: `docs/MODEL_STRATEGY.md`.
