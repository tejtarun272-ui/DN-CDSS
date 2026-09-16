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
# Backend — 303 tests
cd backend && pytest -q
cd backend && pytest -q -m "not slow"     # skip real inference, fast feedback
cd backend && pytest -q --cov=app --cov-report=term-missing
cd backend && pytest tests/test_negation.py -v

# Frontend — 121 tests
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

---

# Update: multilingual tests and the hardcoding audit

## Counts

| Suite | Before | After |
|---|---|---|
| Backend pytest | 122 | **182** |
| Frontend vitest | 22 | **30** |

New backend file: `backend/tests/test_multilingual.py` (60 tests).
New frontend file: `frontend/src/lib/i18n.test.tsx` (8 tests).

## What the multilingual tests protect

Grouped by the property at risk, because that is more useful than a list of names.

**Script generalisation regressing to Devanagari-only.** `test_each_script_is_identified`,
`test_scripts_do_not_bleed_into_each_other` (Telugu U+0C00 and Kannada U+0C80 are
adjacent, so an off-by-one silently misclassifies one as the other),
`test_indic_text_survives_folding` (the folding rule list ends with
`[^a-z0-9 ] -> ""`, which erases any non-Latin script if the guard is script-specific).

**Detection honesty.** `test_confidence_is_never_a_constant` fails if confidence
becomes a fixed value. `test_short_latin_input_is_uncertain` and
`test_short_indic_input_is_confident` together assert the *asymmetry* is deliberate:
one romanised word is genuinely ambiguous, one Telugu word is not.

**Morphology safety.** `test_surface_form_is_always_retained` asserts the property
that makes approximate morphology safe — stripping only ever *adds* candidate forms.
`test_no_dangling_virama_except_where_valid` and `test_tamil_may_end_in_pulli`
assert the per-language virama rule.

**Terminology integrity.** `test_regional_variants_cite_a_source` enforces the
provenance guarantee over the loaded index, so it cannot be bypassed by editing YAML.
`test_variant_script_matches_its_characters` catches a mislabelled script, which is
otherwise a silent failure: per-script gating means the variant simply never matches.

**Localisation completeness.** `test_bundles_agree_with_the_reference_key_set`,
`test_every_language_carries_a_disclaimer`,
`test_unreviewed_translations_carry_the_english_disclaimer`.

**The language boundary.** `test_language_choice_changes_presentation_not_findings`
is the most important test in the suite: it submits English text, forces Tamil
output, and asserts the concept set is unchanged while presentation changes and
detection still reports English.

### A test that found a real bug

`test_unreviewed_translations_carry_the_english_disclaimer` failed on first run. The
loader required `disclaimer_en` only for bundles tagged `project_authored_unreviewed`,
so the Hindi bundle — tagged `project_authored`, also unreviewed — shipped without
the English fallback for safety-critical text. Fixed by deriving the rule from
`is_reviewed` rather than matching one status string, which makes it hold for every
non-reviewed status including ones added later.

## Frontend i18n tests

Structural rather than linguistic, since asserting on translation quality is not
something a unit test can do:

- every locale defines exactly the reference key set, and no value is empty
- **placeholders match the English original** — a dropped `{count}` renders a
  sentence with a missing number, which no type system catches
- endonyms exist and are distinct, so the selector cannot show duplicates
- a missing key falls back to English rather than leaking a raw path into the UI
- an explicit user choice stops automatic following of the detected language

## Anti-hardcoding audit

```bash
bash scripts/audit_hardcoding.sh
```

Ten checks, exits non-zero on failure so it is usable in CI:

| # | Check |
|---|---|
| 1 | No language names in executable code in `decision`, `knowledge`, `explain` |
| 2 | No `if language == "..."` branches anywhere in `backend/app` |
| 3 | No bare confidence literals |
| 4 | No numeric score comparisons in the decision engine |
| 5 | Devanagari Unicode ranges appear only in the script table |
| 6 | No language-name switch statement in the frontend |
| 7 | No concept keys hardcoded in the decision engine |
| 8 | Locale bundles complete, with disclaimers and English fallbacks |
| 9 | Every attributed terminology variant cites a source |
| 10 | Frontend locale files match the reference key set |

Check 1 uses Python's `tokenize` (`scripts/_audit_language_names.py`) rather than a
regex, because a regex cannot distinguish a docstring from code — and that
distinction is the entire point. A comment explaining why a Tamil form must not be
labelled `telugu` is documentation the project wants; a branch on language in the
decision engine is not.

### What the audit caught

Running it surfaced two genuine issues that the test suite did not:

1. **`explain/builder.py` had Hindi-specific user-facing text** — "Devanagari
   digits", "Hindi and romanised Hindi words are split by...", and a title rendering
   the raw `mixed` status. A Tamil user would have read an explanation about Hindi.
   Now script-general, with the title showing "Tamil + English".
2. **A bare `confidence=1.0` in `temporal.py`.** Legitimate — it is a deterministic
   substring match against a configured phrase, so there is nothing to be uncertain
   about — but indistinguishable from an invented score at the call site. Replaced
   with a named, documented `EXACT_PHRASE_CONFIDENCE`.

Current state: **all 10 checks pass.**

## Running everything

```bash
cd backend && ../.venv/bin/python -m pytest -q     # 182
cd frontend && npm test && npx tsc --noEmit && npm run build
bash scripts/audit_hardcoding.sh
python scripts/acceptance_multilingual.py --base-url http://localhost:8010
python ml/scripts/evaluate_cross_language.py
```

---

# Update: voice and Unicode tests

## Counts

| Suite | Before | After |
|---|---|---|
| Backend pytest | 182 | **211** |
| Frontend vitest | 30 | **64** |
| Audit checks | 10 | **14** |

New files: `frontend/src/lib/speech.test.ts` (20),
`frontend/src/components/VoiceInput.test.tsx` (14), plus
`TestInputMethodProvenance` and `TestUnicodePreservation` in
`backend/tests/test_multilingual.py` (29).

## Testing voice without a microphone

Real dictation cannot be unit-tested: it needs a microphone, a network service and a
human speaking. Rather than skip it or fake a pass, the boundary is drawn
deliberately:

**Tested with a stubbed engine** — the *contract* with the Web Speech API:

- the selected language reaches `recognition.lang` as the right BCP-47 tag
- `continuous` and `interimResults` are both enabled
- interim text is displayed but **never** passed upward as a transcript
- each of six error classes produces its own distinct message
- `aborted` does **not** surface as an error, since it is what Stop produces
- **no failure path fabricates a transcript**
- the language selector locks while listening
- absence of the API is reported and the control hidden

**Tested against the real API** — that a transcript behaves like typed text:

- identical clinical output for identical text submitted both ways
- provenance recorded correctly, and `speech_language` stored only for voice
- a dictation tag never overrides text-based detection
- malformed tags rejected

**Not tested, and stated as such** — per-language dictation accuracy in real
browsers. `docs/VOICE_INPUT.md` carries the manual procedure.

## The regression under guard

`sets the engine language from the selected language, not the interface locale` is
the test that pins the original bug. Dictation language previously came from the UI
locale, so a user reading English could not dictate Telugu. The audit reinforces it
structurally by grepping for `recognition.lang` being assigned from `locale`.

## Unicode tests

`TestUnicodePreservation` asserts, for all six validated sentences:

- `input_text` is returned **byte-exact**, not merely equivalent
- no `?` or U+FFFD is introduced
- both scripts survive in code-mixed input
- entity offsets index the **original** string, so highlighting is correct
- validation rejects only on length: a one-character Kannada input and a
  one-character Latin input fail with the identical error code

That last one is the important one. It proves rejection is never script-dependent,
which is what a whitelist regression would look like.

## New audit checks

| # | Check |
|---|---|
| 8a | No hardcoded recognition language (`\.lang = 'hi-IN'`) |
| 8b | Recognition language not bound to the interface locale |
| 8c | No literal string passed into the transcript path |
| 8d | No example text injected on a speech failure path |

Check 8b is scoped to `recognition.lang` specifically. `document.documentElement.lang`
*should* follow the interface locale — it drives screen readers and font selection —
so an unscoped grep produced a false positive and was narrowed.

## New evaluation script

```bash
python ml/scripts/evaluate_input_methods.py --base-url http://localhost:8010
```

Reports cross-method consistency and transcription-perturbation tolerance to
`ml/reports/input_method_evaluation.json`. Current: identical clinical output for all
six languages, provenance correct, 2 of 3 perturbations still grounding.
