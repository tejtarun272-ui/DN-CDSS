# API reference

Base URL: `http://localhost:8010` (from `API_PORT`). All endpoints are under
`API_PREFIX`, default `/api`.

Interactive docs: `/api/docs` (disabled when `APP_ENV=production`).

**No authentication.** Every endpoint is unauthenticated. See
[`SECURITY.md`](SECURITY.md).

---

## Conventions

**Error envelope.** Every failure returns the same shape:

```json
{
  "error": {
    "code": "invalid_input",
    "message": "Please write at least 3 characters so the text can be analysed.",
    "technical_message": "Input shorter than 3 characters",
    "detail": { "min_chars": 3, "received": 2 }
  }
}
```

`code` is stable and safe to branch on. `message` is safe to show a user.
`technical_message` and `detail` appear **only** when `APP_DEBUG=true` and the
environment is not production.

| Code | HTTP | Meaning |
|---|---|---|
| `invalid_request` | 422 | request body failed schema validation |
| `invalid_input` | 422 | text failed the configured length rules |
| `unsupported_language` | 422 | not Hindi, Hinglish or English |
| `not_found` | 404 | record does not exist |
| `model_unavailable` | 503 | transformer could not be loaded |
| `knowledge_base_unavailable` | 503 | knowledge base not ingested |
| `decision_rules_unavailable` | 503 | no active ruleset |
| `database_unavailable` | 503 | PostgreSQL unreachable |
| `processing_timeout` | 504 | exceeded `REQUEST_TIMEOUT_SECONDS` |
| `internal_error` | 500 | unexpected; details logged server-side only |

**Headers.** Every response carries `X-Request-ID` (echoed if supplied) and
`Server-Timing`. Use the request id to find the matching server logs.

---

## Health and metadata

### `GET /api/health/live`

Liveness. Touches no dependency, so a database outage does not cause Docker to kill
and restart the container pointlessly.

```json
{ "status": "ok" }
```

### `GET /api/health`

Full component report. **Always 200**, with `status` of `ok` or `degraded`, so a
monitoring UI can show detail rather than a bare failure.

```json
{
  "status": "ok",
  "app_name": "...",
  "app_version": "0.1.0",
  "app_env": "development",
  "timestamp": "2026-09-15T12:00:00Z",
  "uptime_seconds": 124.4,
  "components": [
    { "name": "database", "status": "ok", "detail": null, "metrics": { "dialect": "postgresql" } },
    { "name": "knowledge_base", "status": "ok", "detail": null,
      "metrics": { "documents": 25, "embedded_chunks": 36, "matchable_concepts": 54, "active_ruleset": "1.0.0" } },
    { "name": "models", "status": "ok",
      "metrics": { "loaded_count": 1, "roles": ["concept"], "devices": ["mps"] } }
  ]
}
```

`models` reports `degraded` before the first analysis when `MODEL_LOAD_ON_STARTUP=false`,
because nothing is resident yet. That is expected, not an error.

### `GET /api/health/ready`

Readiness. Returns **503** when an assessment could not be served, which is the
correct signal for a load balancer.

### `GET /api/meta`

Application identity and safety text. The frontend reads its title, disclaimer, input
limits and example prompts from here, so `APP_NAME` and the active ruleset's
disclaimer stay the single source of truth.

```json
{
  "app_name": "...", "app_short_name": "DN-CDSS Hindi", "app_version": "0.1.0",
  "app_env": "development", "api_prefix": "/api",
  "disclaimer_en": "This tool is a research prototype...",
  "disclaimer_hi": "यह उपकरण एक शोध प्रोटोटाइप है...",
  "input_min_chars": 3, "input_max_chars": 2000,
  "supported_languages": [{ "code": "hindi", "label": "Hindi (Devanagari)", "example": "..." }],
  "example_inputs": [{ "label": "...", "language": "hindi", "text": "..." }],
  "entity_types": ["AGGRAVATING_FACTOR", "BODY_LOCATION", "..."],
  "knowledge_categories": ["clinical_concept", "evaluation", "..."]
}
```

`example_inputs` are *prompts*, not shortcuts to stored answers — submitting one runs
the full pipeline.

---

## Assessment

### `POST /api/assessment`

Analyse a symptom description. **This runs real transformer inference.**

```json
{ "text": "मेरे पैरों में तीन महीने से जलन और सुन्नपन है" }
```

`201 Created`, with `Location: /api/assessment/{id}`.

The response is **re-read from the database** after writing, so it is byte-identical to
a later `GET` of the same id.

Timing: 100–400 ms warm; 5–90 s on the first request of a cold process (model load,
plus download on a cold cache). Set a generous client timeout.

#### Response structure

```jsonc
{
  "id": "b1dd368c-...", "created_at": "...", "status": "completed",
  "input_text": "...", "normalized_text": "...",
  "input_char_count": 105, "input_word_count": 19,

  "language": {
    "language": "hindi", "confidence": 1.0,
    "reason": "100% of letters are Devanagari.",
    "script_profile": { "devanagari_characters": 78, "latin_characters": 0, "...": 0 },
    "hinglish_marker_count": 0, "hinglish_marker_ratio": 0.0,
    "method": "script-ratio and function-word lexicon classifier"
  },

  // Offsets index into input_text, so a client can highlight the exact substring.
  "entities": [
    {
      "entity_type": "SYMPTOM", "mention_text": "जलन",
      "char_start": 34, "char_end": 37,
      "confidence": 1.0,                     // fused similarity, NOT a probability
      "extraction_method": "embedding_similarity",
      "concept_key": "symptom.burning",
      "concept_label_en": "Burning sensation", "concept_label_hi": "जलन",
      "semantic_group": "sensory_positive",
      "normalized_value": null,
      "score_components": {                  // every contributing factor, auditable
        "fused_score": 1.0, "embedding_cosine": 1.0, "orthographic_dice": 1.0,
        "length_factor": 1.0, "token_alignment": 1.0, "variant_weight": 1.0,
        "matched_variant": "जलन", "matched_variant_language": "hi",
        "weight_embedding": 0.75, "weight_orthographic": 0.25
      },
      "is_negated": false, "negation_cue": null, "is_uncertain": false
    }
  ],

  "symptoms": [ { "concept_key": "symptom.burning", "label_en": "...", "confidence": 1.0,
                  "mention_count": 1, "mentions": ["जलन"], "is_negated": false,
                  "body_locations": ["body_location.foot"], "duration_days": 91.31,
                  "temporal_pattern_keys": ["temporal_pattern.nocturnal"] } ],

  "risk_factors": [ { "concept_key": "risk_factor.diabetes", "entity_type": "RISK_FACTOR",
                      "label_en": "Diabetes mellitus", "confidence": 1.0,
                      "is_negated": false, "evidence_mention": "डायबिटीज" } ],

  "durations": [ { "mention": "पिछले तीन महीने से", "value": 3.0, "unit": "month",
                   "duration_days": 91.31, "approximate": false } ],

  "evidence": [ { "doc_key": "symptom_burning_pain", "title": "...", "category": "symptom",
                  "content": "...", "rank": 1, "similarity": 0.604, "fused_score": 0.0164,
                  "query_key": "symptom.burning", "query_text": "Burning sensation",
                  "source": { "organization": "University of Michigan...", "url": "https://...",
                              "citation": "...", "type": "instrument_documentation" } } ],

  "decision": {
    "ruleset_key": "mnsi_derived_free_text", "ruleset_version": "1.0.0",
    "indicator_score": 3.0,
    "max_assessable_score": 13.0,           // full instrument maximum
    "assessed_item_count": 3,
    "unassessed_item_count": 10,            // NOT negative answers
    "evidence_strength": "moderate", "evidence_strength_label": "Moderate evidence",
    "evidence_strength_detail": "...",
    "category_key": "several_indicators", "category_label": "...",
    "recommendation_key": "discuss_at_next_review",
    "recommendation_label": "...", "recommendation_text": "...", "recommendation_text_hi": "...",
    "indicators": [ { "key": "burning_pain_legs_feet", "instrument_item": 2,
                      "points": 1.0, "awarded_points": 1.0, "polarity": "positive",
                      "fired": true, "status": "supported",
                      "matched_concepts": [ { "concept_key": "symptom.burning", "mentions": ["जलन"] } ],
                      "blocked_reason": null, "rationale": "MNSI questionnaire item 2..." } ],
    "modifiers": [ { "key": "chronic_duration", "note_en": "...", "escalates_recommendation": false } ],
    "red_flags": [],
    "limitations": ["This is a research prototype...", "..."]
  },

  "explanation": [ { "step_index": 0, "stage": "language_identification",
                     "title": "Input classified as hindi", "detail": "...",
                     "evidence": { "confidence": 1.0, "script_profile": {} } } ],

  "telemetry": { "backend": "embedding_similarity",
                 "model_name": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
                 "candidate_span_count": 9, "embedded_span_count": 9, "word_token_count": 19,
                 "subword_tokens": ["▁मेरे", "▁पैर", "ों", "..."],
                 "inference_latency_ms": 210.4, "retrieval_latency_ms": 51.2,
                 "retrieval_index_size": 36, "vector_store_backend": "numpy",
                 "stage_timings_ms": { "extraction": 210.4, "retrieval": 51.2 },
                 "total_ms": 253.5, "backend_notes": [] },

  "provenance": { "corpus_version": "2026.09.1", "terminology_version": "2026.09.1",
                  "ruleset_key": "mnsi_derived_free_text", "ruleset_version": "1.0.0",
                  "extraction_backend": "embedding_similarity",
                  "config_fingerprint": "6ec53ca5f64446a7",
                  "app_version": "0.1.0", "model_version_id": 1 },

  "disclaimer": { "en": "...", "hi": "..." }
}
```

`status` values on indicators: `supported`, `explicitly_denied`, `not_addressed`,
`blocked`. `blocked` carries a `blocked_reason` — for example, an item requiring a limb
location when none was found.

### `GET /api/assessment/{id}`

Returns the stored assessment, identical to the `POST` response. `404` if unknown,
`422` if the id is not a UUID.

### `GET /api/assessment`

History, newest first.

| Parameter | Default | Notes |
|---|---|---|
| `limit` | 20 | 1–200 |
| `offset` | 0 | |
| `language` | — | `hindi` / `hinglish` / `english` / `mixed` / `unknown` |
| `evidence_strength` | — | band key |

```json
{
  "items": [ { "id": "...", "created_at": "...", "detected_language": "hindi",
               "input_preview": "मेरे पैरों में…", "symptom_count": 2, "evidence_count": 6,
               "indicator_score": 3.0, "max_assessable_score": 13.0,
               "evidence_strength": "moderate", "category_label": "...",
               "red_flag_count": 0, "processing_ms": 253.5 } ],
  "total": 42, "limit": 20, "offset": 0
}
```

### `DELETE /api/assessment/{id}`

`204`. Cascades to all child rows.

---

## Knowledge base

### `GET /api/knowledge`

Browse documents. Parameters: `limit`, `offset`, `category`, `search` (≥ 2 chars,
substring over title/summary/content), `concept_key`.

Every item carries full `source` provenance.

### `GET /api/knowledge/{id_or_doc_key}`

One document by numeric id or stable `doc_key` (e.g. `symptom_burning_pain`), with
full text and its chunk breakdown.

### `GET /api/knowledge/status`

Readiness and composition: document/chunk counts, categories, source organisations,
embedding models, terminology statistics, active ruleset summary. When not ready,
`message` contains the remediation command.

### `GET /api/knowledge/concepts`

The recognised vocabulary, with variant counts by language — this is what makes the
terminology auditable.

`include_reference_only=true` also returns non-groundable linking concepts.

### `GET /api/knowledge/ruleset`

The full active methodology: description, step-by-step methodology text, source
citations, all indicators, bands, categories, recommendation rules, modifiers, red
flags, standing limitations and safety wording.

---

## Insights

### `GET /api/model/info`

The **running** configuration: loaded models with parameter counts and device, load
errors, extraction backend availability, every active threshold, resource versions,
and the recorded model-selection rationale.

The supervised backend honestly reports `available: false` with `train_command` when no
checkpoint exists.

### `GET /api/statistics`

Aggregates computed from stored rows. With an empty database, `has_data` is `false`
and collections are empty — no placeholder series are generated.

Includes distributions by language / band / category / recommendation, symptom and
risk-factor frequencies, indicator fire counts, confidence / score / retrieval /
latency summaries, negation rate, red-flag count, model versions with per-version
assessment counts, and knowledge-base state.

### `GET /api/evaluation`

Evaluation reports read from `EVALUATION_REPORT_DIR`. A report that has not been
generated returns `available: false`, `message: "Not evaluated yet."` and the command
that produces it. **It never returns a metric that was not measured.**

---

## Examples

```bash
BASE=http://localhost:8010/api

curl -s "$BASE/health" | python3 -m json.tool

# Analyse. Use -o, not `echo "$VAR" >`: zsh's echo mangles the JSON escapes.
curl -s -o result.json -X POST "$BASE/assessment" \
  -H 'Content-Type: application/json' \
  -d '{"text":"मेरे पैरों में तीन महीने से जलन और सुन्नपन है"}'

ID=$(python3 -c "import json;print(json.load(open('result.json'))['id'])")
curl -s "$BASE/assessment/$ID" -o fetched.json
python3 -c "import json;print(json.load(open('result.json'))==json.load(open('fetched.json')))"

curl -s "$BASE/assessment?language=hinglish&limit=5" | python3 -m json.tool
curl -s "$BASE/knowledge?search=monofilament" | python3 -m json.tool
curl -s "$BASE/knowledge/concepts?entity_type=SYMPTOM" | python3 -m json.tool
curl -s "$BASE/statistics" | python3 -m json.tool
```

---

## Client notes

**Timeouts.** Allow at least 180 s for `POST /api/assessment` to survive a cold start.
The reference client (`frontend/src/lib/api.ts`) uses `AbortSignal` and surfaces a
timeout distinctly from a network error.

**Branch on `code`, never on message text.** Messages are wording; codes are contract.

**Retry policy.** Do not retry 4xx — retrying cannot change the outcome. 503 responses
are retryable once a dependency is fixed. Never silently retry an assessment; it is
expensive.

**CORS.** Only origins in `CORS_ALLOW_ORIGINS` are permitted. Allowed methods: `GET`,
`POST`, `DELETE`, `OPTIONS`.
