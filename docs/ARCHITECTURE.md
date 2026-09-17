# Architecture

## 1. The one idea that shapes everything

**Clinical knowledge is data, not code.**

Every symptom name, every Hindi/Hinglish spelling, every scoring threshold, every
citation and every piece of recommendation wording lives in versioned files under
`knowledge/`, is ingested into PostgreSQL, and is referenced by stable keys. The
Python that consumes it is a *generic evaluator*.

Concretely, `backend/app/decision/engine.py` contains no symptom names, no
thresholds and no clinical judgement. Search it for the word "burning" and you will
find nothing. It knows how to sum points, test a small fixed vocabulary of
predicates and pick the highest-priority matching rule. What those rules *are*
comes from `knowledge/rules/decision_rules.yaml`.

Why this matters for a research project:

- **Methodology changes are data changes.** Bump the ruleset `version`, edit the
  YAML, re-run one command. Old assessments keep a foreign key to the ruleset row
  they actually used, so historical results stay interpretable.
- **The clinical content is auditable by a non-programmer.** A supervisor or
  clinician can read `knowledge/rules/decision_rules.yaml` and check the mapping
  against the published instrument without reading Python.
- **The engine is testable in isolation.** `evaluate(entities, ruleset)` is a pure
  function, so the clinical logic is exhaustively unit-tested without a database,
  a model or HTTP. See `backend/tests/test_decision_engine.py`.

## 2. Component map

```
┌──────────────────────────────────────────────────────────────────────┐
│ frontend/  React 19 + Vite + Tailwind v4                             │
│  11 pages. Holds no clinical logic and no thresholds; renders what   │
│  API returns. Reads app name, disclaimer and input limits from        │
│  GET /api/meta so the backend stays the single source of truth.       │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ HTTP/JSON  (CORS-restricted)
┌───────────────────────────────▼──────────────────────────────────────┐
│ backend/app/api/routes/       thin handlers: validate → delegate     │
├──────────────────────────────────────────────────────────────────────┤
│ backend/app/services/         orchestration + persistence            │
├──────────────────────────────────────────────────────────────────────┤
│ backend/app/nlp/pipeline.py   stage sequencing + timing              │
│   ├── normalizer.py           offset-preserving normalisation, langid │
│   ├── encoder.py              THE ONLY module that touches PyTorch    │
│   ├── terminology.py          in-memory concept index (2 channels)    │
│   ├── extraction.py           candidates → grounding → resolution     │
│   ├── negation.py             NegEx adapted for Hindi word order      │
│   └── temporal.py             compositional duration parser           │
├──────────────────────────────────────────────────────────────────────┤
│ backend/app/knowledge/        loader (YAML→DB) + vector retriever    │
├──────────────────────────────────────────────────────────────────────┤
│ backend/app/decision/engine.py   generic declarative rule evaluator  │
├──────────────────────────────────────────────────────────────────────┤
│ backend/app/explain/builder.py   trace from observed artefacts        │
├──────────────────────────────────────────────────────────────────────┤
│ backend/app/db/               SQLAlchemy 2.0, dialect-neutral types  │
└───────────────────────────────┬──────────────────────────────────────┘
                                │
                      ┌─────────▼─────────┐   ┌──────────────────────┐
                      │ PostgreSQL 17     │   │ knowledge/*.yaml     │
                      │ 14 tables         │◄──┤ source of truth for  │
                      │ assessments +     │   │ all clinical content │
                      │ knowledge + terms │   └──────────────────────┘
                      └───────────────────┘
```

## 3. Request flow

`POST /api/assessment` with `{"text": "..."}`:

| # | Stage | Module | Output |
|---|---|---|---|
| 1 | Validate length | `pipeline.validate_input` | rejects before any model work |
| 2 | Normalise | `normalizer.normalize_text` | text + **offset map** back to the original |
| 3 | Identify language | `normalizer.identify_language` | class + script ratios + stated reason |
| 4 | Word-tokenise | `normalizer.tokenize` | tokens with offsets |
| 5 | Parse temporal | `temporal.extract_durations` | duration in days; ranges masked from step 6 |
| 6 | Generate candidates | `extraction.generate_candidates` | filtered word n-grams (1..6) |
| 7 | **Transformer inference** | `encoder.TextEncoder.encode` | L2-normalised span embeddings |
| 8 | Ground to concepts | `extraction.ground_candidates` | scored (span, concept) pairs |
| 9 | Resolve overlaps | `extraction.resolve_matches` | one entity per concept and region |
| 10 | Apply negation | `negation.analyse_negation` | negated / hedged flags |
| 11 | Aggregate | `pipeline.summarise` | symptoms, risk factors |
| 12 | Retrieve knowledge | `retriever.retrieve` | multi-query + RRF fusion, with citations |
| 13 | Decide | `decision.engine.evaluate` | indicator score, band, recommendation |
| 14 | Explain | `explain.builder` | ordered trace of computed values |
| 15 | Persist | `services.assessment_service` | 8 tables written in one transaction |
| 16 | Read back | `services.assessment_service.to_response` | the response |

Step 16 is deliberate: the endpoint **re-reads from the database** and serialises
those rows rather than the in-memory result. It costs one query and buys two
things — the response proves persistence worked, and `POST` and `GET` cannot drift
apart because there is one mapping function. `test_stored_assessment_round_trips_identically`
asserts byte equality.

## 4. Decisions, and what was rejected

### Grounding: fused similarity, not a single channel

Two signals are combined:

```
score = (w_emb · cosine + w_orth · trigram_dice) × variant_weight × length_factor × alignment
```

- **Embedding cosine** generalises to phrasings absent from the lexicon.
- **Character-trigram Dice** on phonetically folded text absorbs Hinglish spelling
  variation, where the encoder alone is unreliable.

Each covers the other's failure mode. Every component is stored in
`assessment_entities.score_components`, so any confidence shown in the UI can be
broken down. The extra factors (`length_factor`, `alignment`, and a cross-script
policy) were each added in response to a measured false positive — the story is in
[`NLP_PIPELINE.md`](NLP_PIPELINE.md).

*Rejected:* pure embedding similarity. It produced a specific, repeatable class of
false positive: short spans matching long variants because a shared token dominates
the phrase embedding (`"pair"` → `barefoot_walking` via `"nange pair"`).

*Rejected:* pure string matching. It cannot generalise, and the brief explicitly
rules it out as the primary mechanism.

### Retrieval: multi-query with rank fusion

One query per detected concept (using the concept's clean label) plus one for the
whole input, fused with Reciprocal Rank Fusion (`sum 1/(60+rank)`).

*Rejected:* embedding the whole description into one vector. A description
mentioning burning, numbness and a duration averages into a vector that matches
nothing well.

RRF is used because it needs only ranks, not calibrated scores — and cosine values
from queries of different lengths are not comparable.

### Vector store: exact NumPy search by default

At 36 chunks, one `(queries × dim) @ (dim × chunks)` matrix product is faster than
building an approximate index, and returns *exact* neighbours. A FAISS backend is
implemented and selectable via `VECTOR_STORE_BACKEND=faiss` for benchmarking.

*Rejected:* pgvector. It would add a PostgreSQL extension dependency for no
measurable benefit at this scale.

### Embeddings as `float32` bytes in `LargeBinary`

Portable across PostgreSQL and SQLite, which lets the test suite run with no
database server while continuously proving the ORM layer stays dialect-neutral.
Each row records `embedding_model`, and the retriever **refuses** to build an index
from vectors produced by a different model — mixing vector spaces is the most
dangerous silent failure a similarity system has.

### Identity, kept away from the clinical record

There was originally no user concept at all, on the reasoning that an unused `users`
table would be dead schema and would invite storing personal data the research
design does not need.

Sign-in was later required, so identity tables exist. The reasoning above was
preserved where it counts: `assessments` gained **no `user_id`**, so signing in
decides who may use the application and not whose symptoms these are. Assessments
remain pseudonymous either way, and the feature is off by default. See
[`AUTHENTICATION.md`](AUTHENTICATION.md) and [`SECURITY.md`](SECURITY.md).

### Model lifecycle: lazy, per-role, deduplicated

`ModelRegistry` keys loaded encoders by `(checkpoint, revision, max_length,
pooling)` behind a re-checked lock. Roles sharing a checkpoint share one instance,
so the default configuration holds **one** model in memory, not two. Models load on
first use, so the ~1 GB clinical encoder is never downloaded unless the supervised
backend is actually enabled. All inference runs under `torch.inference_mode()`.

## 5. Error handling

Each failure mode is a distinct exception type with a stable `code`, so the
frontend can branch on it and show an actionable message rather than "failed":

| Code | HTTP | Frontend shows |
|---|---|---|
| `invalid_input` | 422 | the specific validation problem |
| `unsupported_language` | 422 | supported input styles |
| `not_found` | 404 | record missing |
| `model_unavailable` | 503 | `python scripts/download_models.py` |
| `knowledge_base_unavailable` | 503 | `python scripts/init_knowledge.py` |
| `decision_rules_unavailable` | 503 | `python scripts/init_knowledge.py` |
| `database_unavailable` | 503 | `docker compose up -d db` |
| `configuration_error` | 500 | contact administrator |

Unexpected exceptions are logged with a traceback server-side and returned as a
generic message. Technical detail is only included in the body when `APP_DEBUG` is
on and the environment is not production.

## 6. Observability

Every request gets an id, stored in a `contextvars.ContextVar` so a log line
emitted deep inside the pipeline carries it automatically, and returned as
`X-Request-ID`. Per-stage timings are persisted on `assessments.stage_timings_ms`
and surfaced on the Analysis page.

Patient text is **not** logged by default. `safe_text_meta` records length, word
count and a non-reversible SHA-256 prefix instead, which is enough to correlate
identical inputs without persisting clinical free text to logs.

## 7. Reproducibility

Every assessment stores the tuple that determines its output:

- `model_version_id` → checkpoint, revision, parameter count, device
- `ruleset_id` → methodology version actually applied
- `corpus_version`, `terminology_version` → knowledge release
- `config_fingerprint` → SHA-256 of the scientifically relevant settings

`Settings.resource_fingerprint()` deliberately hashes only settings that can change
results (model names, thresholds, weights, chunking, retrieval parameters) and
excludes hosts, ports and credentials — so the same fingerprint on two machines
means the same scientific configuration.

## 8. Where to read next

- [`NLP_PIPELINE.md`](NLP_PIPELINE.md) — every stage, and the bugs that shaped it
- [`TRANSFORMER.md`](TRANSFORMER.md) — the model selection experiment
- [`DECISION_SUPPORT.md`](DECISION_SUPPORT.md) — the clinical methodology
- [`LEARNING_GUIDE.md`](LEARNING_GUIDE.md) — a graded path through the code

---

# Update: multilingual structure

Full detail in `docs/MULTILINGUAL_ARCHITECTURE.md`; this records what changed
structurally.

## New modules

| Module | Responsibility |
|---|---|
| `app/nlp/languages.py` | Shared script and language vocabulary: Unicode blocks, viramas, `Script`, `Language`, per-script matchers |
| `app/localization/resources.py` | Loads and validates the locale bundles |
| `app/localization/output.py` | Renders a language-independent assessment into a target language |
| `app/api/routes/languages.py` | `GET /api/languages` coverage reporting |

`languages.py` exists partly to break an import cycle — `normalizer.py` needs
`Language`, and `resources.py` needs it too while `normalizer` imports `resources` —
and partly to give the project one place that answers "which languages does this
system support?". Both consumers now depend on it and neither on the other.

## The language boundary

The architectural invariant: **below the canonical concept key, nothing knows what
language the input was in.**

```
surface text → normalise → detect → span candidates → transformer → CONCEPT KEYS
                                                                        │
  ══════════════════════════════════════════════════════════════════════╪══════
                                                                        │
                    retrieval ← decision support ← negation/temporal ←──┘
                        │
                        └→ localised output  (the only place language re-enters)
```

Verified structurally by the audit and empirically by
`test_language_choice_changes_presentation_not_findings`.

## New data directories

| Path | Contents |
|---|---|
| `knowledge/localization/*.yaml` | 7 locale bundles (6 languages + Hinglish) |
| `frontend/src/locales/<code>/ui.json` | 6 interface bundles |
| `ml/data/multilingual/parallel_cases.yaml` | parallel evaluation dataset |

## Schema additions

| Table | Column | Why |
|---|---|---|
| `terminology_variants` | `verification`, `verification_source` | provenance per surface form |
| `assessments` | `output_language` | language the result was rendered in, distinct from detected |
| `assessments` | `requested_language` | distinguishes an explicit override from auto-detection |

Both migrations are additive. Existing rows keep `NULL` for the assessment columns,
which is the truthful value: those assessments predate multilingual output.

## Frontend structure

- `src/lib/i18n.tsx` — provider, `useI18n`, locale persistence, detected-language
  following
- `src/components/LanguageSelector.tsx` — two distinct controls: interface language
  (persistent preference, in the shell) and analysis output language (per
  assessment, on the form, defaulting to automatic)
- `src/pages/LanguageSupportPage.tsx` — renders `/api/languages`

The hardcoded `languageLabel` switch was removed. The API supplies `display_name`,
which is the only thing that can render "Hindi + English" and the only thing that
stays correct when a language is added.
