# Transformer-Based Clinical Symptom Understanding and Knowledge-Integrated Decision Support for Diabetic Neuropathy using Hindi Language

A working research prototype that reads free-text diabetic neuropathy symptom
descriptions in **English, Hindi, Telugu, Kannada, Malayalam, Tamil, Hinglish
(romanised Hindi) and code-mixed text**, extracts clinical structure with a
multilingual transformer, retrieves cited medical evidence, and produces a
transparent, explainable decision-support assessment localised into the user's
language.

One shared pipeline handles every language. There is no per-language clinical logic:
all input converges on **language-independent canonical concept keys**, and the
knowledge base, decision ruleset and scoring are identical regardless of input
language. Language re-enters only at the final presentation step.

> **On the scope of "multilingual".** Language detection, interface localisation and
> decision support work for all six languages. **Clinical terminology coverage does
> not**: English and Hindi cover 54 of 54 concepts, while Telugu, Kannada, Malayalam
> and Tamil cover 5 — burning, numbness, pain, leg, foot. Every regional-language term
> is attributable to a validated source; concepts without one show an English label
> flagged as a fallback rather than an invented translation. `GET /api/languages`
> reports this per language, and `docs/LANGUAGE_SUPPORT.md` explains it in full.

> **Medical disclaimer.** This is a research prototype for clinical decision
> support. It does **not** diagnose diabetic neuropathy or any other condition, it
> is not a validated clinical instrument, and it does not replace assessment by a
> qualified clinician. It reports *symptom indicators* mapped onto a published
> screening questionnaire, together with the evidence and reasoning behind them.

---

## What it actually does

```
typed text  ──┐
              ├─→ free text in any supported language
spoken text ──┘   (browser dictation → transcript → user reviews and corrects)
   → language identification        (Unicode script ratio + function-word lexicon)
   → normalisation                  (offset-preserving; nukta, digits, ZWJ, repetition)
   → transformer inference          (multilingual sentence encoder, live per request)
   → concept grounding              (embedding + orthographic fusion, negation-aware)
   → attribute extraction           (duration parsed to days, severity, onset)
   → knowledge retrieval            (multi-query + reciprocal rank fusion)
   → decision support               (deterministic evaluator over a versioned ruleset)
   → explanation + provenance
   → localised output               (rendered from canonical concepts, not translated)
```

Every stage is real. There are no canned answers: the same code path runs for the
built-in example prompts and for text the system has never seen.

`docs/DATA_FLOW.md` traces one request through every layer, including what is
persisted and what is deliberately discarded.

### After the result

The analysis is not the end of the path. Each of these is driven by the same
ruleset or by real provider data, never by a hardcoded list:

| Feature | Where its content comes from |
|---|---|
| **Foot-health follow-up** | The screening items the free text did **not** settle — sourced from `decision.indicators` with `status: not_addressed`. Editing the ruleset changes the questions. Answers are not saved, and the UI says so |
| **Next steps** | The ruleset's own recommendation wording, verbatim. Only the *order* is decided locally: a red flag promotes care-seeking to step 01 |
| **Nearby care** | A live places provider (OpenStreetMap by default, no key needed). Unsupplied fields such as a rating or phone number are omitted rather than filled in. Distances are computed locally so they are comparable across providers |
| **Patient / researcher modes** | A disclosure switch, not a data filter. Patient is the default; only the pipeline-internals tabs are researcher-only. Safety content renders in both |
| **Concept graph** | Three real resources — concepts co-documented in one source, ruleset scoring links, and shared semantic groups. Every edge carries the evidence for it. No similarity edges, no causal direction |
| **Command palette** (`Ctrl`/`Cmd`+`K`) | Pages matched locally; assessments, documents and concepts from the existing list endpoints. An empty query shows pages, never a fabricated "recent" list |

### The distinction that matters most

The screening instrument this system derives from was developed for people with
diabetes. So the same indicator count means different things depending on whether the
description established a diabetes history, and the result says which case it is:

- **Diabetes stated** — the indicators are read in that context, and the advice points at
  a diabetes review.
- **Diabetes not stated** — the result says what was actually found, *a symptom pattern
  compatible with neuropathic features*, states plainly that this is **not** evidence of
  diabetes-associated neuropathy, and names the other common causes of the same symptoms
  (B12 deficiency, thyroid disease, alcohol, medication effects, nerve compression,
  inherited neuropathies). The advice points at a doctor who can establish the cause,
  not at diabetes care the person may not have.

The score is identical either way: diabetes history is context, not an indicator. "Not
stated" always means the text did not say, never that the person does not have it. All of
this wording lives in the versioned ruleset, and a test fails if the decision engine's
executable code so much as mentions diabetes.

### Measured performance

Produced by the scripts in `ml/scripts/`, on an author-constructed annotated set of
73 examples (**not** real clinical data). Reproduce with the commands in
[Evaluation](#7-evaluation).

| Metric | test | dev | train |
|---|---|---|---|
| Entity extraction, strict F1 (type + exact span + concept) | 0.944 | 0.906 | 0.841 |
| Entity extraction, relaxed F1 (type + overlapping span + concept) | 0.987 | 0.955 | 0.873 |
| Negation accuracy | 1.000 | 1.000 | 1.000 |
| Decision engine on gold entities, indicator F1 | 1.000 | 1.000 | 0.973 |
| Decision engine on gold entities, band accuracy | 1.000 | 1.000 | 0.933 |
| Full pipeline, indicator F1 | 0.941 | 0.889 | 0.899 |
| Full pipeline, band accuracy | 1.000 | 0.923 | 0.822 |
| Retrieval MRR / hit-rate @6 | 0.844 / 1.000 | — | — |

Concept-level F1 by input language (all splits): Hinglish **0.930**, code-mixed
0.889, English 0.885, Devanagari Hindi **0.838**.

Read the caveats in [`docs/EVALUATION.md`](docs/EVALUATION.md) before quoting any
of these numbers — in particular, thresholds were tuned while inspecting the test
split, so `dev` and `train` are the more honest indicators.

---

## Requirements

| | Minimum | Notes |
|---|---|---|
| Python | 3.11+ | verified on 3.14 (host) and 3.12 (container) |
| Node.js | 20+ | verified on 26 |
| Docker | any recent | only needed for PostgreSQL, or for the full stack |
| Disk | ~2 GB | ~500 MB model weights + images |
| RAM | 4 GB | the default encoder (LaBSE) is 471M parameters, 768 dimensions |

No GPU is required. On Apple Silicon the `mps` backend is selected automatically;
elsewhere it runs on CPU. First analysis after a cold start downloads the encoder
(~470 MB) and takes noticeably longer than subsequent ones.

> **Ports.** This project defaults to **5434** (PostgreSQL), **8010** (API) and
> **5180** (frontend), deliberately avoiding 5432/8000/5173 which are commonly
> already in use. Change them in `.env`; nothing in the code assumes a port.

---

## Quick start (local, recommended for development)

Run each command from the repository root.

### 1. Configuration

```bash
cp .env.example .env
```

Then edit `.env` and set a database password:

```bash
POSTGRES_PASSWORD=<choose-a-password>
# and use the same password in DATABASE_URL
DATABASE_URL=postgresql+psycopg://dncdss:<choose-a-password>@localhost:5434/dncdss
```

`.env` is git-ignored and must never be committed.

Everything else has a working default. Two blocks are worth knowing about:

```bash
# Nearby-care search. The default provider needs NO key and NO account, so the
# feature works on a fresh clone. Coordinates are proxied by the backend, never
# stored, and never written to a log.
CARE_SEARCH_PROVIDER=openstreetmap      # or google_places
CARE_SEARCH_ENABLED=true
CARE_SEARCH_RADIUS_DEFAULT_M=10000
CARE_SEARCH_RADIUS_MAX_M=25000
# Only read when the provider is google_places. Never sent to the browser.
CARE_GOOGLE_PLACES_API_KEY=

# Model loading. Lazy by default: the first assessment pays the load cost.
MODEL_LOAD_ON_STARTUP=false
```

See [`docs/MODEL_PIPELINE.md`](docs/MODEL_PIPELINE.md) for what each model setting
does and what must be re-run after changing one.

### 2. Start PostgreSQL

```bash
docker compose up -d db
docker compose ps db          # wait for "healthy"
```

### 3. Backend dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r backend/requirements.txt -r backend/requirements-dev.txt
```

### 4. Database schema

```bash
cd backend && alembic upgrade head && cd ..
```

### 5. Knowledge base, terminology and decision rules

Downloads the encoder on first run, then embeds 486 terminology variants and 36
knowledge passages.

```bash
python scripts/init_knowledge.py
```

Expected tail of the output:

```
  documents            : 25 created, 0 updated, 0 unchanged
  chunks               : 36 written, 36 embedded
  concepts             : 78 created, 0 updated
  variants             : 486 written, 486 embedded
  rulesets             : 1 created, 0 updated
```

### 6. Run the backend

```bash
cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8010
```

Verify:

```bash
curl -s http://127.0.0.1:8010/api/health | python3 -m json.tool
```

All three components (`database`, `knowledge_base`, `models`) should report `ok`.

### 7. Run the frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

### 8. Open the application

| | URL |
|---|---|
| Application | <http://localhost:5180> |
| API docs (Swagger) | <http://localhost:8010/api/docs> |
| Health | <http://localhost:8010/api/health> |

---

## Quick start (full stack in Docker)

```bash
cp .env.example .env          # set POSTGRES_PASSWORD and DATABASE_URL
docker compose up --build
```

The backend entrypoint waits for PostgreSQL, applies migrations and ingests the
knowledge base before serving, so a fresh volume comes up ready. The first build
downloads the CPU PyTorch wheel and the model, so allow ~10 minutes.

Then open <http://localhost:5180>.

> The frontend bundle has the API URL compiled into it (Vite inlines `VITE_*` at
> build time). Changing `VITE_API_BASE_URL` requires
> `docker compose build frontend`.

---

## Try it

Paste any of these into the assessment page, or use `curl`:

```bash
curl -s -X POST http://127.0.0.1:8010/api/assessment \
  -H 'Content-Type: application/json' \
  -o result.json \
  -d '{"text":"मेरे पैरों में पिछले तीन महीने से जलन और सुन्नपन है। रात में ज्यादा होता है और मुझे कई सालों से डायबिटीज है।"}'
```

| Input | Language | What it demonstrates |
|---|---|---|
| `मेरे पैरों में पिछले तीन महीने से जलन और सुन्नपन है। रात में ज्यादा होता है और मुझे कई सालों से डायबिटीज है।` | Hindi | 3 indicators, duration parsed to 91.3 days, diabetes context |
| `mere pair mein burning aur sunnpan hai, raat ko bahut jalte hain, mujhe 5 saal se sugar hai` | Hinglish | code-mixed, romanised, 5-year duration |
| `मेरे पैरों में जलन नहीं है लेकिन सुन्नपन है` | Hindi | negation: burning excluded, numbness kept |
| `पैर में घाव है जो भर नहीं रहा और मवाद निकल रहा है` | Hindi | red flag → urgent recommendation |
| `सिर में दर्द है` | Hindi | correctly yields **no** indicator |
| `My feet have been burning and numb for three months.` | English | baseline for cross-language comparison |
| `గత మూడు నెలలుగా నా కాళ్లలో మంట మరియు తిమ్మిరి ఉంది.` | Telugu | same canonical concepts, result rendered in Telugu |
| `ಕಳೆದ ಮೂರು ತಿಂಗಳಿಂದ ನನ್ನ ಕಾಲುಗಳಲ್ಲಿ ಉರಿ ಮತ್ತು ಮರಗಟ್ಟುವಿಕೆ ಇದೆ.` | Kannada | agglutinated locative `ಕಾಲುಗಳಲ್ಲಿ` resolved to `ಕಾಲು` |
| `கடந்த மூன்று மாதங்களாக என் கால்களில் எரிச்சலும் உணர்வின்மையும் உள்ளது.` | Tamil | clitic `-உம்` forms matched; duration in Tamil |
| `என் கால்களில் burning மற்றும் numbness` | Code-mixed | reported as **"Tamil + English"**, not "mixed" |
| `என் கால்களில் எரிச்சல் உள்ளது ஆனால் உணர்வின்மை இல்லை` | Tamil | clause-final negation: burning kept, numbness excluded |
| `jalan` | ambiguous | low confidence (0.25), flagged uncertain, manual language offered |

### Typing and speaking

Both input methods fill the same textarea and feed the same pipeline. Choose
**Speaking** on the assessment page, pick a dictation language (Hindi is the
default), and the transcript appears in the textarea for you to review and correct
before analysing. Nothing is submitted automatically, and no audio reaches this
application — the browser returns text.

Per-language dictation support is **not verified** by this project; see
[`docs/VOICE_INPUT.md`](docs/VOICE_INPUT.md) for what is verified and why the
distinction matters.

Add `"language": "telugu"` to any request to force the **output** language. The
extracted concepts, evidence and decision are unchanged — only the presentation
differs:

```bash
curl -s -X POST http://127.0.0.1:8010/api/assessment \
  -H 'Content-Type: application/json' -o result.json \
  -d '{"text":"My feet have been burning and numb for three months.","language":"tamil"}'
```

> Do not use `echo "$RESPONSE" > file` in zsh to save API output — `echo`
> interprets the backslash escapes and corrupts the JSON. Use `curl -o` as above.

### Getting around

`Ctrl`+`K` (`Cmd`+`K` on macOS) opens a search over pages, your saved
assessments, knowledge documents and clinical concepts. Arrow keys move, `Enter`
opens, `Esc` closes and returns focus to where you were.

---

## Common commands

Multilingual checks:

```bash
# Real clinical dataset (see data/README.md for placing the source files first)
python ml/scripts/profile_clinical_dataset.py data/raw/*.xlsx   # audit, no writes
python ml/scripts/prepare_clinical_dataset.py                   # clean + document
python ml/scripts/train_clinical_baselines.py --save-model      # baselines

python ml/scripts/compare_encoders.py                # per-language encoder margins
python ml/scripts/evaluate_cross_language.py         # canonical concept agreement
python ml/scripts/evaluate_input_methods.py          # typed vs dictated consistency
python scripts/acceptance_multilingual.py            # 7-language + voice end-to-end
bash   scripts/audit_hardcoding.sh                   # 21 anti-hardcoding checks, 14 groups
curl -s http://127.0.0.1:8010/api/languages          # live coverage per language
```


```bash
# Backend tests (374 tests). -m "not slow" skips real model inference.
cd backend && pytest -q
cd backend && pytest -q -m "not slow"

# Frontend tests (152 tests), type check, production build
cd frontend && npm test
cd frontend && npm run typecheck
cd frontend && npm run build

# Re-ingest knowledge after editing anything under knowledge/
python scripts/init_knowledge.py
python scripts/init_knowledge.py --check      # validate only, no writes
python scripts/init_knowledge.py --reembed    # force re-embedding

# Dataset and evaluation
python ml/scripts/build_dataset.py --validate-concepts
python ml/scripts/evaluate_ner.py --split test
python ml/scripts/evaluate_decision.py --split test --mode both
python ml/scripts/evaluate_retrieval.py --split test
python ml/scripts/evaluate_robustness.py --split all
python ml/scripts/compare_encoders.py          # reproduces the model-selection experiment

# Optional: fine-tune the supervised NER backend
python ml/scripts/train_ner.py
```

---

## Project layout

```
.
├── backend/                  FastAPI service
│   ├── app/core/             configuration, structured logging, error taxonomy
│   ├── app/db/               SQLAlchemy models + session lifecycle
│   ├── app/nlp/              normalisation, encoder, grounding, negation, temporal, pipeline
│   ├── app/knowledge/        corpus ingestion + vector retrieval
│   ├── app/decision/         deterministic rule evaluator
│   ├── app/explain/          explanation trace builder
│   ├── app/localization/     per-language presentation, built from canonical concepts
│   ├── app/care/             places-provider abstraction; holds no database session
│   ├── app/research/         cohort reference reader (aggregates only)
│   ├── app/schemas/          Pydantic request/response contracts
│   ├── app/services/         orchestration between routes and the pipeline
│   ├── app/api/routes/       HTTP endpoints
│   ├── alembic/              database migrations
│   └── tests/                pytest suite
├── frontend/                 React 19 + Vite + Tailwind v4 (11 pages)
├── knowledge/                ALL clinical content, as versioned data
│   ├── corpus/               knowledge documents + the source registry
│   ├── terminology/          Hindi/Hinglish/English concept lexicon
│   ├── linguistics/          normalisation, negation, temporal resources
│   └── rules/                the decision-support methodology
├── ml/
│   ├── data/raw/             annotated examples (author-constructed)
│   ├── data/splits/          deterministic train/dev/test splits
│   ├── scripts/              dataset build, training, evaluation
│   └── reports/              generated evaluation reports
├── database/init/            PostgreSQL extensions (schema comes from Alembic)
├── docker/                   Dockerfiles, entrypoint, nginx config
├── scripts/                  init_knowledge.py, download_models.py
└── docs/                     architecture, methodology, learning guide, viva prep
```

**The design rule worth knowing:** no clinical knowledge, terminology, threshold
or scoring rule lives in Python or TypeScript. It is all data under `knowledge/`,
loaded into PostgreSQL and versioned. `app/decision/engine.py` is a generic
evaluator that contains no symptom names and no thresholds.

---

## Documentation

Start with the learning guide if you are new to the codebase.

| Document | Contents |
|---|---|
| [`docs/LEARNING_GUIDE.md`](docs/LEARNING_GUIDE.md) | 14-level roadmap: concept → why it matters → files → commands → expected output |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | components, design decisions and rejected alternatives |
| [`docs/DATA_FLOW.md`](docs/DATA_FLOW.md) | one request through every layer: what is stored, discarded, cached, and what leaves the machine |
| [`docs/SETUP.md`](docs/SETUP.md) | detailed setup, troubleshooting, common failures |
| [`docs/API.md`](docs/API.md) | every endpoint with request/response examples |
| [`docs/DATABASE.md`](docs/DATABASE.md) | schema, relationships, migrations, and why identity is kept out of the clinical tables |
| [`docs/NLP_PIPELINE.md`](docs/NLP_PIPELINE.md) | each stage in detail, with the bugs found and fixed |
| [`docs/TRANSFORMER.md`](docs/TRANSFORMER.md) | model selection experiment, anisotropy finding, measured latency |
| [`docs/MODEL_PIPELINE.md`](docs/MODEL_PIPELINE.md) | configuration → load → cache → infer → provenance, failure modes, how to swap an encoder |
| [`docs/HINDI_NLP.md`](docs/HINDI_NLP.md) | Devanagari, nukta, Hinglish, and why Hindi negation breaks NegEx |
| [`docs/VOICE_INPUT.md`](docs/VOICE_INPUT.md) | dictation architecture, browser limits, and what is genuinely verified |
| [`docs/DATASET_PROFILE.md`](docs/DATASET_PROFILE.md) | full audit of the real clinical dataset, and what it cannot support |
| [`docs/DATA_CLEANING_REPORT.md`](docs/DATA_CLEANING_REPORT.md) | every cleaning decision with affected record counts |
| [`docs/CLINICAL_FEATURE_MAPPING.md`](docs/CLINICAL_FEATURE_MAPPING.md) | dataset columns to canonical concepts, and the leakage exclusions |
| [`docs/MODEL_CARD.md`](docs/MODEL_CARD.md) | both models, their targets, metrics and prohibited uses |
| [`data/README.md`](data/README.md) | how to obtain and place the dataset (not committed) |
| [`docs/MULTILINGUAL_ARCHITECTURE.md`](docs/MULTILINGUAL_ARCHITECTURE.md) | the one shared pipeline, and where the language boundary sits |
| [`docs/LANGUAGE_SUPPORT.md`](docs/LANGUAGE_SUPPORT.md) | what is supported per language, at what depth, and what is not |
| [`docs/REGIONAL_LANGUAGE_NLP.md`](docs/REGIONAL_LANGUAGE_NLP.md) | Dravidian scripts, agglutination, per-language virama rules |
| [`docs/CODE_MIXING.md`](docs/CODE_MIXING.md) | mixed-script and romanised input, and why English terms still ground |
| [`docs/TERMINOLOGY_NORMALIZATION.md`](docs/TERMINOLOGY_NORMALIZATION.md) | canonical concepts and the terminology provenance mechanism |
| [`docs/MODEL_STRATEGY.md`](docs/MODEL_STRATEGY.md) | why LaBSE, with per-language separation margins |
| [`docs/MULTILINGUAL_EVALUATION.md`](docs/MULTILINGUAL_EVALUATION.md) | cross-language consistency, and what the numbers do not support |
| [`docs/KNOWLEDGE_BASE.md`](docs/KNOWLEDGE_BASE.md) | sources, traceability enforcement, chunking, retrieval |
| [`docs/DECISION_SUPPORT.md`](docs/DECISION_SUPPORT.md) | MNSI adaptation, scoring, bands, safety wording |
| [`docs/DATASET.md`](docs/DATASET.md) | annotation schema and guidelines, provenance, splits |
| [`docs/EVALUATION.md`](docs/EVALUATION.md) | what is measured, how, and what the numbers do not mean |
| [`docs/RESEARCH_EVALUATION.md`](docs/RESEARCH_EVALUATION.md) | the evaluation apparatus: every script, what it measures, and how a number reaches the screen |
| [`docs/TESTING.md`](docs/TESTING.md) | test strategy and what each suite covers |
| [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Docker, configuration, operational notes |
| [`docs/SECURITY.md`](docs/SECURITY.md) | data handling, privacy posture, and why sign-in is not authorisation |
| [`docs/AUTHENTICATION.md`](docs/AUTHENTICATION.md) | optional phone and Google sign-in, what is stored, and why assessments stay unlinked |
| [`docs/RESEARCH_METHODOLOGY.md`](docs/RESEARCH_METHODOLOGY.md) | research questions, method, contributions, threats to validity |
| [`docs/LIMITATIONS.md`](docs/LIMITATIONS.md) | technical, clinical and research limitations, stated plainly |
| [`docs/VIVA_QUESTIONS.md`](docs/VIVA_QUESTIONS.md) | ~70 likely examiner questions with grounded answers |

---

## Real clinical dataset

A real clinical cohort is integrated for research analysis. **No patient-level data
is committed** — the source carries no redistribution licence — so the repository
holds the profile, schema, checksums, cleaning ledger and all processing code, and
`data/README.md` explains how to place the files locally.

| | |
|---|---|
| Title in source | "Neuropathy and IENFD Data" |
| Subjects | 82, aged **57–63** (age-matched) |
| Groups | NGT 33 (control), IGT 9, diabetes <10 y 11, diabetes 10+ y 28 |
| Measures | IENFD (skin biopsy), NDS, NSS, nerve conduction, quantitative sensory testing, HbA1c, BMI |
| Provenance | **undocumented** — institution, country, population, licence all absent |

Three things to know before reading any figure from it:

**There is no neuropathy label.** The cohort records neuropathy *measurements*, not a
diagnosis. The only recorded categorical label is glycaemic group. No label was
derived, because `NDS` spans 0–23 while published cutoffs belong to the 0–10
instrument version and the version used is undocumented — inventing a threshold would
manufacture a diagnosis.

**The baseline model predicts glycaemic status, not neuropathy**, and is deliberately
**not** wired into the symptom assessment: its features are skin-biopsy and
electrophysiology measurements that no typed description can supply. Logistic
regression, ROC-AUC 0.726 ± 0.118 against a 0.500 majority baseline. HbA1c is
excluded from the features as leakage — the groups are *defined* by glucose tolerance.

**Symptoms track nerve damage poorly in this cohort**, and that is the most useful
thing it tells us. Spearman ρ between −0.178 and +0.015 against four objective
measures, none significant, with 46 of 80 subjects reporting no symptoms at all — one
with complete nerve fibre loss. A symptom-reading screening tool, which is what this
application is, therefore has an empirical ceiling. The finding travels with every
assessment as `cohort_context.symptom_pathology_caveat` and is shown at `/cohort`.

## Medical sources

All clinical content is paraphrased from named sources and every knowledge item
carries its citation; the loader **refuses** to ingest a document whose source is
not in the registry. Browse them in the app under *Knowledge base*, or see
[`knowledge/corpus/_sources.yaml`](knowledge/corpus/_sources.yaml).

- Feldman EL, Stevens MJ, Thomas PK, Brown MB, Canal N, Greene DA. *A practical
  two-step quantitative clinical and electrophysiological assessment for the
  diagnosis and staging of diabetic neuropathy.* Diabetes Care. 1994;17(11):1281-1289.
- University of Michigan. *Michigan Neuropathy Screening Instrument (MNSI):
  scoring instructions.*
- Herman WH, Pop-Busui R, Braffett BH, et al. *Use of the MNSI as a measure of
  distal symmetrical peripheral neuropathy in Type 1 diabetes.* Diabet Med.
  2012;29(7):937-944.
- Pop-Busui R, Boulton AJM, Feldman EL, et al. *Diabetic Neuropathy: A Position
  Statement by the American Diabetes Association.* Diabetes Care. 2017;40(1):136-154.
- Bus SA, Sacco ICN, Monteiro-Soares M, et al. *Guidelines on the prevention of
  foot ulcers in persons with diabetes (IWGDF 2023 update).*
- National Institute for Health and Care Excellence. *Diabetic foot problems:
  prevention and management.* NICE guideline NG19.
- National Institute of Diabetes and Digestive and Kidney Diseases (NIH).
  *Peripheral Neuropathy.*

---

## Security posture

Optional sign-in exists (phone code or Google, off by default — see
[`docs/AUTHENTICATION.md`](docs/AUTHENTICATION.md)), but **no endpoint requires it**.
There are no roles and no record ownership: a signed-in user can do exactly what an
anonymous visitor can. So this remains a **local research deployment**, and the stack
must not be exposed to a public network or the internet without adding authorisation
and rate limiting first.

Signing in does not touch the clinical record. `assessments` has no `user_id` column,
so a person is never attached to their symptom description and enabling sign-in does not
turn the corpus into identified health data.

Assessments are pseudonymous: the symptom text is stored because it is the research
datum, but no name, contact detail, date of birth or record number is requested or
stored. Server-side logging of submitted text is disabled by default. See
[`docs/SECURITY.md`](docs/SECURITY.md).

---

## Licence and use

Research and educational use. The medical content belongs to the organisations
cited above and is reproduced in paraphrase under their respective terms — check
each source before redistributing. The MNSI is distributed by the University of
Michigan; consult the distributor regarding permitted use.
