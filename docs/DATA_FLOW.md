# Data flow

Where every piece of data comes from, what it touches on the way through, what is
kept, and what is deliberately thrown away.

`ARCHITECTURE.md` describes the components; this describes the movement between
them. `NLP_PIPELINE.md` describes what each analysis stage *means*; this describes
what each stage *does to the data*. Read this one when you need to answer "where
does this number come from?" or "what happens to my text after I press Analyse?".

Every file and function named here was read to write this. Follow the names, not
the prose.

---

## 1. The five flows

The system has exactly five paths data can travel. Only the first one writes.

| Flow | Entry | Writes? | Model? | Network out? |
|---|---|---|---|---|
| Assessment | `POST /api/assessment` | yes, 8 tables | yes | no |
| Reading back | `GET /api/assessment[/{id}]` | no | no | no |
| Knowledge browsing | `GET /api/knowledge*` | no | no | no |
| Research reporting | `GET /api/statistics`, `/evaluation`, `/research/*`, `/model/info` | no | no | no |
| Care navigation | `POST /api/care/nearby` | **no** | no | **yes** |

The last row is the only place data leaves the machine, and it is the only flow
with no database session at all. That is not a coincidence — see §6.

---

## 2. The assessment flow, end to end

### 2.1 Browser to HTTP

`frontend/src/pages/AssessmentPage.tsx` holds the textarea. On submit its
`useMutation` calls `api.createAssessment(text, { language, inputMethod, speechLanguage })`
in `frontend/src/lib/api.ts`, which is the only module in the frontend that calls
`fetch`. `request()` there attaches an `AbortController` whose timeout comes from
configuration, so a hung request surfaces as a typed `ApiError` instead of a
spinner that never resolves.

Three things ride along with the text, and none of them change the analysis:

- `language` overrides the **output** language only. Detection still runs and is
  still reported.
- `input_method` is `text` or `voice`. A dictated transcript travels the identical
  pipeline; this field records how the characters arrived.
- `speech_language` is the BCP-47 tag the browser recogniser was asked to use.

On success the mutation seeds the response straight into the React Query cache
under `queryKeys.assessment(id)` and then navigates to `/analysis/{id}`. Because
`AnalysisPage` uses `staleTime: Infinity`, the result page renders from that seeded
value with no second request.

### 2.2 Route and dependency injection

`backend/app/api/routes/assessment.py::create_assessment` is thin on purpose: it
injects a request-scoped `Session` and the cached `Settings` via the aliases in
`backend/app/api/deps.py`, delegates to the service, and sets a `Location` header.
No analysis logic lives in the route.

### 2.3 Service: analyse, persist, read back

`backend/app/services/assessment_service.py::create_assessment` is four lines of
real work:

```
run_pipeline(session, text, settings)      # analyse, write nothing
persist_assessment(...)                    # write everything
session.commit()
to_response(_load(session, id), settings)  # re-read from the database
```

That last line is the design decision worth understanding. **The POST response is
not a serialisation of the in-memory result.** It is re-read from the rows just
written. This costs one extra round trip and buys two things: the response is proof
that persistence actually worked, and there is one mapping function to keep correct
instead of two that can silently diverge. It is also why
`GET /api/assessment/{id}` returns a byte-identical payload later.

### 2.4 The pipeline

`backend/app/nlp/pipeline.py::run_pipeline` orchestrates and **writes nothing** —
persistence belongs to the service. That separation is what lets the evaluation
scripts run the pipeline over a test set without touching application tables.

Each stage is wrapped by a local `mark()` closure, and those stage names become the
keys of `assessments.stage_timings_ms`:

| # | Stage key | Function | What moves |
|---|---|---|---|
| 0 | *(untimed)* | `validate_input` | Raw text → stripped text, or `InputValidationError`. Runs before any model work, because rejecting a 50k paste should cost nothing |
| 1 | `normalization` | `normalize_text` | Text → `NormalizedText` carrying an offset map back to the original |
| 2 | `language_identification` | `tokenize` + `identify_language` | Text → `LanguageIdentification` (script ratios, marker counts, components, a `reason` string) |
| 3 | `terminology_index` | `get_terminology_index` | Cache hit, or a build that decodes every stored variant vector |
| 4 | `extraction` | `extract_entities` | Spans → `ExtractedEntity[]` with character offsets, concept keys, negation |
| 5 | `aggregation` | `summarise` | Mentions → `SymptomSummary[]` + `RiskFactorSummary[]`, deduplicated per concept |
| 6 | `retrieval` | `build_queries` + `retrieve` | Concept **labels** → embedded queries → fused chunk ranking |
| 7 | `decision` | `load_active_ruleset` + `evaluate` | Entities + stored ruleset → `DecisionOutcome` |
| 8 | `explanation` | `build_explanation` | All of the above → 8 ordered narrative steps |

Two details in that table are easy to miss and matter:

**Retrieval queries are built from canonical concept labels, not from the user's
words.** `build_queries` takes `(concept_key, concept_label_en)` pairs for
non-negated entities, caps them at 8, and appends one `__full_text__` query. A raw
mention carries conversational noise ("mere pairon mein"); the canonical label is
clean topical text that sits near the knowledge documents in embedding space.

**Negated entities are excluded from retrieval.** "I do not have burning" should
not pull burning-pain evidence.

Results from the 9 queries are combined by Reciprocal Rank Fusion
(`fused += 1 / (60 + rank)`), hits below `retrieval_min_score` are dropped, and the
list is truncated to `retrieval_top_k`.

### 2.5 What gets written

`persist_assessment` writes one reference row and eight per-assessment tables
(`backend/app/db/models.py`):

| Table | Rows | Notable content |
|---|---|---|
| `model_versions` | upserted, shared | Keyed `(role, model_name, revision, config_fingerprint)`, so a threshold change mints a new row |
| `assessments` | 1 | Input text + SHA, normalised text, detected/output/requested language, `script_profile` JSON, timings, and the whole provenance block |
| `assessment_entities` | 1 per mention | Character offsets — the evidence that the system read *this* text |
| `assessment_symptoms` | 1 per concept | The deduplicated view the dashboard charts read |
| `assessment_risk_factors` | 1 per concept | |
| `model_predictions` | exactly 2 | `concept_grounding` and `query_embedding` stages, with latency and a trimmed grounding trace |
| `retrieval_results` | 1 per (chunk, query) | Rank, raw similarity, fused score, and which sub-query found it |
| `assessment_decisions` | 1 | Score **and** its full per-indicator breakdown, modifiers, red flags, limitations |
| `assessment_explanations` | 1 per step | The reasoning trace is persisted, not regenerated |

### 2.6 What is computed and thrown away

This list is the useful half of the picture:

- **Request-time embeddings.** Candidate-span vectors and query vectors are never
  stored. Only their metadata (counts, latency, index size) lands in
  `model_predictions.output`. Stored embeddings belong to the corpus and the
  terminology, and are written by ingestion, not by an assessment.
- **`localized_output`.** Rebuilt on every read by `_localized_output_for()` from
  the persisted canonical concepts. There is no column for it. Consequence: fixing
  a translation improves every historical assessment.
- **`cohort_context`.** Computed at read time from the pre-computed cohort report
  on disk. Returns `available: false` with a reason rather than inventing a
  percentile.
- **Display labels.** `evidence_strength_label`, `evidence_strength_detail` and
  `recommendation_label` are looked up from the *stored ruleset* at read time, not
  copied into columns.
- **`disclaimer`.** Read from `assessment.ruleset.definition["safety"]`, so a
  historical assessment always shows the safety wording that applied when it ran.
- **`telemetry`.** Reassembled from the two `model_predictions` rows plus
  `stage_timings_ms`.
- **`durations`.** Derived by filtering entities of type `DURATION` that have a
  `normalized_value`.
- **Failed runs.** `status` is only ever written as `completed`. A pipeline
  exception propagates before any row is inserted, so a failure leaves no trace in
  the database — only in the logs, with its request id.

**No account reaches this flow.** Optional sign-in exists (`AUTHENTICATION.md`), but
`assessments` has no `user_id` column and this write path touches no identity table. So
an assessment is free-text symptoms plus timestamps whether or not the submitter was
signed in, and no name, contact detail or record number is attached to it.

### 2.7 Two failures that are deliberately swallowed

Both are cases where losing the whole result would be worse than losing a part:

- `get_or_create_model_version` catches everything and returns `None`. Provenance
  is lost; the assessment survives.
- `_localized_output_for` catches everything and returns `None`. The structured,
  language-independent payload is the authoritative result and a client can
  localise from it, so a localisation fault degrades presentation only.

---

## 3. Reading back

`GET /api/assessment/{id}` loads the row with `selectinload` across every child
relationship — one query per collection rather than N+1 — and hands it to the same
`to_response` the POST used.

Detection is **never re-run** on read. `_identification_from` reconstructs the
`LanguageIdentification` from the stored `script_profile`. Re-running it could
produce a different answer than the one stored, which would make an old
assessment's rendering drift as the detector improved.

`GET /api/assessment` (history) is a separate, cheaper mapping to
`AssessmentSummary`, with a 160-character preview and counts instead of full child
collections.

---

## 4. Knowledge browsing

All of these are database reads with no model involvement:

- `GET /knowledge` — `ILIKE` substring match over title, summary and content.
  Note it does **not** match `doc_key`; that is why the command palette sends a
  document's title in `q` alongside its key in `doc`.
- `GET /knowledge/concepts` — the terminology, defaulting to matchable concepts
  only.
- `GET /knowledge/graph` — built by `backend/app/services/graph_service.py` from
  three real resources (co-documented concepts, ruleset scoring links, shared
  semantic groups). Declared **before** `/{identifier}` in the router, or the path
  parameter captures the literal string `graph`.
- `GET /knowledge/ruleset` — the active `DecisionRuleset` row.

---

## 5. Research reporting

| Endpoint | Source |
|---|---|
| `/statistics` | Database aggregates. Reports `has_data: false` on an empty database rather than zeros that look like measurements |
| `/model/info` | The **live** model registry plus `settings.public_config()`. Lists only models actually resident, so on a cold lazy-loaded process the list is legitimately empty |
| `/evaluation` | JSON files in `ml/reports/`. An ungenerated report says "Not evaluated yet." and names the command |
| `/research/cohort*` | Pre-computed aggregate reports on disk. Never subject-level rows |
| `/languages` | Terminology group-bys plus assessment language counts |
| `/meta` | The active ruleset's disclaimer plus allowed categories and entity types |

No read endpoint runs inference. `/model/info` is the only one that talks to the
registry, and only to report what is already loaded.

---

## 6. Care navigation: the flow that leaves the machine

`POST /api/care/nearby` is the exception to everything above, so it is worth
tracing precisely.

```
CarePage (explicit user gesture)
  -> navigator.geolocation                     coordinates enter the browser
  -> api.careNearby({latitude, longitude, ...})  POST body, never a query string
  -> routes/care.py::care_nearby               injects Settings only, NO Session
  -> care/service.py::CareSearchService.search clamps radius, discloses the clamp
  -> care/providers.py                         httpx POST to the provider host
  <- facilities, distances computed locally by haversine
```

Four deliberate properties:

1. **POST, not GET.** A query string lands in access logs, browser history and
   referrer headers. These coordinates are a person's location.
2. **No database session exists in the flow.** Not "we chose not to write" — there
   is nothing to write with. A test asserts that `app/care/*.py` contains no
   `Session`, `session_scope` or `app.db` reference.
3. **Logging is coordinate-free by construction.** The route logs provider, result
   count, radius and specialty. The service logs provider and error. The global
   middleware logs method, path, status and duration, never bodies.
4. **The key stays server-side.** The search is proxied precisely so that a maps
   API key never appears in shipped frontend code, where it would be published.

What does leave: latitude, longitude, radius and specialty, sent to
`overpass-api.de` by default or `places.googleapis.com` when Google is configured.
The default provider needs no key and no account.

Distances are computed locally with a haversine, not taken from the provider: a
provider's "distance" may be routed driving distance, which is not comparable
across providers.

---

## 7. Caching: what is held, and for how long

Every backend cache is process-local and lazy. Nothing is shared between workers,
so a multi-worker deployment pays each cost per worker.

| Cache | Where | Key | Built when |
|---|---|---|---|
| Model registry | `nlp/encoder.py::ModelRegistry` | `name@revision\|max_len\|pooling` | First use, or eagerly if `MODEL_LOAD_ON_STARTUP=true` |
| Terminology index | `nlp/terminology.py::TerminologyCache` | concept model + resource fingerprint | First assessment |
| Vector index | `knowledge/retriever.py::VectorIndexCache` | retrieval model + store backend | First retrieval |
| Linguistic resources | `nlp/resources.py` `lru_cache(1)` | — | Eagerly, in the lifespan |
| Localisation catalogue | `localization/resources.py` `lru_cache(1)` | — | First use |
| Cohort report | `research/cohort.py` `lru_cache(1)` | — | First use |
| Settings | `core/config.py::get_settings` `lru_cache(1)` | — | Import time |

Both model-keyed caches include the model name in their key, so changing an encoder
forces a rebuild rather than silently mixing vector spaces.

The care service is explicitly **not** cached: the provider holds no expensive
state, and caching it would only add a way for configuration changes to go
unnoticed.

Frontend: React Query defaults to `staleTime: 15s` with `refetchOnWindowFocus:
false`; mutations never retry, because analysis is expensive and a silent retry
would double the work. `MetaProvider` and `AnalysisPage` use `staleTime: Infinity`
(immutable data); the concept graph, care capabilities and palette concept list use
five minutes.

---

## 8. Startup, and what is *not* in it

`backend/app/main.py::lifespan`:

1. Configure logging.
2. Log identity, redacted database URL, extraction backend and resource
   fingerprint.
3. Parse the linguistic YAML eagerly. A malformed file is logged as an error and
   the app continues **degraded** — analysis will fail until it is fixed.
4. If `MODEL_LOAD_ON_STARTUP` is true, warm the retrieval and concept roles with a
   dummy `encode(["warmup"])`. Otherwise log that loading is lazy. The dummy pass
   matters on Apple Silicon, where the first `mps` kernel compilation costs
   noticeably more than later calls.
5. On shutdown, `reset_engine()`.

Not in startup: no migrations, no `create_all`, no corpus ingestion, no vector
index build. Those belong to `docker/entrypoint.sh` (which runs
`alembic upgrade head` then `scripts/init_knowledge.py`) and to the first request
respectively.

The practical consequence: **the first assessment on a cold process is much slower
than the rest.** It may pay a model download, a model load, a terminology index
build and a vector index build before it does any of its own work.

---

## 9. Ingestion: how the corpus becomes queryable

Not a request flow, but it is where most stored data originates.

```
knowledge/terminology/*.yaml  ─┐
knowledge/corpus/*.yaml       ─┼─> scripts/init_knowledge.py
knowledge/rules/*.yaml        ─┘      └─> loader.ingest_all
                                            ingest_terminology  (concepts, variants, variant embeddings)
                                            ingest_corpus       (documents, chunks, chunk embeddings)
                                            ingest_decision_rules
                                       then invalidate_terminology_cache() + invalidate_vector_index()
```

Order is a dependency, not a preference: corpus documents reference concept keys,
so terminology must exist first. Skipping is content-addressed by SHA-256 per row,
which is what makes re-running the script cheap and safe.

Clinical content is never authored in code. Adding a dialect word for "burning" is
a YAML edit plus a loader run.

---

## 10. Failure propagation

Errors are typed, not stringly. `backend/app/core/errors.py` defines one class per
operational condition, each carrying a stable `code` the frontend branches on.

| Code | Status | Raised by |
|---|---|---|
| `invalid_input` | 422 | `validate_input` — empty, too short, too long |
| `invalid_request` | 422 | FastAPI schema validation, via the handler in `main.py` |
| `not_found` | 404 | `_load` for a missing assessment; the knowledge service for a missing document |
| `configuration_error` | 500 | Stored chunk embeddings from a different model; `faiss` selected but not installed |
| `model_unavailable` | 503 | `TextEncoder` load **or** inference failure |
| `knowledge_base_unavailable` | 503 | No embedded chunks to build an index from |
| `decision_rules_unavailable` | 503 | No active ruleset |
| `database_unavailable` | 503 | Database unreachable |
| `processing_timeout` | 504 | Pipeline exceeded `REQUEST_TIMEOUT_SECONDS` |
| `care_search_unavailable` / `_disabled` / `_not_configured` | 503 | Three codes, because the right UI response differs: retry, hide the control, or tell the operator |
| `internal_error` | 500 | Anything unforeseen |

`main.py` translates all of them into one envelope: `{"error": {"code", "message"}}`,
with `technical_message` and `detail` added **only** when `APP_DEBUG` is on and the
environment is not production. Submitted values are never echoed back in validation
errors, because they may contain clinical free text. A normal user never sees a
stack trace; the traceback goes to the log with the request id.

Two codes exist in the taxonomy with no raise site found in the current code:
`unsupported_language` and — despite the docstring — `processing_timeout`. They are
declared and handled, but nothing raises them today.

---

## 11. Request correlation

The `request_context` middleware mints a request id (or honours an inbound
`X-Request-ID`, truncated to 64 characters), stores it in a `ContextVar` so any log
line emitted deep inside the pipeline carries it, returns it as a response header,
and adds `Server-Timing`. `persist_assessment` copies it onto the row, so a stored
assessment can be tied back to its log lines.

---

## 12. Where to read next

- `ARCHITECTURE.md` — the components and the decisions behind them
- `NLP_PIPELINE.md` — what each analysis stage means, stage by stage
- `MODEL_PIPELINE.md` — how a model gets from configuration to a vector
- `DATABASE.md` — the schema in detail
- `API.md` — every endpoint, request and response
- `SECURITY.md` — the privacy posture this flow implements
