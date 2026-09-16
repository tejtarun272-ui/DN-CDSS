# Model pipeline

How a transformer gets from a name in `.env` to a vector serving a request, and
back out again as a provenance record.

## Scope, and what lives elsewhere

This project has four model documents and they do not overlap. If you are looking
for something that is not here, it is in one of the others:

| Question | Document |
|---|---|
| What does each analysis stage *mean*? | `NLP_PIPELINE.md` |
| Which encoder, and what experiment chose it? | `MODEL_STRATEGY.md` |
| Why a sentence encoder rather than raw MuRIL, and how fast is it? | `TRANSFORMER.md` |
| What are this model's identity, licence and prohibited uses? | `MODEL_CARD.md` |
| **How is it configured, loaded, cached, swapped, and how does it fail?** | **this document** |

No measured figures are reproduced here. Numbers live in exactly one place so they
cannot drift.

---

## 1. The lifecycle in one line

```
.env  ->  Settings (lru_cache 1)  ->  ModelRegistry.get_encoder(role)
      ->  TextEncoder (AutoModel + pooling + L2 normalise)
      ->  consumed by grounding / terminology index / retrieval / ingestion
      ->  recorded as a model_versions row + config_fingerprint on every assessment
```

`backend/app/nlp/encoder.py` is the **only** file in the codebase that imports
torch or transformers for embedding, and it imports them inside function bodies, so
merely importing the module does not drag PyTorch in. (`token_classifier.py` also
imports torch, for the supervised head, and borrows `_resolve_device` from here.)

---

## 2. Three roles, sometimes one checkpoint

`ModelRole` is `RETRIEVAL`, `CONCEPT` and `CLINICAL`.

| Role | Used for | Default checkpoint |
|---|---|---|
| `RETRIEVAL` | Embedding knowledge chunks and retrieval queries | `sentence-transformers/LaBSE`, revision pinned |
| `CONCEPT` | Embedding candidate spans and terminology variants | `CONCEPT_MODEL_NAME` if set, else the retrieval model |
| `CLINICAL` | Base model for the supervised token classifier | `google/muril-base-cased` |

`effective_concept_model_name` falls back to the retrieval model when
`CONCEPT_MODEL_NAME` is unset, and that default is doing real work: sharing one
encoder halves the memory and — more importantly — **guarantees that candidate
spans and knowledge chunks live in the same vector space**. Two encoders would make
their cosines incomparable.

One subtlety in `ModelRegistry._spec`: the pinned `RETRIEVAL_MODEL_REVISION` is
applied to the concept role **only when the concept model is the retrieval model**.
Pinning a SHA from one checkpoint onto a different one would be wrong, so it is
dropped.

---

## 3. Configuration

Env mapping is implicit: a setting's env var is its UPPER_SNAKE name.
`protected_namespaces=()` is set deliberately, because `model_` is reserved in
pydantic v2 and these settings legitimately start with `MODEL_`.

**Runtime**

| Setting | Default | Note |
|---|---|---|
| `MODEL_CACHE_DIR` | unset | Unset means the shared `~/.cache/huggingface`, so weights already on the machine are reused |
| `MODEL_DEVICE` | `auto` | `auto` \| `cpu` \| `mps` \| `cuda` |
| `MODEL_LOAD_ON_STARTUP` | `false` | Lazy by default |
| `MODEL_BATCH_SIZE` | `16` | Affects speed and memory, not results |
| `MODEL_OFFLINE` | `false` | Sets `local_files_only=True` |

**Checkpoints**

| Setting | Default |
|---|---|
| `RETRIEVAL_MODEL_NAME` | `sentence-transformers/LaBSE` |
| `RETRIEVAL_MODEL_REVISION` | `836121a0533e5664b21c7aacc5d22951f2b8b25b` |
| `RETRIEVAL_MODEL_POOLING` | `mean` |
| `RETRIEVAL_MODEL_MAX_LENGTH` | `256` |
| `CONCEPT_MODEL_NAME` | unset |
| `CLINICAL_MODEL_NAME` | `google/muril-base-cased` |
| `CLINICAL_MODEL_LOCAL_PATH` | unset |

The revision is pinned so that an upstream re-upload cannot silently change
embeddings underneath vectors already stored in the database. Refresh it
deliberately, then re-embed.

**Validators that affect boot**

- Every path setting is resolved against the repository root, so the same `.env`
  works from any working directory and inside Docker.
- `KEY=` with an empty value means *unset*, not *empty string*, for the revision
  and concept-model fields.
- `EXTRACTION_WEIGHT_EMBEDDING + EXTRACTION_WEIGHT_ORTHOGRAPHIC` must sum to 1.0 or
  the process refuses to start — otherwise grounding scores would no longer be
  comparable to `EXTRACTION_MIN_SIMILARITY`.

---

## 4. Loading: lazy, keyed, locked

`ModelRegistry` is a process-wide singleton (`get_model_registry()`), holding
`dict[str, TextEncoder]` behind an `RLock`. The cache key is:

```
f"{name}@{revision or 'default'}|{max_length}|{pooling}"
```

Keyed by **checkpoint identity, not by role**. That is the mechanism by which
`CONCEPT` and `RETRIEVAL` share one loaded model in the default configuration.

`get_encoder` does a lock-free hit check first, then double-checked locking, so two
concurrent first requests cannot race into two copies of a 471M-parameter model.

Weights come from the HuggingFace cache. `cache_dir` is passed only when
`MODEL_CACHE_DIR` is set; `local_files_only` only when `MODEL_OFFLINE` is true.

**There is no local-path setting for the sentence encoders.** `CLINICAL_MODEL_LOCAL_PATH`
is exclusively the fine-tuned token-classification checkpoint. To run an encoder
from local weights, point `RETRIEVAL_MODEL_NAME` at a directory (transformers
accepts a path) or combine `MODEL_CACHE_DIR` with `MODEL_OFFLINE=true`.

### Device selection probes rather than trusts

`_resolve_device` does not simply ask `torch.backends.mps.is_available()`. For
`auto` it attempts a real allocation (`torch.zeros(1, device="mps")`) inside a
try/except, because some builds report availability and then raise on first use —
which would break every request instead of one probe. Order is mps, then cuda, then
cpu. An explicitly requested accelerator that is unavailable logs a warning and
falls back rather than failing.

### Inference

`TextEncoder.encode` batches, runs under `torch.inference_mode()`, pools, then
L2-normalises so cosine similarity is a plain dot product.

`inference_mode` is stronger than `no_grad`: it also skips version-counter
bookkeeping. Pooling is hand-written — `mean` averages over non-padding tokens
using the attention mask, and the masking matters, because unmasked padding drags
short texts toward a common vector.

### Warm-up

`warmup(roles)` loads each role and runs `encode(["warmup"])`. A failure is logged
as a warning, never raised, so a missing model cannot prevent the process from
starting; the API then reports the model as unavailable. Called from the lifespan
only when `MODEL_LOAD_ON_STARTUP=true`.

---

## 5. The two extraction backends

`EXTRACTION_BACKEND` accepts `embedding_similarity` (default),
`token_classification`, or `hybrid`.

Selection in `extract_entities` is two independent membership tests, not an
if/else, which is what makes `hybrid` a union rather than a special case. In hybrid
mode entities are deduplicated on `(entity_type, char_start, char_end)` with the
embedding backend added first, so it wins ties.

| | `embedding_similarity` | `token_classification` |
|---|---|---|
| Needs training data | no | yes |
| Needs | the concept encoder + an embedded terminology index | a checkpoint from `ml/scripts/train_ner.py` |
| Finds | concepts present in the terminology | learned span boundaries, can generalise past the lexicon |
| Confidence is | a weighted embedding + orthographic score | mean softmax probability over the span's tokens |

**A coupling worth knowing:** the concept encoder is loaded *unconditionally*,
before either branch, because the extraction result reports the subword preview and
model name from it. So `EXTRACTION_BACKEND=token_classification` still requires the
sentence encoder to load, and a failure there is still a 503.

### The supervised backend degrades honestly

Two different failures, two different behaviours, and the distinction is
deliberate:

- **Checkpoint not configured, or the directory does not exist** →
  `get_token_classifier` returns `None` and the extraction returns *no entities plus
  an explanatory note* naming `ml/scripts/train_ner.py`. The note propagates to the
  API response and to `/model/info`. No exception. It never falls back to guessing.
- **Checkpoint present but the load fails** (corrupt files, wrong architecture,
  OOM) → `ModelUnavailableError`, surfaced as 503.

`token_classifier_status()` computes availability from disk *without* attempting a
load, so `/model/info` can state why the backend is unavailable even when nothing
has tried to use it yet.

---

## 6. What is embedded, and when

| Vector | Encoder | Computed | Stored |
|---|---|---|---|
| Knowledge chunk | `RETRIEVAL` | At ingestion | `knowledge_chunks.embedding` |
| Terminology variant | `CONCEPT` | At ingestion | `terminology_variants.embedding` |
| Candidate span | `CONCEPT` | Per request | never |
| Retrieval query | `RETRIEVAL` | Per request | never |

Chunks are embedded as `f"{title}\n{content}"` — the title carries topical signal a
mid-document passage lacks on its own.

Embeddings are stored as raw `float32` bytes in a `LargeBinary` column alongside
`embedding_model` and `embedding_dim`, not in a vendor vector type. That keeps the
schema portable (PostgreSQL for real runs, SQLite for the test suite) and makes the
embedding model an explicit part of the provenance chain. `pgvector` is the
documented scale-out path. There is no fixed dimension in the schema — dimension is
data, recorded per row.

### One cache self-heals, the other refuses to

This asymmetry is the single most important operational fact in this document.

- **Terminology** (`build_terminology_index`) accepts a stored vector only when
  `embedding_model` matches the current concept model. Anything missing or foreign
  is **re-embedded on the fly** at index build. Terminology survives an encoder
  swap unaided.
- **Knowledge chunks** (`build_vector_index`) compare stored `embedding_model`
  against `RETRIEVAL_MODEL_NAME` and raise `ConfigurationError` if *any* row
  differs, with the hint `python scripts/init_knowledge.py --reembed`. Retrieval is
  dead until you re-embed.

The strict behaviour is the right one for the corpus: silently mixing vector spaces
would produce plausible-looking but meaningless evidence rankings.

Two sharp edges in the same function: the check compares model **names**, not
dimensions, so two genuinely different checkpoints sharing a name would slip
through; and a per-row dimension mismatch is silently `continue`d, so a partially
corrupt corpus quietly shrinks the index rather than complaining.

---

## 7. Provenance: tying a result to the code that produced it

Three artefacts, together sufficient to reproduce a stored result.

**`config_fingerprint`** — `Settings.resource_fingerprint()` serialises 25
result-affecting settings with `sort_keys=True` and takes the first 16 hex
characters of SHA-256. It covers the model names and revisions, pooling, the
extraction backend and its thresholds and weights, the negation window, chunking,
the vector store backend and the retrieval parameters. Secrets are excluded by
construction. `MODEL_DEVICE` and `MODEL_BATCH_SIZE` are also excluded, correctly:
they change speed, not results.

**`model_versions` row** — upserted per unique
`(role, model_name, revision, config_fingerprint)`. So changing a threshold mints a
new row, and two assessments with different extraction settings are never
attributed to the same "model version". The row records architecture, parameter
count, embedding dimension, max sequence length, device and whether the weights
were fine-tuned.

**The `assessments` row** carries `model_version_id`, `ruleset_id`,
`extraction_backend`, `corpus_version`, `terminology_version`, `config_fingerprint`
and `app_version`. `ProvenanceOut` is rebuilt entirely from those stored columns —
nothing is recomputed, which is what keeps a GET byte-identical to its POST.

`tests/test_reproducibility.py` asserts the property this is all for: the same input
under the same fingerprint produces the same output.

### Known gaps in this chain

Recorded because a reproducibility claim is only worth what its exceptions are:

1. **Three result-affecting settings are absent from the fingerprint:**
   `EXTRACTION_SKELETON_WEIGHT`, `EXTRACTION_SKELETON_MIN_CHARS` and
   `EXTRACTION_TOP_CONCEPTS_PER_SPAN`. Changing any of them changes extraction
   output *without* changing the fingerprint or minting a new `model_versions` row,
   so two differently-configured assessments could claim the same provenance. The
   first two are also missing from `public_config()`, so `/model/info` does not
   show them either.
2. **Only the `CONCEPT` role is ever recorded** in `model_versions`, despite the
   column comment listing all three. The retrieval encoder's identity reaches a
   stored assessment only indirectly, through the fingerprint.
3. **`provider` on the row is taken from `CLINICAL_MODEL_PROVIDER`** even though the
   row describes the concept encoder.
4. The `config.py` module docstring refers to a reproducibility manifest in
   `app.core.versioning`. **No such module exists**; the fingerprint lives in
   `config.py` itself.

None of these break a result. All four would mislead someone auditing one.

---

## 8. Failure modes

| Failure | Behaviour | Code |
|---|---|---|
| Download fails, no network, or `MODEL_OFFLINE=true` with a cold cache | `ModelUnavailableError` with a hint naming `scripts/download_models.py`; recorded in `registry.load_errors()` and shown by `/model/info` and `/health` | `model_unavailable` 503 |
| Weights corrupt, bad revision, OOM at load | Same handler — any load failure is one outcome | `model_unavailable` 503 |
| OOM or any fault *during* inference | The whole batch loop is wrapped; surfaced as 503, explicitly not a 500. Knobs: `MODEL_BATCH_SIZE`, `MODEL_DEVICE=cpu` | `model_unavailable` 503 |
| Chunk embeddings from another model | `ConfigurationError` naming `--reembed`; one stale row fails the whole index build | `configuration_error` 500 |
| Per-row dimension mismatch | Row silently skipped; if every row skips, the index is empty | `knowledge_base_unavailable` 503 |
| Nothing embedded at all | Guard at the top of `build_vector_index` | `knowledge_base_unavailable` 503 |
| Terminology variant from another model | Re-embedded on the fly | none |
| `VECTOR_STORE_BACKEND=faiss` without faiss installed | `ConfigurationError` with the install command | `configuration_error` 500 |
| Supervised checkpoint absent | Zero entities plus an explanatory note | none |

A load failure is **not** negatively cached: the next request retries. Good for
recovering from a transient network fault without a restart; it also means a
genuinely broken configuration pays the failed-load cost on every request.

First-request latency is the expected cost of lazy loading. A cold process pays
download, load, first-kernel compile, terminology index build and vector index
build on the first assessment. Mitigations: pre-download the weights, or set
`MODEL_LOAD_ON_STARTUP=true`.

---

## 9. Swapping an encoder

All five steps are required. Step 3 is the one people skip.

1. **Edit `.env`.** `RETRIEVAL_MODEL_NAME`, and normally `RETRIEVAL_MODEL_REVISION`
   pinned to a SHA. Leave `CONCEPT_MODEL_NAME` unset to keep grounding and
   retrieval in one vector space.
2. **`python scripts/download_models.py`** — fetches the retrieval model, the
   concept model if it differs, and with `--all` the clinical base. `--check`
   reports cache state without downloading.
3. **`python scripts/init_knowledge.py --reembed`** — *mandatory*. Chunk vectors do
   not self-heal; retrieval raises `ConfigurationError` until they are rebuilt. The
   flag also clears terminology vectors so they are recomputed in one batched pass.
   There is no separate "embed the corpus" script: embedding is part of ingestion.
4. **Re-calibrate the threshold.** `python ml/scripts/calibrate_threshold.py`, then
   update `EXTRACTION_MIN_SIMILARITY`. Cosine scales are encoder-specific — the
   value moved from 0.62 to 0.84 when the default changed from MiniLM to LaBSE, so
   carrying the old number across would have been badly wrong in both directions.
   `ml/scripts/compare_encoders.py` regenerates the per-language separation margins.
5. **Restart the API.** `get_settings()` is `lru_cache(maxsize=1)`; the process will
   not re-read `.env`. The model-keyed caches would rebuild on their own, but the
   settings object will not.

The new fingerprint mints a new `model_versions` row on the next assessment.
Existing assessments keep pointing at their old row, so historical results stay
attributable to the configuration that actually produced them.

To swap the **supervised head** instead: train with `ml/scripts/train_ner.py`, set
`CLINICAL_MODEL_LOCAL_PATH`, and set `EXTRACTION_BACKEND` to
`token_classification` or `hybrid`. That path is part of the fingerprint.

---

## 10. Where to read next

- `NLP_PIPELINE.md` — the analysis stages the encoder feeds
- `MODEL_STRATEGY.md` — which encoder, and the experiment that chose it
- `TRANSFORMER.md` — measured latency and resource requirements
- `MODEL_CARD.md` — identity, licence, intended and prohibited use
- `RESEARCH_EVALUATION.md` — how to measure the effect of a change
- `DATA_FLOW.md` — where the vectors go once produced
