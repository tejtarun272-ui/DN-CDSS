# AGENTS.md — Codex Development Instructions for DN-CDSS

This file tells OpenAI Codex (and any other AI coding agent) how to work safely and
correctly on this repository. Read it before making any change.

---

## 1. What this project is

**DN-CDSS** is a dissertation research prototype — a multilingual clinical decision
support system for diabetic neuropathy symptom screening. It is **not a production
medical system**. It accepts free-text symptom descriptions in English, Hindi, Telugu,
Kannada, Malayalam, Tamil, Hinglish and code-mixed text, runs a transformer NLP
pipeline, and produces an explainable assessment against a published screening
questionnaire (MNSI-Q).

The full context is in `PROJECT_HANDOVER.md`. Read it before writing code.

---

## 2. Architecture rules (never violate these)

### Clinical knowledge is data, not code

All symptom names, Hindi/Hinglish spellings, scoring thresholds, citations and
recommendation wording live in `knowledge/` YAML files. **Do not hardcode clinical
content in Python or TypeScript.** The decision engine (`backend/app/decision/engine.py`)
contains no symptom names and no thresholds — keep it that way.

### The frontend renders; the backend decides

The frontend (`frontend/src/`) contains no clinical logic and no thresholds. It renders
whatever the API returns. Never add clinical rules, scoring or terminology to the
frontend.

### One serialisation path

`POST /api/assessment` re-reads from the database before returning (step 16 in the
request flow). Do not short-circuit this by returning the in-memory result. The test
`test_stored_assessment_round_trips_identically` guards this.

### Configuration over literals

Every threshold, model name, path, and behavioural flag is a pydantic-settings field
in `backend/app/core/config.py` and read from the environment. Never add a new literal
value to application code — add it to `Settings`, `.env.example`, and read it via
`get_settings()`.

---

## 3. Technology constraints

| Layer | Stack | Do not change |
|---|---|---|
| Backend language | Python ≥3.11 | |
| Web framework | FastAPI 0.141.1 | |
| ORM | SQLAlchemy 2.0 | |
| Migrations | Alembic | Never alter committed migration files |
| DB | PostgreSQL 17 | |
| ML inference | PyTorch + HuggingFace Transformers | Only `encoder.py` touches PyTorch |
| Retrieval encoder | LaBSE rev `836121a` | Changing the revision invalidates stored embeddings |
| Frontend language | TypeScript (strict) | |
| Frontend framework | React 19 + Vite 8 | |
| CSS | Tailwind CSS v4 | |
| State management | TanStack Query v5 | |
| Test runner (backend) | pytest | |
| Test runner (frontend) | Vitest | |

---

## 4. Running the project

### Full stack (Docker)

```bash
docker compose up -d
# Frontend: http://localhost:5180
# Backend:  http://localhost:8010
# API docs: http://localhost:8010/api/docs
```

### Backend only (local dev)

```bash
source .venv/bin/activate
cd backend
alembic upgrade head          # run migrations
uvicorn app.main:app --host 0.0.0.0 --port 8010 --reload
```

### Frontend only (local dev)

```bash
cd frontend
npm install
npm run dev    # http://localhost:5173
```

### Run all tests

```bash
# Backend (374 tests, ~18-28 s)
source .venv/bin/activate
python -m pytest backend/tests/ -q

# Frontend (152 tests, ~4 s)
cd frontend && npx vitest run
```

Both suites must pass before any commit. If they do not pass after your change, fix
the failure — do not skip or delete tests.

---

## 5. Making changes — step by step

1. **Understand before changing.** Read the relevant source file(s) and the
   corresponding doc in `docs/` before writing a line.
2. **Never modify a committed Alembic migration.** Add a new revision with
   `alembic revision --autogenerate -m "description"` and check it.
3. **New DB column?** Add it to `backend/app/db/models.py`, generate a migration,
   and update the corresponding schema in `backend/app/schemas/`.
4. **New config value?** Add it to `backend/app/core/config.py` as a typed
   pydantic field, add it to `.env.example` with a placeholder, and read it
   via `get_settings()`.
5. **New knowledge content?** Edit the YAML files in `knowledge/`, not Python.
   Re-load the knowledge base with `python scripts/init_knowledge.py`.
6. **New API endpoint?** Add a router function in the appropriate file under
   `backend/app/api/routes/`, register it in `backend/app/main.py`, and add
   a Pydantic response model in `backend/app/schemas/`.
7. **Frontend change?** Check that all TypeScript types come from the API types
   in `frontend/src/lib/types.ts`. Do not duplicate type definitions.
8. **Run tests.** Fix any failures before committing.
9. **Update docs** in `docs/` if behaviour changes.

---

## 6. File and path conventions

| Pattern | Rule |
|---|---|
| `backend/app/nlp/` | NLP pipeline modules. Only `encoder.py` imports torch/transformers |
| `backend/app/decision/engine.py` | No clinical terms. Generic rule evaluator only |
| `backend/app/core/config.py` | Single source of all configuration. No literals elsewhere |
| `knowledge/*.yaml` | All clinical content. Human-readable, non-programmer-editable |
| `ml/scripts/` | Standalone evaluation and training scripts. Run from repo root with venv |
| `ml/reports/` | JSON outputs of evaluation scripts. Git-ignored; reproduced by scripts |
| `docs/` | Reference documentation. Keep accurate. Update when behaviour changes |
| `.env` | Never commit. Contains real credentials |
| `.env.example` | Always commit. Placeholder values only |
| `data/raw/` | Never commit. Patient data, git-ignored |
| `frontend/dist/` | Never commit. Build output, git-ignored |
| `.venv/` `node_modules/` | Never commit. Git-ignored |

---

## 7. Security rules (hard constraints)

- **Never commit `.env`.** It contains a real database password.
- **Never commit `data/raw/`** or any file containing patient-level data.
- **Never hardcode credentials, API keys or tokens** in any source file.
- **Never log clinical text.** `LOG_INCLUDE_USER_TEXT=false` is the default and must
  stay the default in any new logging call. Free text submitted by a user is clinical
  content, not debug data.
- **Never return raw exception stack traces to the client.** All exception handlers
  are in `backend/app/main.py`. Do not add `raise` or unhandled exceptions in route
  handlers.
- **Never echo submitted values in validation error messages.** Field names and
  constraints are safe; the submitted value is not.
- If you add a new API key or credential, add it only to `.env.example` as a
  placeholder, and read it from `Settings` in `config.py`.

---

## 8. Medical / clinical content rules

- **Never invent or modify clinical content.** Do not add terminology, modify scoring
  thresholds, or change recommendation wording without explicit instruction from the
  project owner.
- **Never claim diagnostic capability.** The system reports symptom indicators. It does
  not diagnose. Any new user-facing text must be consistent with the disclaimer in
  `knowledge/rules/decision_rules.yaml` (`standing_limitations`) and the UI footer.
- **Never fabricate evaluation numbers.** Metrics in `docs/` and `README.md` come from
  `ml/reports/`. If a report does not exist, say "not yet evaluated" — do not invent
  figures.
- If you change the `EXTRACTION_MIN_SIMILARITY` threshold, re-run
  `ml/scripts/calibrate_threshold.py` and update `ml/reports/threshold_calibration.json`.

---

## 9. Currently unavailable features (do not fake)

| Feature | Why unavailable | What to do |
|---|---|---|
| Supervised NER (`token_classification` mode) | No fine-tuned checkpoint | Set `CLINICAL_MODEL_LOCAL_PATH` after running `ml/scripts/train_ner.py` |
| Dravidian clinical terminology beyond 5 concepts | No validated source | Use `scripts/add_dravidian_terminology.py` scaffold with real validated terms |
| Follow-up answer persistence | Write path not implemented | Add `PATCH /assessment/{id}/followup` endpoint |
| FAISS vector index | Not exercised | Switch `VECTOR_STORE_BACKEND=faiss` after installing `faiss-cpu` |
| Twilio SMS OTP | Needs `AUTH_TWILIO_*` env vars | Set them and set `AUTH_OTP_TRANSPORT=twilio` |
| Google sign-in | Needs `AUTH_GOOGLE_CLIENT_ID` | Set it and set `AUTH_ENABLED=true` |
| Morphological analysis in extraction | `morphological_forms()` exists but is not called from extraction path | Wire it in `backend/app/nlp/terminology.py` |

Do not add code that pretends these features work when they do not.

---

## 10. Git workflow

- **Branch from `master`** for every change.
- **Never force-push.** Never rewrite history.
- **Never delete the `master` branch.**
- Commit messages: use the existing style — present-tense, one sentence describing
  *what changed and why*, e.g. `Wire morphological_forms() into extraction path`.
- After every change: `python -m pytest backend/tests/ -q` and
  `cd frontend && npx vitest run`. Both must pass.
- Do not commit `ml/reports/*.json` as part of normal development — they are
  generated artefacts. The `.gitignore` excludes them.

---

## 11. Locating things quickly

| "I need to change..." | File(s) |
|---|---|
| A scoring threshold or clinical rule | `knowledge/rules/decision_rules.yaml` |
| A Hindi/Hinglish term | `knowledge/terminology/symptoms.yaml` |
| A negation cue | `knowledge/linguistics/negation.yaml` |
| A UI string in Hindi | `knowledge/localization/hi.yaml` + `frontend/src/locales/hi/ui.json` |
| The similarity threshold | `.env` → `EXTRACTION_MIN_SIMILARITY` (or `config.py` default) |
| The extraction algorithm | `backend/app/nlp/extraction.py` |
| The negation algorithm | `backend/app/nlp/negation.py` |
| Duration parsing | `backend/app/nlp/temporal.py` |
| The transformer encode call | `backend/app/nlp/encoder.py` |
| The decision evaluator | `backend/app/decision/engine.py` |
| The assessment orchestration | `backend/app/services/assessment_service.py` |
| The assessment API endpoint | `backend/app/api/routes/assessment.py` |
| The auth logic | `backend/app/auth/service.py` + `providers.py` |
| The care search | `backend/app/care/service.py` + `providers.py` |
| The API types used by the frontend | `frontend/src/lib/types.ts` |
| The API client | `frontend/src/lib/api.ts` |
| The i18n system | `frontend/src/lib/i18n.tsx` |
| The speech input | `frontend/src/lib/speech.ts` + `useSpeechRecognition.ts` |
| The concept graph component | `frontend/src/components/ConceptGraph.tsx` |
| The assessment result page | `frontend/src/pages/AssessmentPage.tsx` |
| Alembic migrations | `backend/alembic/versions/` |
| All configuration fields | `backend/app/core/config.py` |
| All database tables | `backend/app/db/models.py` |
| Known bugs and limitations | `docs/LIMITATIONS.md` |
| Recommended next steps | `PROJECT_HANDOVER.md` §9 |

---

## 12. Expected test output

After any change, running the full test suite should produce approximately:

```
# Backend
374 passed, 2 warnings in ~18-28s
(Warnings: httpx/starlette deprecation — harmless, do not suppress)

# Frontend
Test Files  12 passed (12)
Tests  152 passed (152)
(Warning: React act() in CommandPalette.test.tsx — cosmetic)
```

If your change reduces the test count or introduces failures, fix them. Do not delete
or skip existing tests to make the suite pass.
