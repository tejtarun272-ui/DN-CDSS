# Project Handover Document

**DN-CDSS — Transformer-Based Clinical Symptom Understanding and Knowledge-Integrated
Decision Support for Diabetic Neuropathy using Hindi Language**

Prepared for migration from Kiro IDE to OpenAI Codex.  
This document contains only facts drawn directly from the codebase, evaluation reports,
and documentation. Nothing is fabricated.

---

## 1. Dissertation Objectives

The project is a research prototype submitted as a dissertation for a taught postgraduate
programme. Its concrete goals are:

1. Accept free-text symptom descriptions in **English, Hindi, Telugu, Kannada, Malayalam,
   Tamil, Hinglish (romanised Hindi) and code-mixed text**.
2. Apply a multilingual transformer pipeline to extract clinical entities (symptoms, body
   locations, risk factors, durations, severity) without fine-tuning on annotated clinical
   data (zero-shot grounding).
3. Map extracted concepts onto the **Michigan Neuropathy Screening Instrument questionnaire
   (MNSI-Q)** using a versioned, human-readable YAML ruleset.
4. Retrieve cited medical evidence from a curated knowledge base and present an
   explainable, transparent decision-support assessment.
5. Localise all output into the user's input language.
6. Demonstrate that one shared pipeline handles all supported languages with no
   per-language clinical logic.
7. Evaluate each pipeline stage independently against labelled examples and report
   results honestly, including limitations.

**What the system explicitly does NOT do:** diagnose diabetic neuropathy, replace
clinician assessment, or perform the examination components of the MNSI.

---

## 2. System Architecture

### Design principle

Clinical knowledge is data, not code. Every symptom name, Hindi/Hinglish spelling,
scoring threshold, citation, and recommendation lives in versioned YAML files under
`knowledge/`. The Python is a generic evaluator. `backend/app/decision/engine.py`
contains no symptom names and no thresholds — search it for "burning" and find nothing.

### Component map

```
frontend/           React 19 + Vite 8 + Tailwind CSS v4
                    11 pages, no clinical logic, renders API responses only
                    |
                    | HTTPS/JSON  (CORS-restricted, no credentials)
                    v
backend/app/api/routes/      thin FastAPI handlers (validate → delegate)
backend/app/services/        orchestration + PostgreSQL persistence
backend/app/nlp/
  pipeline.py                stage sequencing and timing
  normalizer.py              offset-preserving Unicode normalisation + language ID
  encoder.py                 THE ONLY module that touches PyTorch / transformers
  terminology.py             in-memory concept index (embedding + orthographic)
  extraction.py              candidates → grounding → overlap resolution
  negation.py                NegEx adapted for Hindi word order
  temporal.py                compositional duration parser (days)
backend/app/knowledge/       YAML → PostgreSQL loader + LaBSE vector retriever
backend/app/decision/        generic declarative rule evaluator
backend/app/explain/         explanation trace builder
backend/app/db/              SQLAlchemy 2.0 ORM, 18 tables
                    |
                    v
PostgreSQL 17       knowledge/rules/decision_rules.yaml
14 application      (single source of truth for all clinical content)
tables
```

### Request flow for POST /api/assessment

| # | Stage | Module |
|---|---|---|
| 1 | Validate length (3–2000 chars) | `pipeline.validate_input` |
| 2 | Offset-preserving normalise | `normalizer.normalize_text` |
| 3 | Identify language | `normalizer.identify_language` |
| 4 | Word-tokenise | `normalizer.tokenize` |
| 5 | Parse temporal expressions | `temporal.extract_durations` |
| 6 | Generate n-gram candidates (1–6) | `extraction.generate_candidates` |
| 7 | **Transformer inference** (LaBSE) | `encoder.TextEncoder.encode` |
| 8 | Ground candidates to concepts | `extraction.ground_candidates` |
| 9 | Resolve overlapping matches | `extraction.resolve_matches` |
| 10 | Apply negation | `negation.analyse_negation` |
| 11 | Aggregate symptoms / risk factors | `pipeline.summarise` |
| 12 | Retrieve knowledge (multi-query + RRF) | `retriever.retrieve` |
| 13 | Evaluate against YAML ruleset | `decision.engine.evaluate` |
| 14 | Build explanation trace | `explain.builder` |
| 15 | Persist (8 tables, one transaction) | `services.assessment_service` |
| 16 | Re-read from DB and serialise | `services.assessment_service.to_response` |

Step 16 re-reads from the database deliberately: the response proves persistence worked,
and GET and POST cannot drift apart since they share one serialisation function.

---

## 3. Technology Stack

### Backend

| Component | Version | Notes |
|---|---|---|
| Python | ≥3.11 (tested on 3.14) | |
| FastAPI | 0.141.1 | |
| Uvicorn | 0.53.0 | |
| Pydantic / pydantic-settings | 2.13.5 / 2.15.0 | |
| SQLAlchemy | 2.0.53 | |
| Alembic | 1.20.0 | 6 migration files |
| psycopg | 3.3.5 | psycopg3 driver |
| PyTorch | 2.14.0 | inference only, no training |
| Transformers (HuggingFace) | 5.17.0 | |
| sentence-transformers | via requirements.txt | LaBSE pooling |
| numpy | via requirements.txt | exact cosine vector store |

**Primary transformer models:**
- `sentence-transformers/LaBSE` (rev `836121a`) — retrieval and zero-shot concept
  grounding. 471M parameters, 768-dim, trained on 109 languages. Selected over
  `paraphrase-multilingual-MiniLM-L12-v2` because MiniLM gave negative separation
  margins for Telugu, Kannada, Malayalam, Tamil (measured; see
  `ml/reports/encoder_comparison.json`).
- `google/muril-base-cased` — clinical NER backbone for the supervised backend
  (token classification). **Not yet fine-tuned.** The supervised backend is
  implemented but reports `available: false` until a fine-tuned checkpoint is
  provided via `CLINICAL_MODEL_LOCAL_PATH`.

### Frontend

| Component | Version |
|---|---|
| React | 19.3.0 |
| Vite | 8.3.0 |
| TypeScript | 7.0.2 |
| Tailwind CSS | 4.3.3 |
| React Router | 7.18.3 |
| TanStack Query | 5.102.8 |
| Recharts | 3.10.1 |
| Vitest + Testing Library | 5.0.1 |

### Infrastructure

| Component | Detail |
|---|---|
| PostgreSQL | 17-alpine (Docker), port 5434 locally |
| Docker Compose | 3-service stack: db, backend, frontend |
| Backend port | 8010 (host) → 8000 (container) |
| Frontend port | 5180 (host) → 80 (container, nginx) |
| Frontend API URL | Baked in at Vite build time via `VITE_API_BASE_URL` |

---

## 4. Folder Structure

```
/
├── .env.example              # Variable names with safe placeholder values
├── .gitignore                # Excludes .env, data/raw/, ml/models/, .venv/, node_modules/
├── README.md                 # 550-line user-facing documentation
├── PROJECT_HANDOVER.md       # This file
├── AGENTS.md                 # Codex development instructions
├── docker-compose.yml        # 3-service stack
├── docker/
│   ├── backend.Dockerfile
│   ├── frontend.Dockerfile
│   ├── entrypoint.sh         # Runs alembic upgrade then uvicorn
│   └── nginx.conf
│
├── backend/
│   ├── requirements.txt      # Exactly pinned runtime dependencies
│   ├── requirements-dev.txt  # Test / lint extras
│   ├── pyproject.toml        # Build, pytest, ruff config
│   ├── alembic.ini
│   ├── alembic/versions/     # 6 migration files, chronological
│   └── app/
│       ├── main.py           # App factory, middleware, exception handlers
│       ├── api/routes/       # assessment, auth, care, health, insights,
│       │                     # knowledge, languages, research
│       ├── auth/             # OTP + Google OAuth session management
│       ├── care/             # Nearby diabetes care (OpenStreetMap / Google Places)
│       ├── core/             # config.py, errors.py, logging.py
│       ├── db/               # base.py, models.py (18 ORM classes), session.py
│       ├── decision/         # engine.py — deterministic YAML-driven evaluator
│       ├── explain/          # builder.py — explanation trace
│       ├── knowledge/        # loader.py, retriever.py
│       ├── localization/     # output.py, resources.py
│       ├── nlp/              # encoder, extraction, languages, negation,
│       │                     # normalizer, pipeline, resources, temporal,
│       │                     # terminology, token_classifier
│       ├── research/         # cohort.py — clinical dataset analysis endpoints
│       ├── schemas/          # Pydantic request/response models
│       └── services/         # assessment, graph, knowledge, model, statistics
│   └── tests/                # 11 test files, 374 tests
│
├── frontend/
│   ├── index.html
│   ├── package.json / package-lock.json
│   ├── vite.config.ts / vitest.config.ts / tsconfig.json
│   └── src/
│       ├── App.tsx           # Router setup
│       ├── main.tsx
│       ├── index.css
│       ├── components/       # 15 components: AppShell, ConceptGraph,
│       │                     # DecisionPanel, VoiceInput, CommandPalette, etc.
│       ├── pages/            # 14 pages (see §6)
│       ├── lib/              # api.ts, auth.tsx, i18n.tsx, speech.ts,
│       │                     # theme.tsx, types.ts, format.ts, viewMode.tsx
│       ├── locales/          # en, hi, kn, ml, ta, te UI string bundles
│       └── test/             # setup.ts, utils.tsx
│
├── knowledge/
│   ├── corpus/               # 4 YAML clinical documents (25 total, see loader)
│   ├── linguistics/          # negation.yaml, normalization.yaml, temporal.yaml
│   ├── localization/         # en, hi, hinglish, kn, ml, ta, te YAML bundles
│   ├── rules/decision_rules.yaml   # THE clinical ruleset
│   └── terminology/          # symptoms.yaml (54 concepts, 486 variants),
│                             # anatomy_attributes.yaml, risk_history.yaml
│
├── ml/
│   ├── data/
│   │   ├── raw/constructed_examples.yaml   # 73 labelled examples
│   │   ├── multilingual/                   # messy_cases.yaml, parallel_cases.yaml
│   │   └── splits/                         # train.jsonl, dev.jsonl, test.jsonl,
│   │                                       # manifest.json
│   ├── models/               # .gitignored (clinical_dysglycaemia_lr.joblib excluded)
│   ├── reports/              # .gitignored (JSON reports committed separately)
│   └── scripts/              # 14 evaluation and training scripts
│
├── data/
│   └── README.md             # Dataset provenance and access instructions
│   (data/raw/ and data/processed/ are .gitignored — patient data)
│
├── database/
│   └── init/01_init.sql      # PostgreSQL bootstrap (Alembic manages schema)
│
├── docs/                     # 30 documentation files
│   ├── ARCHITECTURE.md, API.md, DATABASE.md, SETUP.md
│   ├── LIMITATIONS.md        # Comprehensive known-limitations document
│   ├── EVALUATION.md, MODEL_CARD.md, MODEL_PIPELINE.md
│   ├── AUTHENTICATION.md, SECURITY.md, DEPLOYMENT.md
│   └── VIVA_QUESTIONS.md, LEARNING_GUIDE.md, ...
│
└── scripts/                  # 6 utility scripts (init_knowledge, download_models, etc.)
```

---

## 5. Database Schema

18 ORM classes across 18 tables:

### Reference / provenance tables (exist before any user interaction)

| Table | Purpose |
|---|---|
| `model_versions` | Records each transformer checkpoint used; linked to assessments |
| `knowledge_documents` | YAML corpus documents loaded into DB |
| `knowledge_chunks` | Chunked knowledge document segments with embeddings |
| `terminology_concepts` | 78 canonical clinical concepts |
| `terminology_variants` | 486 variants (Devanagari, Hinglish, English) across concepts |
| `decision_rulesets` | Versioned snapshots of `decision_rules.yaml` |

### Authentication tables

| Table | Purpose |
|---|---|
| `users` | Optional user accounts (populated only when `AUTH_ENABLED=true`) |
| `user_identities` | Linked Google / phone identities per user |
| `auth_sessions` | Bearer token sessions with TTL and revocation |
| `otp_challenges` | One-time code challenges for phone auth |

### Per-assessment tables (written in one transaction per request)

| Table | Purpose |
|---|---|
| `assessments` | Root row: input text, language, timestamps, config fingerprint |
| `assessment_entities` | Each extracted entity with span, concept, confidence, negation |
| `assessment_symptoms` | Aggregated symptoms derived from entities |
| `assessment_risk_factors` | Extracted risk factors (diabetes history, etc.) |
| `model_predictions` | Raw model outputs for reproducibility |
| `retrieval_results` | Knowledge chunks retrieved for this assessment |
| `assessment_decisions` | Indicator score, band, recommendation, ruleset FK |
| `assessment_explanations` | Ordered explanation trace steps |

---

## 6. API Endpoints

Base prefix: `/api`

### Health and metadata

| Method | Path | Description |
|---|---|---|
| GET | `/health/live` | Liveness probe (no dependencies) |
| GET | `/health` | Component health report |
| GET | `/health/ready` | Readiness probe |
| GET | `/meta` | App name, version, disclaimer, input limits |

### Assessment

| Method | Path | Description |
|---|---|---|
| POST | `/assessment` | Submit symptom text; runs full pipeline; persists |
| GET | `/assessment` | List stored assessments (paginated) |
| GET | `/assessment/{id}` | Retrieve one stored assessment |
| DELETE | `/assessment/{id}` | Delete one stored assessment |

### Knowledge

| Method | Path | Description |
|---|---|---|
| GET | `/knowledge` | List knowledge documents |
| GET | `/knowledge/status` | Knowledge base load status |
| GET | `/knowledge/concepts` | List all terminology concepts |
| GET | `/knowledge/graph` | Concept relationship graph (3 edge types) |
| GET | `/knowledge/ruleset` | Active decision ruleset content |
| GET | `/knowledge/{identifier}` | Retrieve one document |

### Insights / research

| Method | Path | Description |
|---|---|---|
| GET | `/model/info` | Running model config (non-sensitive) |
| GET | `/statistics` | Aggregate assessment statistics |
| GET | `/evaluation` | Serves evaluation report JSON files from `ml/reports/` |
| GET | `/research/cohort` | Clinical cohort descriptive statistics |
| GET | `/research/cohort/model` | Baseline model results |
| GET | `/research/cohort/preparation` | Dataset preparation report |

### Care navigation

| Method | Path | Description |
|---|---|---|
| GET | `/care/capabilities` | Whether care search is configured |
| POST | `/care` (inferred) | Search nearby diabetes care facilities |

### Languages

| Method | Path | Description |
|---|---|---|
| GET | `/languages` | Per-language support details and terminology coverage |

### Authentication (requires `AUTH_ENABLED=true`)

| Method | Path | Description |
|---|---|---|
| GET | `/auth/capabilities` | Which auth methods are configured |
| POST | `/auth/phone/verify` | Verify OTP code and issue session |
| GET | `/auth/session` | Current session details |
| POST | `/auth/logout` | Revoke current session |
| POST | `/auth/google` (inferred) | Exchange Google ID token for session |

**Important:** No endpoint currently enforces authentication. A signed-in user has
identical access to an anonymous visitor.

---

## 7. Implemented and Working Features

All features listed here are verified by passing tests or live API calls.

### NLP pipeline
- Offset-preserving Unicode normalisation (nukta, ZWJ, digit normalisation, repetition)
- Language identification (Unicode script ratio + function-word lexicon; 7 classes)
- Devanagari and Latin word tokenisation with original-string offsets
- Temporal expression parser: durations in days, fractional years, ranges
- N-gram candidate generation (1–6 words, stopword-filtered)
- Zero-shot concept grounding: LaBSE embedding (75%) + character-trigram orthographic
  similarity (25%) fused score
- Consonant-skeleton matching for Hinglish vowel variation (`jalan`/`jaln`)
- Winner-take-all span deduplication with configurable margin (0.05)
- NegEx negation detection adapted for Hindi post-verbal cue order (5-token window)
- Attribute attachment: severity and body location by proximity
- Maximum-duration attribution across all symptoms in input

### Decision support
- Deterministic YAML-driven rule evaluator (no ML in this stage)
- 11 MNSI-Q indicator mappings, 4 score bands (insufficient_information, limited,
  moderate, extensive)
- Diabetes-history context: separate recommendation path when diabetes stated vs not
- Red-flag detection (promotes care-seeking recommendation to priority 01)
- Prohibited-output-phrase enforcement (no diagnostic claims)
- Full determinism verified: identical input → identical output on two executions

### Knowledge base
- 25 documents loaded from YAML corpus, chunked, embedded, stored in PostgreSQL
- Multi-query retrieval + Reciprocal Rank Fusion (RRF) across up to 4 queries per k=6
- Exact cosine search via numpy matrix product (no approximate index required at this scale)

### Explanation
- Ordered trace of computed values, evidence citations with document and page references
- Unaddressed indicator count (items the text did not settle)
- Standing limitations injected from the ruleset YAML

### Frontend (11 pages)
- `/` Home page
- `/assessment` Symptom input (text + voice), result display, follow-up questions
- `/history` Stored assessment list with delete
- `/evidence` Knowledge base browser
- `/dashboard` Aggregate statistics charts
- `/model` Running model configuration
- `/languages` Per-language support details
- `/care` Nearby diabetes care facility search (OpenStreetMap, no key needed)
- `/login` Sign-in page (browser OTP + Google; shown only when `AUTH_ENABLED=true`)
- `/cohort` Clinical dataset exploration
- `/about` Disclaimer and research limitations

### Authentication (optional, `AUTH_ENABLED=false` by default)
- Phone OTP with configurable transport: `LOG` (development) or `TWILIO` (production)
- Google OAuth ID-token exchange
- Server-side session revocation
- `LOG` transport refuses to run in `APP_ENV=production`

### Care navigation
- OpenStreetMap / Overpass API provider (no API key)
- Google Places provider (requires `CARE_GOOGLE_PLACES_API_KEY`)
- Configurable radius (default 10 km, max 25 km)

### Infrastructure
- Docker Compose 3-service stack with health checks
- Alembic migrations (6 files) run automatically on container start via `entrypoint.sh`
- Structured JSON or console logging with request correlation IDs
- Configuration fingerprint recorded with every assessment for reproducibility
- Interactive API docs at `/api/docs` (disabled in `APP_ENV=production`)

---

## 8. Partially Implemented Features

### Supervised NER backend (`token_classification`)
- **What exists:** `backend/app/nlp/token_classifier.py`, training script
  `ml/scripts/train_ner.py`, the full `HYBRID` and `TOKEN_CLASSIFICATION` extraction
  modes in `config.py` and `extraction.py`
- **What is missing:** A fine-tuned checkpoint. `CLINICAL_MODEL_LOCAL_PATH` is unset.
  The endpoint reports `available: false` for the supervised backend at runtime.
- **How to complete:** Run `ml/scripts/train_ner.py` with labelled data, set
  `CLINICAL_MODEL_LOCAL_PATH` to the output directory, set
  `EXTRACTION_BACKEND=token_classification` or `hybrid`.

### Morphological analysis for Dravidian verb inflection
- `morphological_forms()` exists in `backend/app/nlp/terminology.py` and handles
  Telugu, Kannada, Malayalam and Tamil agglutinative suffixes.
- **Not wired into the extraction path.** It is called only by tests.
- Hindi verb inflection (`jal raha hai` / `जल रहा है`) is a declared failing case
  (`frag_3` in `ml/data/multilingual/messy_cases.yaml`).

### Follow-up question persistence
- The result page can ask about unaddressed screening items.
- **Answers are not stored** — they live only in the open browser tab.
- The `AssessmentExplanation` table has columns for follow-up state that are never written.

### Encoder comparison / supervised evaluation
- `ml/scripts/compare_encoders.py` and `ml/scripts/evaluate_ner.py` are implemented
  and runnable.
- The comparison between zero-shot grounding and fine-tuned NER has not been run end-to-end
  because no fine-tuned checkpoint exists yet.

---

## 9. Pending Development Tasks

The following are stated in `docs/LIMITATIONS.md` as the most valuable next steps,
roughly ordered by value:

1. **Ethics approval and clinician collaboration** — required before any of the
   clinical tasks below.
2. **Real patient narrative corpus, clinician-annotated** — the 73 current examples
   are all author-constructed.
3. **Second annotator + inter-annotator agreement** — single-annotator annotation is
   the current state.
4. **Fine-tune and evaluate the supervised NER backend** (`train_ner.py` exists;
   needs labelled data and a checkpoint).
5. **Confidence calibration** — scores are cosine similarities, not probabilities.
6. **Devanagari morphological normalisation** — likely cause of Hindi underperforming
   Hinglish (F1 0.838 vs 0.930).
7. **Persist follow-up question answers** — the schema accommodates it; the write path
   does not exist.
8. **Endpoint-level authorisation and rate limiting** — mandatory before any public
   deployment.
9. **HttpOnly cookie session transport** — current bearer token is readable by page
   script.
10. **Google sign-in token verification via JWKS** — currently uses `tokeninfo`
    endpoint (requires Google reachability).
11. **Baseline comparisons** — keyword baseline, prompted LLM comparison.
12. **Systematic ablation study** — four scoring factors have not been ablated.
13. **FAISS vector index** — `VectorStoreBackend.FAISS` is configured but only the
    `numpy` backend is exercised.
14. **Romanised Dravidian support** — no Hinglish-equivalent marker lexicons for
    Telugu/Kannada/Malayalam/Tamil.
15. **Frontend API URL as runtime config** — currently baked in at Vite build time.
16. **Load testing** — concurrency, memory and model thread-safety are unmeasured.

---

## 10. Known Bugs

All are documented in `docs/LIMITATIONS.md`. The ones most likely to surface during
development:

| Bug | Trigger | Location |
|---|---|---|
| Progressive aspect not grounded | `jal raha hai` / `जल रहा है` | `extraction.py` — verb stem `जल` conflicts with water noun |
| Attribute attaches to wrong symptom | Complex multi-symptom sentences | `extraction.py` — proximity-based, not syntactic |
| Duration attributed to all symptoms | Multiple durations in one sentence | `temporal.py` — max-duration heuristic |
| Uppercase Latin degrades matching | `BURNING` or `NUMBNESS` | `encoder.py` — no case folding before embedding |
| Cross-script match disabled | Any romanised/Devanagari synonym pair | Intentional; re-enable via `EXTRACTION_ALLOW_CROSS_SCRIPT_MATCH=true` with higher threshold |
| English F1 rests on 2 gold entities | English test examples | Small dataset — 2 entities does not constitute a reliable result |
| OTP `LOG` transport allowed in test env | `APP_ENV=test` only refuses `production` | `auth/providers.py` |

---

## 11. Dataset Information

### Construction set (committed)

**Location:** `ml/data/`

| File | Contents |
|---|---|
| `raw/constructed_examples.yaml` | 73 labelled examples, all author-constructed |
| `multilingual/messy_cases.yaml` | 41 adversarial cases (bad grammar, spelling, negation, code-mix) |
| `multilingual/parallel_cases.yaml` | Parallel sentences across 7 languages for cross-lingual agreement |
| `splits/train.jsonl` | ~45 examples |
| `splits/dev.jsonl` | ~13 examples |
| `splits/test.jsonl` | ~15 examples |
| `splits/manifest.json` | Split provenance and version |

**Caution:** Thresholds were calibrated on pooled train+dev. Test figures are optimistic
because the test split was visible during development. `dev` F1 is the more honest number.

### Clinical cohort (NOT committed — patient data)

**Location:** `data/raw/` (git-ignored)

| File | Description |
|---|---|
| `non diabetic dataset copy.xlsx` | Primary cohort: 82 subjects, nerve-fibre density + conduction measurements |
| `Mastersheet.xlsx` | 15-patient DFU trial — excluded from modelling |

**Critical facts:**
- No neuropathy diagnosis label exists in the dataset. The only label is glycaemic group
  (NGT / IGT / diabetes <10y / diabetes 10+y).
- The baseline model (`ml/models/clinical_dysglycaemia_logistic_regression.joblib`)
  predicts **glycaemic status, not neuropathy**.
- Self-reported symptoms are not significantly associated with any objective nerve-damage
  measure in this cohort (Spearman ρ = −0.155, p = 0.193 for IENFD; full table in
  `docs/LIMITATIONS.md`). This is the project's most important finding.
- Raw data is not committed and must not be redistributed (licence undocumented in
  supplied material).

### Preprocessing pipeline

Scripts in `ml/scripts/` in execution order:

```
prepare_clinical_dataset.py    → data/processed/cohort.csv (git-ignored)
profile_clinical_dataset.py    → ml/reports/dataset_profile.json
build_dataset.py               → ml/data/splits/*.jsonl
train_clinical_baselines.py    → ml/models/*.joblib + ml/reports/clinical_baselines.json
calibrate_threshold.py         → ml/reports/threshold_calibration.json
compare_encoders.py            → ml/reports/encoder_comparison.json
evaluate_ner.py                → ml/reports/ner_evaluation.json
evaluate_decision.py           → ml/reports/decision_evaluation.json
evaluate_robustness.py         → ml/reports/robustness_evaluation.json
evaluate_cross_language.py     → ml/reports/cross_language_evaluation.json
evaluate_retrieval.py          → ml/reports/retrieval_evaluation.json
evaluate_messy_input.py        → ml/reports/messy_input_evaluation.json
evaluate_input_methods.py      → ml/reports/input_method_evaluation.json
```

---

## 12. Transformer Models and Clinical Knowledge Integration

### Models

| Role | Model | Size | Purpose |
|---|---|---|---|
| Retrieval / concept grounding | `sentence-transformers/LaBSE` rev `836121a` | 471M params, 768-dim | Zero-shot span embedding, knowledge retrieval |
| Clinical NER backbone | `google/muril-base-cased` | ~236M params | Token classification (not yet fine-tuned) |

**Model selection rationale (measured, not assumed):** LaBSE was selected over
`paraphrase-multilingual-MiniLM-L12-v2` because MiniLM's separation margins were
negative for Telugu, Kannada, Malayalam, Tamil — meaning unrelated terms scored
higher than synonyms (see `ml/reports/encoder_comparison.json`). LaBSE's margins
are uniformly positive across all five Indic languages (+0.238 to +0.270).

### Knowledge base

| Resource | Location | Contents |
|---|---|---|
| Corpus documents | `knowledge/corpus/*.yaml` | 25 clinical reference documents |
| Terminology | `knowledge/terminology/symptoms.yaml` | 54 concepts, 486 variants (Devanagari + Hinglish + English) |
| Anatomy | `knowledge/terminology/anatomy_attributes.yaml` | Body location terms |
| Risk history | `knowledge/terminology/risk_history.yaml` | Risk factor terms |
| Decision rules | `knowledge/rules/decision_rules.yaml` | MNSI-Q mapping, bands, recommendations, red flags |
| Negation | `knowledge/linguistics/negation.yaml` | Hindi/English negation cues |
| Normalisation | `knowledge/linguistics/normalization.yaml` | Character substitution rules |
| Temporal | `knowledge/linguistics/temporal.yaml` | Duration expression patterns |
| Localisation | `knowledge/localization/{en,hi,hinglish,kn,ml,ta,te}.yaml` | UI + clinical strings per language |

**Terminology coverage:**

| Language | Concepts with validated term |
|---|---|
| English, Hindi | 54 / 54 |
| Hinglish | 52 / 54 |
| Telugu, Kannada, Malayalam, Tamil | 5 / 54 (burning, numbness, pain, leg, foot) |

---

## 13. Installation and Execution

### Prerequisites

- Docker Desktop (for the full stack)
- Python ≥3.11 and Node.js ≥18 (for local development without Docker)
- Git

### Quick start (Docker)

```bash
git clone https://github.com/tejtarun272-ui/DN-CDSS
cd DN-CDSS
cp .env.example .env
# Edit .env: set POSTGRES_PASSWORD, DATABASE_URL credential to match
docker compose up -d
# Wait for health checks (~30 s on first run, models download lazily)
```

| Service | URL |
|---|---|
| Frontend | http://localhost:5180 |
| Backend API | http://localhost:8010 |
| Swagger docs | http://localhost:8010/api/docs |
| PostgreSQL | localhost:5434 |

### Backend (local, without Docker)

```bash
# From repository root
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt

# Database must be running (Docker or local PostgreSQL)
# Edit .env to point DATABASE_URL at the correct host/port

# Run migrations
cd backend
alembic upgrade head

# Load knowledge base and seed terminology
cd ..
python scripts/init_knowledge.py

# Start API server
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8010 --reload
```

### Frontend (local)

```bash
cd frontend
npm install
# Set VITE_API_BASE_URL in .env if API is not on localhost:8010
npm run dev    # dev server on http://localhost:5173
npm run build  # production build to frontend/dist/
```

### Download transformer models

```bash
# From repository root with .venv active
python scripts/download_models.py
# Downloads LaBSE and MuRIL to MODEL_CACHE_DIR (or ~/.cache/huggingface)
```

### Run ML evaluation scripts

```bash
# From repository root with .venv active
# Example: re-run NER evaluation
python ml/scripts/evaluate_ner.py
# Output → ml/reports/ner_evaluation.json
```

---

## 14. Environment Variables

Full reference in `.env.example`. Key variables for a working development setup:

| Variable | Required | Default | Notes |
|---|---|---|---|
| `DATABASE_URL` | Yes | — | `postgresql+psycopg://user:pass@host:port/db` |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | Yes (Docker) | — | Docker Compose container provisioning |
| `POSTGRES_PORT` | No | `5432` | Mapped host port in Compose |
| `APP_ENV` | No | `development` | `development` / `test` / `production` |
| `CLINICAL_MODEL_NAME` | No | `google/muril-base-cased` | NER backbone |
| `CLINICAL_MODEL_LOCAL_PATH` | No | unset | Path to fine-tuned NER checkpoint |
| `RETRIEVAL_MODEL_NAME` | No | `sentence-transformers/LaBSE` | Grounding + retrieval encoder |
| `RETRIEVAL_MODEL_REVISION` | No | `836121a...` | Pin for reproducibility |
| `EXTRACTION_BACKEND` | No | `embedding_similarity` | `embedding_similarity` / `token_classification` / `hybrid` |
| `EXTRACTION_MIN_SIMILARITY` | No | `0.84` | Calibrated on train+dev; do not lower without re-calibrating |
| `MODEL_LOAD_ON_STARTUP` | No | `false` | Set `true` to pre-warm models at boot |
| `MODEL_DEVICE` | No | `auto` | `auto` / `cpu` / `mps` / `cuda` |
| `AUTH_ENABLED` | No | `false` | Enable optional sign-in |
| `AUTH_GOOGLE_CLIENT_ID` | No | unset | Required for Google sign-in |
| `AUTH_OTP_TRANSPORT` | No | `log` | `log` (dev) or `twilio` (prod) |
| `AUTH_TWILIO_ACCOUNT_SID` / `AUTH_TWILIO_AUTH_TOKEN` | No | unset | Required for SMS OTP |
| `CARE_SEARCH_PROVIDER` | No | `openstreetmap` | `openstreetmap` (no key) or `google_places` |
| `CARE_GOOGLE_PLACES_API_KEY` | No | unset | Required for Google Places |
| `VITE_API_BASE_URL` | Frontend build | `http://localhost:8010` | Baked in at build time |
| `LOG_INCLUDE_USER_TEXT` | No | `false` | Never set `true` in production — clinical text in logs |

---

## 15. Actual Test Results

All tests run against the development stack (Apple Silicon, macOS, Python 3.14,
PyTorch 2.14, no GPU).

### Unit and integration tests

| Suite | Command | Count | Result |
|---|---|---|---|
| Backend (pytest) | `python -m pytest backend/tests/ -q` | **374 tests** | ✅ All pass, 2 harmless deprecation warnings |
| Frontend (vitest) | `npx vitest run` (in `frontend/`) | **152 tests** | ✅ All pass, 1 cosmetic `act()` warning |

Backend warnings: `httpx`/`starlette` compatibility (no functional impact).
Frontend warning: React `act()` in `CommandPalette.test.tsx` (cosmetic).

### ML evaluation (from committed `ml/reports/`)

**NER — zero-shot embedding similarity (37 gold entities, test split)**

| Metric | Value |
|---|---|
| Strict precision | 0.9412 |
| Strict recall | 0.8649 |
| **Strict F1** | **0.9014** |
| Relaxed F1 | 0.9315 |
| Concept-set F1 | 0.8636 |
| Negation accuracy | 1.0000 (on found entities only) |
| Hindi F1 | 0.9744 (support 20) |
| Hinglish F1 | 0.6667 (support 8) |
| English F1 | 0.6667 (support 2 — not reliable) |
| Mixed F1 | 1.0000 (support 7) |

**Decision engine (15 test examples)**

| Mode | Indicator F1 | Band accuracy | Score MAE |
|---|---|---|---|
| Gold entities | 1.0000 | 1.0000 | 0.0 |
| Full pipeline | 0.8750 | 0.8667 | 0.4 |

**Robustness (73 examples, perturbation stability)**

| Perturbation | Mean Jaccard |
|---|---|
| Whitespace normalisation | 1.0000 |
| Devanagari digit variants | 1.0000 |
| Punctuation removed | 0.9954 |
| Character repetition | 0.9418 |
| Case folding (uppercase Latin) | 0.5935 ← known weakness |
| Mean latency (extraction stage only) | 105.7 ms |
| p90 latency | 59.4 ms |

**Messy input (41 adversarial cases)**

| Metric | Value |
|---|---|
| Overall accuracy | 0.9756 |
| Language detection accuracy | 1.0000 |
| Negation accuracy | 1.0000 |
| Mean latency | 114 ms |
| LLM calls per assessment | **0** |

**Cross-language agreement (parallel sentences)**

| Metric | Value |
|---|---|
| Mean agreement with expected | 1.0000 |
| Mean pairwise Jaccard agreement | 0.9306 |
| Negation accuracy | 1.0000 |

**Retrieval (15 examples, k=6)**

| Metric | Value |
|---|---|
| Precision@6 | 0.6133 |
| Recall@6 | 0.4813 |
| MRR | 0.8667 |
| NDCG@6 | 0.7188 |
| Hit rate | 0.9333 |

*Relevance judgements are distant supervision, not human annotations.*

**Clinical baseline (glycaemic status, NOT neuropathy)**

- Model: Logistic Regression on 63 complete cases
- Target: glycaemic group (NGT/IGT vs diabetes)
- ROC-AUC: 0.726 ± 0.118 (5-fold repeated CV)
- This model is **not used** during symptom assessment.

---

## 16. Recommended Next Development Steps

Ordered by impact and dependency:

### Immediate (no data or ethics required)

1. **Wire morphological analysis into extraction** (`terminology.py:morphological_forms()`
   is implemented but not called from the extraction path). Fix the progressive-aspect
   miss for Hindi.

2. **Persist follow-up question answers** — the `assessment_explanations` table has
   space; add a `PATCH /assessment/{id}/followup` endpoint and a write path in
   `assessment_service.py`.

3. **Fix uppercase Latin embedding** — apply `.lower()` before calling
   `encoder.TextEncoder.encode()` for Latin-script spans. This would fix the
   worst-performing perturbation slice (case stability: 0.5935).

4. **Add endpoint authorisation** — add a dependency in `api/deps.py` that checks the
   session bearer token, and apply it to mutating endpoints at minimum.

5. **Frontend API URL as runtime config** — pass `VITE_API_BASE_URL` at container
   start via nginx env-subst rather than baking it at build time.

### Medium term (requires labelled data or external service)

6. **Fine-tune MuRIL for NER** — run `ml/scripts/train_ner.py`, set
   `CLINICAL_MODEL_LOCAL_PATH`, then run `ml/scripts/evaluate_ner.py` again to
   produce the zero-shot vs supervised comparison the dissertation describes.

7. **Extend Dravidian terminology** — `scripts/add_dravidian_terminology.py` exists
   as a scaffold. Add validated Telugu/Kannada/Malayalam/Tamil terms for the remaining
   49 concepts.

8. **Switch Google sign-in to JWKS** — replace the `tokeninfo` call in
   `backend/app/auth/providers.py` with local JWT verification against Google's JWKS
   endpoint for offline reliability.

### Longer term (requires ethics / clinical partnership)

9. Real patient narratives + clinician annotation.
10. Second annotator + inter-annotator agreement measurement.
11. Baseline comparisons (keyword, prompted LLM).
12. Confidence calibration on a held-out labelled set.
13. Load testing and memory profiling under concurrent requests.

---

## 17. Git History Summary

The project has 10 commits on branch `master`. All commits are on the `master` branch;
no other branches exist. The commit log reflects the actual development sequence:

```
d4234d6  Retract the "no accounts" claim everywhere it was made
a443d29  Stop discarding the answer to "does this instrument even apply here?"
9a6ac21  Add sign-in without making the clinical record identifiable
7b55bb8  Sign in from the browser, and say plainly when the server cannot
5fb0725  Move the depth control to the page it governs, and thin the header
5459d1c  Document the paths the code actually takes, and correct four stale claims
80d6bc1  Reach anything from the keyboard, without inventing anything to reach
4e3bc15  Draw the concept graph from the repository, not from belief
a9e7bd2  Separate what a patient needs to read from what a researcher needs to inspect
003a535  Ask what the description left out; sequence what to do next
```

---

*Document generated: December 2026. Based entirely on the actual codebase, evaluation
reports, and documentation in this repository. Contact: tejtarun272-ui on GitHub.*
