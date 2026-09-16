# Learning guide

A graded path through this codebase. Each level states the concept, why it exists
*here*, which files to read, a command to run, what you should see, and the viva
questions that level prepares you for.

Work through it in order. Levels 1–5 take an afternoon each; 6–9 are the research
core and deserve more time.

---

## Level 1 — Python, FastAPI and configuration

**Concept.** A web API is a thin translation layer: parse a request, delegate, shape a
response. Configuration is validated data, not scattered literals.

**Why it matters here.** Route handlers in this project are deliberately boring — 10
to 20 lines. All the interesting work is in services and the pipeline, which is what
lets the same logic be driven from scripts and tests without HTTP.

**Read.**
- `backend/app/core/config.py` — the whole configuration surface, one `Settings` class
- `backend/app/api/routes/assessment.py` — how thin a handler should be
- `backend/app/main.py` — app factory, middleware, exception handlers

**Run.**
```bash
cd backend && python -c "
from app.core.config import get_settings
s = get_settings()
print(s.app_name); print(s.redacted_database_url()); print(s.resource_fingerprint())"
```

**Expect.** The app name, a database URL with the password replaced by `***`, and a
16-character fingerprint.

**Understand.**
- `@lru_cache` makes `get_settings()` a singleton, so `.env` is parsed once.
- Pydantic validation means a bad threshold fails at **boot** with a clear message,
  not silently at inference time.
- `redacted_database_url()` exists because configuration is echoed by `/api/health`
  and a password must never reach a response body.
- `resource_fingerprint()` hashes only settings that can change *results* — not hosts
  or ports — so the same fingerprint on two machines means the same science.

**Viva.** Why centralise configuration? What breaks if `EXTRACTION_MIN_SIMILARITY`
lives in three files? Why is the fingerprint not just a hash of the whole settings
object?

---

## Level 2 — NLP fundamentals and text normalisation

**Concept.** Before any model sees text, it must be canonicalised — and canonicalising
destroys the correspondence to what the user typed unless you track it.

**Why it matters here.** The UI highlights the exact substring the model reacted to.
That is only possible because normalisation carries an **offset map**.

**Read.**
- `knowledge/linguistics/normalization.yaml` — every rule, as data
- `backend/app/nlp/normalizer.py` — `normalize_text`, `NormalizedText.to_original_span`

**Run.**
```bash
cd backend && python -c "
from app.core.config import get_settings
from app.nlp.resources import get_linguistic_resources
from app.nlp.normalizer import normalize_text
r = get_linguistic_resources()
n = normalize_text('मेरे  पैरों  में  ३  महीने  से  जलन', r.normalization)
print(repr(n.text))
p = n.text.index('जलन')
print('maps back to:', repr(n.original_slice(p, p+3)))"
```

**Expect.** Collapsed whitespace, `३` → `3`, and `जलन` mapping back to `'जलन'` in the
original.

**Understand.** Why NFC. Why zero-width characters must be removed (they survive
copy-paste and split tokens invisibly). Why the offset map is a list of source indices
rather than a diff.

**Viva.** What would break without the offset map? Walk through normalising
`"पैरों   में  जलननननन"` character by character.

---

## Level 3 — Tokenisation, two kinds

**Concept.** Word tokenisation and subword tokenisation are different jobs.

**Why it matters here.** Word tokens drive candidate-span generation and negation
scoping. Subword tokens are what the transformer actually reads. Confusing them
produces candidate spans that are meaningless fragments.

**Read.**
- `backend/app/nlp/normalizer.py` — `tokenize`, `content_tokens`
- `backend/app/nlp/encoder.py` — `tokenize_preview`

**Run.**
```bash
python ml/scripts/compare_encoders.py 2>&1 | grep -A3 "tokenisation"
```

**Expect.** MuRIL keeping `जलन`, `raat`, `pair` whole; MiniLM splitting `raat` into
`▁ra` + `at`.

**Understand.** Why a Devanagari-aware tokenizer matters. Why stopwords are excluded
from span *boundaries* but allowed in the interior (multi-word variants like
`गरम ठंडा पता नहीं चलता` contain function words).

**Viva.** Why not feed the transformer's subword tokens to the grounder directly?

---

## Level 4 — Transformers and embeddings

**Concept.** A sentence encoder maps text to a vector; cosine similarity in that space
approximates semantic similarity. **Whether it does depends entirely on how the model
was trained.**

**Why it matters here.** This is the single most important empirical finding in the
project.

**Read.**
- `backend/app/nlp/encoder.py` — lifecycle, pooling, `inference_mode`
- `ml/scripts/compare_encoders.py` — the experiment
- [`TRANSFORMER.md`](TRANSFORMER.md)

**Run.**
```bash
python ml/scripts/compare_encoders.py
```

**Expect.**
```
MiniLM  separation margin = +0.2701   usable: YES
MuRIL   separation margin = +0.0003   usable: NO
```

**Understand.** MuRIL places *everything* at ~0.994 cosine — `जलन` vs `सिरदर्द` scores
0.998. That is **anisotropy** (representation degeneration) in raw masked-LM
embeddings: vectors occupy a narrow cone, so cosine carries almost no information. No
threshold can separate 0.9942 from 0.9939.

Yet MuRIL's tokenizer is clearly better for Hindi. So: MiniLM for zero-shot
similarity, MuRIL for supervised fine-tuning where the model learns its own boundary.

**Viva.** What is anisotropy and why does contrastive training fix it? Why is MuRIL
still in the project? If you had to use MuRIL for similarity, what would you do?
(Whitening, or fine-tune with a contrastive objective.)

---

## Level 5 — Hindi and Hinglish specifics

**Concept.** Language-specific engineering is not optional. Standard clinical NLP
components assume English word order and Latin script.

**Why it matters here.** Hindi is SOV; the negation particle follows the object it
negates. Forward-scanning NegEx — the standard algorithm — misses **every** Hindi
negation, and a missed negation *inverts* a clinical finding.

**Read.**
- [`HINDI_NLP.md`](HINDI_NLP.md) — read this one properly
- `knowledge/linguistics/negation.yaml` — cues with `scope: preceding | following`
- `backend/app/nlp/negation.py`

**Run.**
```bash
cd backend && pytest tests/test_negation.py -v
```

**Expect.** All pass, including `test_particle_after_the_object_is_detected` and
`test_coordination_keeps_both_findings_in_scope`.

**Understand.** Why `लेकिन` terminates a scope but `और` must **not**
(`जलन और सुन्नपन नहीं है` denies both). Why only `SYMPTOM`, `RED_FLAG`, `RISK_FACTOR`
and `MEDICAL_HISTORY` are negatable. Why the nukta cannot be handled by a
single-character map (Unicode composition exclusion). Why `ड़`/`ढ़` are excluded from
nukta folding.

**Viva.** Draw the negation scope for `पैरों में जलन नहीं है लेकिन सुन्नपन है`.
Why is hedging (`शायद`) not negation?

---

## Level 6 — Clinical entity extraction

**Concept.** Entity linking: find candidate spans, score them against a concept
vocabulary, resolve conflicts.

**Why it matters here.** This is where most of the engineering effort went, and every
scoring factor exists because of a *measured* false positive.

**Read.**
- `backend/app/nlp/extraction.py` — the whole file
- [`NLP_PIPELINE.md`](NLP_PIPELINE.md) — the bug log

**Run.**
```bash
python ml/scripts/evaluate_ner.py --split dev
```

**Expect.** Around strict F1 0.906, relaxed 0.955, negation accuracy 1.000.

**Understand the scoring function and why each term exists.**

```
score = (w_emb·cosine + w_orth·dice) × variant_weight × length_factor × alignment
```

| Term | Removed which false positive |
|---|---|
| `length_factor` | `"pair"` → `barefoot_walking` (via `"nange pair"`) |
| `alignment` | `"pair chalta"` → `amputation` (via `"pair kat gaya"`) |
| cross-script policy | `"रहती"` → `nocturnal` (via `"raat mein"`) |
| span margin | `"pair"` being foot *and* bilateral *and* barefoot at once |

**Viva.** Why fuse two channels instead of one? Why is cross-script matching disabled
by default, and what does that cost? What is the difference between strict and relaxed
matching, and which matters more downstream?

---

## Level 7 — Vector retrieval and RAG

**Concept.** Dense retrieval: embed documents, embed a query, rank by cosine.

**Why it matters here.** Retrieval supplies the *cited evidence*. Its failure mode is
not "no answer" but "plausible-looking irrelevant citation", which is worse.

**Read.**
- `backend/app/knowledge/retriever.py`
- `backend/app/knowledge/loader.py` — `chunk_text`

**Run.**
```bash
python ml/scripts/evaluate_retrieval.py --split test
```

**Expect.** Hit rate 1.000, MRR ~0.844, precision@6 ~0.411.

**Understand.** Why **multi-query** (one description mentioning three symptoms averages
into a vector matching nothing). Why **Reciprocal Rank Fusion** rather than score
averaging (cosine values from different query lengths are not comparable; RRF needs
only ranks). Why exact NumPy search beats FAISS at 36 chunks. Why the retriever
**refuses** to mix embedding models.

**Viva.** Why is precision@6 low while MRR is high, and which is the honest headline?
What is distant supervision, and what is wrong with it here?

---

## Level 8 — Deterministic decision support

**Concept.** Clinical logic must be explicit, versioned, auditable and testable — not
learned, and not left to a language model.

**Why it matters here.** `engine.py` contains no symptom names. Grep it for "burning":
nothing. The clinical content lives in YAML.

**Read.**
- `knowledge/rules/decision_rules.yaml` — read the `methodology` block first
- `backend/app/decision/engine.py`
- [`DECISION_SUPPORT.md`](DECISION_SUPPORT.md)

**Run.**
```bash
cd backend && pytest tests/test_decision_engine.py -v
python ml/scripts/evaluate_decision.py --split test --mode both
```

**Expect.** All engine tests pass; gold mode reports indicator F1 1.000, band accuracy
1.000 and `determinism PASS`.

**Understand.** Why gold mode and pipeline mode measure different things. Why
`max_assessable_score` is the full instrument maximum rather than "items we assessed".
Why unaddressed items are reported separately and never counted as "no". Why an
unknown predicate **raises** instead of evaluating false.

**Viva.** Why not train a classifier to predict the risk band? Why is silence not a
negative answer? Where do the numbers 4 and 7 come from, and what do you claim when a
score reaches 4?

---

## Level 9 — Research evaluation

**Concept.** A measurement is only meaningful with a stated protocol, a stated data
provenance, and stated limitations.

**Why it matters here.** The dataset is author-constructed. Every report says so.

**Read.**
- [`EVALUATION.md`](EVALUATION.md) — especially the section on what the numbers do not
  mean
- `ml/scripts/_common.py` — split assignment, `prf`
- `ml/data/raw/constructed_examples.yaml` — the provenance header

**Run.**
```bash
python ml/scripts/build_dataset.py --validate-concepts
for s in test dev train; do python ml/scripts/evaluate_ner.py --split $s; done
python ml/scripts/evaluate_robustness.py --split all
```

**Expect.** Test > dev > train on strict F1 — and you should be able to explain why
that ordering is *suspicious* rather than good news.

**Understand.** Splits are assigned by hashing the example id, so they are stable as
the dataset grows and need no stored seed. Thresholds were tuned while inspecting
`test`, so `dev` is the more honest number — this is stated in the docs rather than
hidden.

**Viva.** Why is your test score higher than your train score? What is the single
biggest threat to the validity of these numbers? What would a proper clinical
validation require?

---

## Level 10 — React and modern frontend

**Concept.** Server state is not UI state. A data-fetching library exists to manage
loading, error, empty and stale states.

**Why it matters here.** Every data surface renders exactly one of loading / error /
empty / content. A research tool that silently shows nothing is indistinguishable from
a broken one.

**Read.**
- `frontend/src/lib/api.ts` — typed errors, `AbortSignal` timeouts
- `frontend/src/components/States.tsx` — error codes mapped to remediation commands
- `frontend/src/components/DecisionPanel.tsx` — where presentation carries clinical meaning
- `frontend/src/components/HighlightedText.tsx` — offset-based highlighting

**Run.**
```bash
cd frontend && npm test && npm run typecheck
```

**Expect.** 22 tests pass; no type errors.

**Understand.** Why the score is *always* rendered as `n / max` with the unaddressed
count beside it. Why evidence-strength badges use one hue rather than a red/amber/green
traffic light. Why the frontend reads its disclaimer from `/api/meta` instead of
holding a copy.

**Viva.** Where does the frontend make a clinical decision? (Nowhere — and you should
be able to demonstrate that.)

---

## Level 11 — PostgreSQL and data modelling

**Concept.** Schema encodes invariants. Migrations make schema reproducible.

**Read.**
- `backend/app/db/models.py` — read the module docstring
- [`DATABASE.md`](DATABASE.md)

**Run.**
```bash
cd backend && alembic current && alembic history --verbose | head -20
docker exec -it dncdss-db psql -U dncdss -d dncdss -c "\dt"
```

**Understand.** Why UUID primary keys on `assessments`. Why portable `JSON` instead of
`JSONB`. Why `func.current_timestamp()` and not `func.now()` (SQLite cannot execute
`now()` in DDL — a real bug that the test suite caught). Why cascade on assessment
children but `SET NULL` on reference data. Why there is **no** `users` table.

**Viva.** Why are embeddings stored as bytes rather than in a vector column? Why does
each embedding row record which model produced it?

---

## Level 12 — Testing

**Concept.** Tests document intent and prevent regression. A test that mocks the thing
under test proves only that the mock agrees with itself.

**Read.**
- `backend/tests/conftest.py` — the isolation strategy
- `backend/tests/test_api.py::TestAcceptance` — the end-to-end requirement as a test

**Run.**
```bash
cd backend && pytest -q                 # 122 tests
cd backend && pytest -q -m "not slow"   # skips real inference
cd frontend && npm test                 # 22 tests
```

**Understand.** Why the suite runs on SQLite (must pass with no database server, and
continuously proves the ORM stays dialect-neutral). Why the schema is created by
**Alembic** rather than `create_all` (so migrations are exercised every run). Why
nothing is mocked in the acceptance tests.

**Viva.** How do you test a system whose output depends on a neural model? (Separate
the deterministic part and test it exhaustively; assert *properties* of the stochastic
part; measure it with a held-out set.)

---

## Level 13 — Docker and deployment

**Read.** `docker/backend.Dockerfile`, `docker/entrypoint.sh`, `docker-compose.yml`

**Run.**
```bash
docker compose up --build
docker compose logs backend | grep entrypoint
```

**Expect.** The entrypoint waiting for the database, applying migrations, ingesting the
knowledge base, then starting uvicorn.

**Understand.** Why two build stages (compilers never reach the runtime image). Why the
CPU-only PyTorch index (~2 GB smaller). Why the model cache is a named volume. Why
migrations run in the entrypoint and why that is safe (idempotent). Why the frontend
needs a **rebuild** to change the API URL (Vite inlines `VITE_*` at build time).

---

## Level 14 — Putting it together for the viva

Rehearse the end-to-end story with the system running in front of you:

1. Submit `मेरे पैरों में पिछले तीन महीने से जलन और सुन्नपन है। रात में ज्यादा होता है`
2. Show the highlighted mentions — offsets prove it read *that* text.
3. Open *How it was produced* and walk the eight stages.
4. Show the subword tokens — the actual transformer tokenisation.
5. Expand a mention's `score_components` — show cosine, Dice, length factor, alignment.
6. Show the evidence with citations and source URLs.
7. Show `3 / 13` **with** `10 items not addressed`, and explain why that framing is the
   honest one.
8. Open *Model information* and show the anisotropy finding and the live thresholds.
9. Submit `मेरे पैरों में जलन नहीं है लेकिन सुन्नपन है` and show negation working.
10. Submit `सिर में दर्द है` and show it correctly yields **zero** indicators.

Then be ready for the three hardest questions:

- *"Is this clinically validated?"* — No. It has internal validity (the engine
  provably implements the documented mapping; extraction is measured against
  annotation) and zero external clinical validation. That requires ethics approval,
  clinician-assigned labels, and comparison against nerve conduction studies.
- *"Could this harm someone?"* — The realistic risk is false reassurance, which is why
  a zero score explicitly states it is not evidence of absence, why red flags override
  the score, and why every output carries the disclaimer.
- *"What is genuinely novel here?"* — The direction-aware negation adaptation for Hindi
  SOV word order; the measured finding that raw MuRIL embeddings are unusable for
  zero-shot similarity while its tokenizer is superior; the finding that cross-script
  span matching is not thresholdable; and the fully data-driven separation of clinical
  methodology from code.

See [`VIVA_QUESTIONS.md`](VIVA_QUESTIONS.md) for ~70 more with grounded answers.

---

# Levels 15–17: the multilingual layer

Continues the roadmap above. Same format: concept → why it matters → files →
commands → expected output.

## Level 15 — How one pipeline serves eight language varieties

**Concept.** Language is a property of the surface text; clinical meaning is not. The
architecture separates them at the **canonical concept key**, and everything after
that point is language-blind.

**Why it matters.** It is the difference between a multilingual system and six
translated copies of a monolingual one. It also means a language-detection error can
change the *wording* of an answer but never a clinical finding.

**Files.** `backend/app/nlp/languages.py` (script and language vocabulary),
`backend/app/nlp/normalizer.py` (detection), `backend/app/localization/output.py`
(the only place language re-enters). Read `docs/MULTILINGUAL_ARCHITECTURE.md`
alongside.

**Commands.**
```bash
# Same clinical meaning in seven languages; watch the concepts converge.
python ml/scripts/evaluate_cross_language.py

# Prove the decision layer is language-blind.
bash scripts/audit_hardcoding.sh
```

**Expected output.** Agreement with expected concepts 1.0000, mean pairwise 0.9479,
negation 14/14. The audit reports all 10 checks passing, including "no language names
in executable code".

**Understanding check.** Where exactly would you add a Bengali `if` statement, and
why is the answer "nowhere"?

## Level 16 — Why the encoder had to change

**Concept.** Separation margin — mean synonym cosine minus mean unrelated cosine,
measured **per language**. Below about 0.15 no threshold can separate the classes.

**Why it matters.** The previous encoder tokenised all six scripts with zero `<unk>`
tokens and had **negative** margins for Telugu, Kannada and Malayalam. Its tokeniser
was fine and its embeddings were meaningless for those languages. Tokeniser coverage
does not imply semantic coverage — the single most transferable lesson in this
project.

**Files.** `ml/scripts/compare_encoders.py`, `backend/app/core/config.py` (the
commented margin table at `retrieval_model_name`), `docs/MODEL_STRATEGY.md`.

**Commands.**
```bash
python ml/scripts/compare_encoders.py
python ml/scripts/calibrate_threshold.py --splits train,dev --metric strict_f1
```

**Expected output.** LaBSE +0.2381 to +0.2705 across all five Indic languages and the
only candidate marked "usable across ALL supported languages". MiniLM shows
`telugu -0.0486`, `kannada -0.1380`, `malayalam -0.1654` as TOO WEAK. Threshold peaks
at 0.84.

**Understanding check.** LaBSE's *pooled* margin (+0.0840) is lower than MiniLM's
(+0.2701). Why is LaBSE still the right choice, and what does that tell you about
averaging metrics across languages?

## Level 17 — Honest coverage reporting

**Concept.** Terminology provenance. Every variant carries a `verification` level, and
the loader **rejects** a claim of validation without a citable source.

**Why it matters.** Regional-language clinical terms are easy to generate and hard to
verify. A fabricated Telugu symptom term would be indistinguishable from a real one in
the output. This project covers 5 of 54 concepts in the Dravidian languages and says
so, rather than covering 54 and hoping.

**Files.** `knowledge/terminology/*.yaml`, `backend/app/knowledge/loader.py`
(enforcement), `backend/app/api/routes/languages.py` (reporting),
`frontend/src/pages/LanguageSupportPage.tsx`, `docs/TERMINOLOGY_NORMALIZATION.md`.

**Commands.**
```bash
curl -s http://127.0.0.1:8010/api/languages | python -m json.tool | head -60
```

**Expected output.** English and Hindi at 54/54 concepts; Telugu, Kannada, Malayalam
and Tamil at 5/54 with every variant attributed. Open `/languages` in the UI to see
the same data with coverage bars.

**Understanding check.** A concept has no validated Tamil term. What does the API
return for its label, and how does the UI tell the user? Why is that better than
either omitting the finding or translating the label automatically?
