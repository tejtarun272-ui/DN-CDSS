# Database

PostgreSQL 17. Schema managed by Alembic. SQLAlchemy 2.0 declarative models in
`backend/app/db/models.py`.

## 1. Schema overview

14 tables in two groups.

**Reference data** — exists before any user interaction, populated from
`knowledge/*.yaml` by the loader:

| Table | Rows (default corpus) | Purpose |
|---|---|---|
| `model_versions` | grows | one row per unique (role, model, revision, config fingerprint) |
| `knowledge_documents` | 25 | traceable knowledge items with mandatory provenance |
| `knowledge_chunks` | 36 | embedded retrievable passages |
| `terminology_concepts` | 78 | the clinical concept vocabulary |
| `terminology_variants` | 486 | Hindi/Hinglish/English surface forms with embeddings |
| `decision_rulesets` | 1 active | versioned methodology as JSON |

**Per-assessment data** — written by one pipeline run:

| Table | Purpose |
|---|---|
| `assessments` | the run: input, language, timings, provenance |
| `assessment_entities` | every extracted mention with offsets and score components |
| `assessment_symptoms` | deduplicated symptom-level view with aggregated attributes |
| `assessment_risk_factors` | detected risk factors and medical history |
| `model_predictions` | raw-ish transformer output per stage |
| `retrieval_results` | retrieved chunks with scores and originating query |
| `assessment_decisions` | engine output with full component breakdown |
| `assessment_explanations` | ordered reasoning trace |

## 2. Relationships

```
decision_rulesets ──┐
model_versions ─────┤
                    ├──< assessments >──┬──< assessment_entities >── terminology_concepts
                    │                   ├──< assessment_symptoms  >── terminology_concepts
                    │                   ├──< assessment_risk_factors >── terminology_concepts
                    │                   ├──< model_predictions
                    │                   ├──< retrieval_results >──┬── knowledge_chunks
                    │                   │                          └── knowledge_documents
                    │                   ├──< assessment_decisions
                    │                   └──< assessment_explanations
knowledge_documents ──< knowledge_chunks
terminology_concepts ──< terminology_variants
```

**Cascade policy.** Children of `assessments` use `ON DELETE CASCADE`, so deleting an
assessment removes its analysis completely — needed for the delete endpoint and for
data minimisation.

References to *reference data* use `ON DELETE SET NULL`. Re-ingesting the knowledge
base must never destroy assessment history; a stored assessment keeps its own copies
of the labels and scores it displayed.

## 3. Design decisions

### Identity is separate from clinical data

This schema originally had no `users` table, on the reasoning that an unused one would
be dead schema and would invite storing personal data the research design does not
need.

Sign-in was subsequently required, so four identity tables now exist: `users`,
`user_identities`, `auth_sessions` and `otp_challenges` (revision `589bf19fbc14`, see
`AUTHENTICATION.md`). The earlier claim is therefore obsolete and is replaced here
rather than left to mislead.

**What did not change is the part that mattered.** `assessments` has **no `user_id`
column**, and no clinical table references an account. Signing in controls who may use
the application; it does not attach a person to their symptom description. So an
assessment is still pseudonymous free text plus timestamps, and turning sign-in on does
not convert the corpus into identified health data.

That property is enforced, not merely intended. One test scans `Assessment.__table__`
for any column mentioning a user or an account; another scans every module in
`app/auth/` for imports of a clinical model. Both fail loudly, because a join like that
is easy to add for convenience and expensive to discover later.

The identity tables are also inert unless `AUTH_ENABLED=true`. The migration creates
them regardless — schema and feature flags are separate concerns, and a migration that
branched on runtime configuration would make the database shape depend on when it
happened to be run.

### Portable column types

| Concept | Type chosen | Why not the obvious alternative |
|---|---|---|
| Primary key on `assessments` | `Uuid` | sequential integers leak how many assessments exist and allow trivial enumeration |
| Structured payloads | `JSON` | `JSONB` is PostgreSQL-only; the test suite runs on SQLite |
| Embeddings | `LargeBinary` (`float32` bytes) + `embedding_dim` | `pgvector` adds an extension dependency for no benefit at 36 chunks |
| Timestamps | `DateTime(timezone=True)`, `server_default=func.current_timestamp()` | `func.now()` renders literally as `now()` in DDL, which SQLite cannot execute |

That last row was a real bug: the first migration emitted `DEFAULT now()` and every
insert failed on SQLite with `unknown function: now()`. `CURRENT_TIMESTAMP` is
standard SQL and works on both.

Running the suite on SQLite continuously verifies this portability rather than letting
it rot.

### Embeddings carry their model

Every `knowledge_chunks` and `terminology_variants` row records `embedding_model` and
`embedding_dim`. The retriever refuses to build an index from vectors produced by a
different model, and the terminology cache key includes the concept model so switching
encoders forces a rebuild. Mixing vector spaces produces plausible nonsense rather
than an error, so it is blocked structurally.

### Raw model output stored separately from the conclusion

`model_predictions` keeps what the model said; `assessment_decisions` keeps what the
engine concluded. Separating them means the decision engine can be re-run offline over
stored model output during evaluation, without re-running inference.

### Decision components persisted, not recomputed

`assessment_decisions.components` stores the full per-indicator breakdown. The
explanation shown for a historical assessment is reconstructed from persisted numbers,
not recomputed by possibly-changed code.

## 4. Indexes and constraints

Indexes exist where the application actually queries:

- `assessments`: `created_at` (history ordering), `detected_language`, `status`,
  `input_text_sha` (duplicate detection), `config_fingerprint`, composite
  `(created_at, status)`;
- `assessment_entities`: composite `(assessment_id, entity_type)`, `concept_key` for
  frequency aggregation;
- `retrieval_results`: composite `(assessment_id, rank)`;
- `knowledge_documents`: composite `(category, is_active)`;
- `terminology_variants`: composite `(normalized_form, language)`.

Constraints:

- `length(input_text) > 0` — portable across PostgreSQL and SQLite (`char_length` is
  not);
- `char_end >= char_start` on entity spans;
- unique `(assessment_id, concept_key)` on symptoms and risk factors, enforcing
  deduplication in the schema rather than only in code;
- unique `(document_id, chunk_index)`, `(concept_id, surface_form)`,
  `(ruleset_key, version)`, one decision per assessment;
- naming convention on all constraints (`backend/app/db/base.py`) so Alembic can emit
  reversible `DROP CONSTRAINT` statements.

## 5. Migrations

```bash
cd backend
alembic upgrade head            # apply
alembic downgrade -1            # roll back one
alembic current                 # show applied revision
alembic history --verbose       # full history
alembic revision --autogenerate -m "describe the change"
alembic upgrade head --sql      # emit SQL without connecting
```

The URL comes from **application settings**, not `alembic.ini`, so migrations and the
app can never target different databases. `render_as_batch` is enabled for SQLite,
which cannot `ALTER` columns in place.

Always review an autogenerated migration before applying it — Alembic misses type
changes and server-default changes in some cases.

## 6. Useful queries

```sql
-- Which indicators fire most often?
SELECT component->>'key' AS indicator, COUNT(*) AS fired
FROM assessment_decisions, jsonb_array_elements(components::jsonb) AS component
WHERE (component->>'fired')::boolean
GROUP BY 1 ORDER BY 2 DESC;

-- Symptom frequency, excluding denied mentions
SELECT concept_key, label_en, COUNT(*) AS n
FROM assessment_symptoms WHERE NOT is_negated
GROUP BY 1, 2 ORDER BY 3 DESC;

-- Negation rate
SELECT ROUND(AVG(CASE WHEN is_negated THEN 1.0 ELSE 0.0 END), 4)
FROM assessment_entities;

-- Where does latency go?
SELECT key AS stage, ROUND(AVG(value::numeric), 2) AS mean_ms
FROM assessments, jsonb_each_text(stage_timings_ms::jsonb)
GROUP BY 1 ORDER BY 2 DESC;

-- Results attributable to a specific configuration
SELECT config_fingerprint, COUNT(*), MIN(created_at), MAX(created_at)
FROM assessments GROUP BY 1;

-- Which sources actually get retrieved?
SELECT d.source_organization, COUNT(*) AS times_retrieved
FROM retrieval_results r JOIN knowledge_documents d ON d.id = r.document_id
GROUP BY 1 ORDER BY 2 DESC;
```

Connect with:

```bash
docker exec -it dncdss-db psql -U dncdss -d dncdss
```

## 7. Operational notes

**Connection pooling.** `pool_pre_ping=True` verifies a pooled connection before
handing it out; without it a database restart leaves the pool full of dead sockets.
`pool_recycle=1800` avoids server-side idle timeouts.

**Graceful degradation.** `session_scope` and `get_session` translate SQLAlchemy's
`OperationalError` into `DatabaseUnavailableError`, which becomes HTTP 503 with an
actionable message rather than a 500 with a traceback.

**Extensions.** `database/init/01_init.sql` creates `pg_trgm` and `unaccent`. No
schema objects are created there — Alembic is the single source of truth for tables.

**Backup.**

```bash
docker exec dncdss-db pg_dump -U dncdss -d dncdss -Fc > backup.dump
docker exec -i dncdss-db pg_restore -U dncdss -d dncdss --clean < backup.dump
```

Reference data does not need backing up — it is reproducible from `knowledge/` with
`python scripts/init_knowledge.py`. Assessment data is the part that cannot be
regenerated.

---

# Update: multilingual columns

Two additive migrations. Both were checked against a populated database, and the 11
pre-existing assessment rows survived intact.

## `e493e0058543` — terminology provenance

| Column | Type | Notes |
|---|---|---|
| `terminology_variants.verification` | `varchar(32)` NOT NULL | `supervisor_validated` \| `published_instrument` \| `project_authored` \| `unverified` |
| `terminology_variants.verification_source` | `text` NULL | required when `verification` is one of the attributed levels |

Two implementation notes worth recording:

**Autogenerate produced a migration that cannot run on real data.** It emitted a
`NOT NULL` column with no `server_default`, which fails on a populated table. Fixed
by backfilling via `server_default="unverified"` in the same statement, then dropping
the default so a future insert must supply the value explicitly rather than silently
claiming "unverified".

**SQLite has no `ALTER COLUMN`.** The test suite runs on SQLite, so dropping the
default is guarded by a dialect check. Emulating it with batch mode would rebuild the
table for no benefit, since tests always write the column explicitly.

## `effb4cab3fbf` — assessment output language

| Column | Type | Notes |
|---|---|---|
| `assessments.output_language` | `varchar(24)` NULL, indexed | language the result was rendered in |
| `assessments.requested_language` | `varchar(24)` NULL | set only when the caller overrode it |

`output_language` is distinct from `detected_language` and both are needed: code-mixed
input detects as `mixed` but renders in its dominant component, and a caller may
override the output. The research dashboard reports both, so neither the code-mixing
rate nor the language users actually read results in is hidden.

Existing rows keep `NULL`, which is the truthful value — those assessments predate
multilingual output. The API treats `NULL` as "fall back to the detected language",
so historical rows still render.

## `script_profile` JSON, extended

The column was already `JSON`, so no migration was needed. It now carries the
language composition:

```json
{
  "script_counts":   { "tamil": 23, "latin": 14 },
  "script_ratios":   { "tamil": 0.6216, "latin": 0.3784 },
  "dominant_indic_script": "tamil",
  "indic_ratio": 0.6216,
  "primary_language": "tamil",
  "is_mixed": true,
  "is_uncertain": false,
  "components": [
    { "language": "tamil",   "share": 0.6216 },
    { "language": "english", "share": 0.3784 }
  ],
  "devanagari_characters": 0,
  "devanagari_ratio": 0.0
}
```

Storing the composition rather than recomputing it is deliberate: it keeps a `GET`
byte-identical to the `POST` that created it, and means the rendering of an old
assessment cannot drift as the detector evolves. The legacy `devanagari_*` keys are
retained so pre-multilingual payloads stay readable.

## Embedding dimensions

`terminology_variants.embedding_dim` and `knowledge_chunks.embedding_dim` are now
768 (LaBSE) rather than 384. `embedding_model` is stored per row, so a mismatch after
a model change is always detectable rather than silently wrong — the loader re-embeds
on mismatch.
