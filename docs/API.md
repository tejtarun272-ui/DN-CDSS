# API reference

Base URL: `http://localhost:8010` (from `API_PORT`). All endpoints are under
`API_PREFIX`, default `/api`.

Interactive docs: `/api/docs` (disabled when `APP_ENV=production`).

**No endpoint requires authentication.** Optional sign-in exists under `/api/auth`
(see [`AUTHENTICATION.md`](AUTHENTICATION.md)) and issues a bearer token, but no other
route demands or checks one. Sending `Authorization` is harmless and changes nothing
about a response. See [`SECURITY.md`](SECURITY.md).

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

## Authentication

Optional. Off unless `AUTH_ENABLED=true`. Full reasoning in
[`AUTHENTICATION.md`](AUTHENTICATION.md).

### `GET /api/auth/capabilities`

Which sign-in methods this server can actually complete. Always **200**, including when
the feature is off — "disabled" is an answer a client needs, not an error. Resolved by
attempting to construct each provider, so a missing credential surfaces here rather than
on a user's first click.

```json
{
  "enabled": true,
  "methods": [
    {
      "method": "phone",
      "available": true,
      "note": "Development transport: the code is written to the server log instead of being sent by SMS.",
      "parameters": { "otp_length": 6, "delivers_to_handset": false, "default_country_code": "+91" }
    },
    {
      "method": "google",
      "available": false,
      "note": "Google sign-in needs AUTH_GOOGLE_CLIENT_ID. Create an OAuth 2.0 Web client in Google Cloud Console and set it.",
      "parameters": {}
    }
  ],
  "session_ttl_hours": 336,
  "privacy_note": "..."
}
```

`parameters.client_id` for Google is public by design — it is embedded in the page that
starts the flow. A client *secret* is a different value and this flow never needs one.

### `POST /api/auth/phone/request-code`

```json
{ "phone": "9876543210" }
```

Returns `phone_masked`, `expires_at`, `otp_length`, `resend_after_seconds` and
`delivers_to_handset`. **Never returns the code.** The response is identical whether or
not the number already has an account, so this cannot be used to test whether a given
person uses the service.

`delivers_to_handset: false` means the server used its development transport and wrote
the code to its log. A client must say so rather than telling the user to check a phone.

Errors: `429 auth_rate_limited` (hourly cap or resend cooldown),
`401 auth_invalid_credential` (unusable number), `503 auth_unavailable` (SMS provider),
`503 auth_disabled`, `503 auth_not_configured`.

### `POST /api/auth/phone/verify`

```json
{ "phone": "9876543210", "code": "324398" }
```

On success returns a `SessionResponse`: `token`, `expires_at`, `issued_via`, `user`. The
token is returned **once**; only its SHA-256 is stored.

Errors: `401 auth_invalid_credential` (wrong or expired code — deliberately not
distinguished), `429 auth_rate_limited` (attempt limit reached; the challenge is burned).

### `POST /api/auth/google`

```json
{ "credential": "<ID token from Google Identity Services>" }
```

The token is verified against Google and then its audience, issuer and expiry are checked
locally. Same `SessionResponse` on success.

### `GET /api/auth/session`

Reads `Authorization: Bearer <token>`. Returns **200** with
`{"authenticated": false, "user": null}` for a missing, malformed, expired or revoked
token — not 401, because this runs on every page load and an anonymous visitor is normal.

### `POST /api/auth/logout`

Revokes the presented token. Idempotent, always **204**, including for an unknown token.

The `user` object in every response carries `id`, `display_name`, `methods`, `created_at`
and `last_seen_at`. It deliberately does **not** carry the phone number, the Google
subject or the email: a client is told *which* methods an account uses, not the
identifiers behind them. There is also no assessment link to expose, because
`assessments` has no `user_id`.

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

---

# Update: multilingual endpoints and fields

## `GET /api/languages` (new)

Reports language support **with the evidence behind it**, computed from the live
database and the evaluation reports. It exists so the multilingual claim is
falsifiable rather than asserted by a row of buttons in the UI.

```json
{
  "languages": [
    {
      "language": "telugu",
      "code": "te",
      "display_name": "Telugu",
      "endonym": "తెలుగు",
      "selectable": true,
      "speech_locale": "te-IN",
      "interface": {
        "has_bundle": true,
        "translation_status": "project_authored_unreviewed",
        "is_reviewed": false,
        "translation_source": "strings.symptoms_detected supplied by the project supervisor; ..."
      },
      "terminology": {
        "variant_count": 9,
        "concepts_covered": 5,
        "matchable_concepts_total": 54,
        "concept_coverage_ratio": 0.0926,
        "by_verification": { "supervisor_validated": 9 },
        "attributed_variant_count": 9
      },
      "encoder_separation_margin": 0.2584,
      "assessments": { "detected_as": 3, "rendered_in": 3 }
    }
  ],
  "detection": { "method": "...", "mixed_status_counts": {}, "uncertain_below": 0.65 },
  "encoder": { "model": "sentence-transformers/LaBSE", "revision": "836121a0...", "note": "..." },
  "coverage_caveat": "Terminology coverage is the honest limit on regional-language support. ..."
}
```

`encoder_separation_margin` is `null` when `ml/reports/encoder_comparison.json` is
absent, and `note` then carries the command to generate it. No number here is
hardcoded.

## `POST /api/assessment` — new request field

```json
{
  "text": "గత మూడు నెలలుగా నా కాళ్లలో మంట మరియు తిమ్మిరి ఉంది.",
  "language": "telugu"
}
```

`language` is **optional** and overrides the **output** language only. Detection
still runs and is still reported, so an override never hides what the detector saw,
and the extracted concepts, retrieved evidence and decision are unchanged. Omit it
for automatic detection, which is the default in the UI.

Accepted values: `english`, `hindi`, `telugu`, `kannada`, `malayalam`, `tamil`. An
unrecognised value falls back to the detected language rather than failing.

## `language` response object — extended

```json
{
  "language": "mixed",
  "display_name": "Tamil + English",
  "primary_language": "tamil",
  "confidence": 0.7362,
  "is_uncertain": false,
  "is_mixed": true,
  "components": [
    { "language": "tamil",   "display_name": "Tamil",   "share": 0.6216 },
    { "language": "english", "display_name": "English", "share": 0.3784 }
  ],
  "requested_language": null,
  "reason": "62% of letters are Tamil with a further 38% Latin, indicating code-mixed text.",
  "script_profile": {
    "script_counts": { "tamil": 23, "latin": 14 },
    "script_ratios": { "tamil": 0.6216, "latin": 0.3784 },
    "dominant_indic_script": "tamil",
    "indic_ratio": 0.6216,
    "devanagari_characters": 0
  },
  "method": "script-ratio and function-word lexicon classifier"
}
```

Client guidance:

- **Render `display_name`, never `language`.** `language` may be `mixed`, which is a
  composition status and not something to show a user.
- `is_uncertain` is the signal to offer a manual language choice. It is set for
  short romanised input such as `"jalan"` (confidence 0.25), and deliberately *not*
  set for a single Indic-script word, where the script identifies the language.
- `script_profile` keeps `devanagari_characters` and `devanagari_ratio` for
  backwards compatibility with the pre-multilingual payload; prefer `script_counts`.

## `localized_output` response object (new)

The same assessment rendered in the user's language, assembled server-side from
canonical concepts. A client may ignore it entirely and localise itself from the
structured fields, which remain authoritative.

```json
{
  "language": "telugu",
  "locale": "te",
  "language_display": "Telugu",
  "translation_status": "project_authored_unreviewed",
  "is_reviewed_translation": false,
  "text_direction": "ltr",
  "headings": { "symptoms_detected": "విశ్లేషణలో గుర్తించిన లక్షణాలు", "...": "..." },
  "sections": {
    "symptoms": [
      {
        "concept_key": "symptom.burning",
        "label": { "text": "మంట", "label_language": "telugu", "is_fallback": false },
        "mention": "మంట",
        "confidence": 1.0,
        "is_negated": false,
        "is_uncertain": false,
        "entity_type": "SYMPTOM"
      }
    ],
    "symptoms_denied": [],
    "body_locations": [ "..." ]
  },
  "summary": {
    "language_display": "Telugu",
    "duration": "3 నెలలు",
    "duration_days": 91.31,
    "category_label": "న్యూరోపతి లక్షణ సూచికలు అనేకం కనిపించాయి",
    "score_summary": "13 లో 2 స్క్రీనింగ్ సూచికలు గుర్తించబడ్డాయి",
    "recommendation": "...",
    "recommendation_language": "english"
  },
  "disclaimer": "ఇది వైద్య నిర్ణయ సహాయం ... ",
  "disclaimer_en": "This is a research prototype ...",
  "notes": ["ఆంగ్లంలో చూపబడింది"]
}
```

Fields that carry honesty signals, and should be surfaced rather than dropped:

| Field | Meaning |
|---|---|
| `label.is_fallback` | No validated term exists in this language; the English label is shown. Mark it in the UI. |
| `label.label_language` | Which language the label is actually in. |
| `is_reviewed_translation` | `false` means no qualified translator reviewed the bundle. |
| `disclaimer_en` | Authoritative English disclaimer, present whenever the translation is unreviewed. Show alongside. |
| `notes` | Localised advisories, e.g. that some names are in English. |
| `recommendation_language` | Detailed clinical guidance exists in English and Hindi only; it is passed through untranslated. |

`sections` keys: `symptoms`, `symptoms_denied`, `body_locations`, `severity`,
`frequency`, `temporal_pattern`, `risk_factors`, `medical_history`, `red_flags`,
`aggravating_factors`, `relieving_factors`, `other`. Absent when empty.

`localized_output` may be `null` if the localisation layer fails; the structured
payload is still complete and authoritative. Presentation degrades, the assessment
does not.

## `GET /api/statistics` — new field

`assessments_by_output_language` alongside `assessments_by_language`. Two distinct
facts: what users typed (including the code-mixing rate) and which language they
read results in.

## `GET /api/assessment` — filter unchanged

`?language=` still filters on **detected** language.

---

# Update: input-method provenance

## `POST /api/assessment` — two more optional fields

```json
{
  "text": "मेरे पैरों में जलन और सुन्नपन है।",
  "language": "hindi",
  "input_method": "voice",
  "speech_language": "hi-IN"
}
```

| Field | Values | Default | Meaning |
|---|---|---|---|
| `input_method` | `text` \| `voice` | `text` | How the text reached the system |
| `speech_language` | BCP-47 tag | `null` | Dictation language the engine was asked to use |

Both are **provenance only**. A dictated transcript is analysed by exactly the same
pipeline as typed text — there is no voice-specific path — so neither field can
change the extracted concepts, retrieved evidence or decision. Verified by
`test_typed_and_dictated_text_produce_identical_clinical_output` and by
`ml/scripts/evaluate_input_methods.py`.

### `speech_language` is not the detected language

An easy and consequential confusion. `speech_language` is what the *recognition
engine was asked to transcribe*; `language.language` is what was actually *found in
the text*. They can legitimately differ, and detection wins:

```json
// request
{ "text": "My feet are burning.", "input_method": "voice", "speech_language": "te-IN" }

// response
{ "speech_language": "te-IN", "language": { "language": "english", ... } }
```

Asserted by `test_speech_language_is_not_the_detected_language`. A mis-set selector
must never mislabel an assessment.

### Validation

`speech_language` is shape-checked against a BCP-47 pattern. Deliberately permissive
about *which* tags are allowed — engines accept a wide, undocumented set and
rejecting a valid one would block a working language — but strict enough that the
field cannot carry arbitrary text:

| Value | Result |
|---|---|
| `hi-IN`, `te-IN`, `en`, `cmn-Hans-CN` | 201 |
| `not a tag!`, `<script>alert(1)</script>`, `../../etc/passwd` | 422 |

`speech_language` is stored **only** when `input_method` is `voice`. Sending it with
typed input stores `null`, because recording a dictation tag for text that was never
dictated would imply a recognition step that did not happen.

## Response — two more fields

```json
{ "input_method": "voice", "speech_language": "hi-IN" }
```

Also on `AssessmentSummary`, so the history list can show how each entry was
entered.

## `GET /api/statistics` — two more breakdowns

| Field | Contents |
|---|---|
| `assessments_by_input_method` | typed vs dictated volumes |
| `assessments_by_language_and_method` | e.g. `"hindi / voice"` — the cross-tab |

The cross-tab is the slice that answers "does spoken Telugu behave like typed
Telugu?"; neither marginal alone can show it. Both are empty until real assessments
exist — no placeholder figures.
