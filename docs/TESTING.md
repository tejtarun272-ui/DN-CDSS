# Testing

## Strategy

Two principles shape the suite.

**Nothing important is mocked.** The acceptance tests run real transformer inference,
real retrieval over the ingested knowledge base, and real database writes. A suite that
mocks the thing under test proves only that the mocks agree with each other.

**The deterministic part is tested exhaustively; the stochastic part is measured.**
`decision/engine.py` is a pure function, so its clinical logic gets 30+ direct
assertions. Extraction depends on a neural model, so it is tested for *properties*
(offsets valid, negation respected, no fabricated concepts) and *measured* with held-out
data by the evaluation scripts.

## Running

```bash
# Backend — 122 tests
cd backend && pytest -q
cd backend && pytest -q -m "not slow"     # skip real inference, fast feedback
cd backend && pytest -q --cov=app --cov-report=term-missing
cd backend && pytest tests/test_negation.py -v

# Frontend — 22 tests
cd frontend && npm test
cd frontend && npm run test:coverage
cd frontend && npm run typecheck
```

Current state: **122 backend + 22 frontend, all passing.**

## Backend isolation

`backend/tests/conftest.py`:

- **File-backed SQLite per session**, not the development PostgreSQL. The suite must
  pass on a machine with no database running, and must never touch real assessment data.
  It also continuously verifies that the ORM layer stays dialect-neutral (portable
  `JSON`, `Uuid`, `LargeBinary`) instead of letting that rot.
- **Schema created by Alembic**, not `create_all`. Migrations are therefore exercised on
  every run — which is how the `func.now()` incompatibility with SQLite was caught
  before it reached anyone.
- **Session-scoped seeding.** Terminology, corpus and ruleset are ingested once;
  embedding 486 variants takes a few seconds and the content is read-only for tests.
- **`fetch` is stubbed by default** in the frontend suite, so no test can accidentally
  depend on a running server.

## What each suite covers

### `test_nlp_normalization.py` (33 tests)

Normalisation, tokenisation, language ID, duration parsing.

Notable:

- `test_offset_map_recovers_original_text` brute-forces every span up to length 6 across
  five inputs. This is the invariant that makes UI highlighting correct.
- `test_nukta_is_folded_on_loan_consonants` — regression guard for the bug where all
  eight nukta mappings were silently skipped because Unicode refuses to compose them.
- `test_retroflex_flap_nukta_is_preserved` — the opposite guard: `ड़`/`ढ़` are distinct
  phonemes and must **not** be folded.
- `test_devanagari_is_not_destroyed` — regression guard for the folder erasing all
  Devanagari.
- Duration parsing is parameterised across Hindi, Hinglish and English, including
  fraction words (`डेढ़` → 547.9 days) and vague expressions.

### `test_negation.py` (16 tests)

Deliberately detailed for its size, because a negation error *inverts* a clinical
finding.

- Hindi particle-after-object (`जलन नहीं है`) — the case forward-scanning NegEx misses.
- Contrast (`लेकिन`) terminates scope; coordination (`और`) does **not**.
- Pseudo-negation (`नहीं तो` = "otherwise") is ignored.
- Same coverage for Hinglish and English.
- Hedging (`शायद`) marks uncertainty, never negation.
- `test_scope_direction_is_declared` asserts the resource contains cues in **both**
  directions — if it only had `following`, Hindi negation would be undetectable.
- `test_negatable_entity_types_are_restricted` — a location cannot be negated.

### `test_decision_engine.py` (30 tests)

Pure-function testing of the clinical logic. No database, no model, no HTTP.

- Indicator firing, `location_required` blocking, negated-but-assessed accounting,
  confidence floor.
- Unscored MNSI items (4 and 10) fire but add zero points.
- Two concepts mapping to one item do not double count.
- Reverse-scored items fire on loss.
- The denominator is the full instrument maximum; unaddressed items counted separately.
- Empty input yields `insufficient_information` **and** wording that does not imply
  absence of disease.
- Band selection parameterised across score ranges.
- Red flags override the score-based recommendation; a negated red flag does not fire.
- `test_modifiers_never_change_the_score` — the score must map one-to-one onto items.
- Determinism, and order-independence of the entity list.
- Ruleset validation: an unknown predicate **raises**; a missing fallback rule raises.

### `test_api.py` (43 tests)

Contract, error handling and the end-to-end acceptance requirement.

`TestAcceptance::test_hindi_input_produces_a_complete_grounded_assessment` asserts the
brief's core requirement in one test: accepted, language identified, real subword tokens
present, expected concepts grounded, duration parsed to ~91 days, **offsets index the
submitted text**, evidence carries organisation and `http` URL, score with a larger
denominator and non-zero unaddressed count, all pipeline stages present in the
explanation, provenance populated, disclaimer present, and no diagnostic phrase anywhere
in the response.

Also covered:

- byte-identical POST/GET round-trip;
- Hinglish handled and correctly classified;
- negation respected end to end (burning excluded, numbness kept);
- red flag → `urgent_foot_assessment`;
- an unrelated symptom (`सिर में दर्द है`) yields **zero** indicators;
- reproducibility: same text twice gives the same conclusion and fingerprint;
- seven malformed-input variants → 422 with a safe message and **no traceback**;
- history filters, deletion cascade;
- **every** knowledge document has a traceable source (asserted over the whole corpus);
- terminology exposes `hi`, `hinglish` and `en` variants;
- reference-only concepts hidden by default;
- `model_info` honestly reports the untrained backend as unavailable;
- statistics never fabricate when empty;
- evaluation declares absent reports;
- no credential appears in any response body;
- CORS allows only configured origins.

### Frontend (22 tests)

`AssessmentPage.test.tsx` — validation below/above configured limits, that submitting
actually calls `POST /api/assessment`, `model_unavailable` surfacing the remediation
command, that clicking an example fills the textarea **without** bypassing analysis, and
graceful absence of voice input when unsupported.

`AnalysisPage.test.tsx` — score rendered with its denominator, unaddressed count shown
with "not counted as no", no diagnostic language anywhere in the DOM, mentions
highlighted via offsets, negated symptoms shown as denied rather than dropped, evidence
with source and `rel="noopener"`, honest empty state when nothing passed the threshold,
error state with retry, reproducibility record visible.

`format.test.ts` — duration formatting across magnitudes (a 3-month history must not
render as "3 days"), and that evidence-strength classes never use a red alert colour,
because the score is an indicator count and not a danger rating.

## Deliberate gaps

| Not tested | Why |
|---|---|
| Browser end-to-end (Playwright) | the API acceptance tests plus component tests cover the same paths; a browser runner is the natural next addition |
| Load / concurrency | single-user research deployment |
| The supervised NER backend | requires a trained artefact; the code path is exercised only through its unavailability reporting |
| Alembic downgrade path | upgrade is tested every run; downgrade is not |

## Adding tests

- **Clinical logic** → `test_decision_engine.py`, using the `entity()` helper. No
  database needed.
- **Language handling** → `test_nlp_normalization.py` or `test_negation.py`. Parameterise
  across Hindi, Hinglish and English.
- **API contract** → `test_api.py`. Mark `@pytest.mark.slow` if it triggers inference.
- **UI** → colocate `*.test.tsx`, use `renderWithProviders` from `src/test/utils.tsx`.
  It includes `MetaProvider` — without it `useMeta()` silently returns fallbacks and a
  test asserting on a configured limit passes for the wrong reason.

Two conventions worth keeping:

**Never hardcode `/api`** — use the `api` fixture, which reads `API_PREFIX`.

**Assert on error `code`, not message text.** Codes are contract; messages are wording.
