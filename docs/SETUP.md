# Setup

Verified on macOS 26 (Apple Silicon) with Python 3.14 and Node 26, and inside
`python:3.12-slim` / `node:22-alpine` containers.

## Prerequisites

| | Minimum | Check |
|---|---|---|
| Python | 3.11 | `python3 --version` |
| Node.js | 20 | `node --version` |
| Docker | recent | `docker --version` |
| Disk | ~2 GB | model weights + images |
| RAM | 4 GB | |

No GPU needed. Apple Silicon uses `mps` automatically; elsewhere CPU.

## Ports

Defaults deliberately avoid 5432 / 8000 / 5173, which are commonly occupied:

| Service | Port | Variable |
|---|---|---|
| PostgreSQL | 5434 | `POSTGRES_PORT` |
| Backend API | 8010 | `API_PORT` |
| Frontend | 5180 | `FRONTEND_PORT` |

Check availability: `lsof -nP -iTCP:8010 -sTCP:LISTEN`

If you change `API_PORT`, also update `VITE_API_BASE_URL` and `CORS_ALLOW_ORIGINS`.

---

## Local development

### 1. Configuration

```bash
cp .env.example .env
```

Edit `.env`:

```bash
POSTGRES_PASSWORD=<choose-a-password>
DATABASE_URL=postgresql+psycopg://dncdss:<choose-a-password>@localhost:5434/dncdss
```

The password must match in both places. `.env` is git-ignored — never commit it.

### 2. PostgreSQL

```bash
docker compose up -d db
docker compose ps db      # wait for (healthy)
```

Or use an existing PostgreSQL 14+ instance and point `DATABASE_URL` at it. Create the
database and user first:

```sql
CREATE USER dncdss WITH PASSWORD '...';
CREATE DATABASE dncdss OWNER dncdss;
```

### 3. Python environment

```bash
python3 -m venv .venv
source .venv/bin/activate         # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -r backend/requirements.txt -r backend/requirements-dev.txt
```

Installs ~2 GB including PyTorch. Verify:

```bash
python -c "import torch, transformers; print(torch.__version__, transformers.__version__)"
```

### 4. Pre-download models (optional but recommended)

```bash
python scripts/download_models.py          # ~470 MB
python scripts/download_models.py --check   # report cache state only
python scripts/download_models.py --all     # also MuRIL (~950 MB), only for fine-tuning
```

Without this, the first analysis request pays the download.

### 5. Migrations

```bash
cd backend && alembic upgrade head && cd ..
```

Verify: `docker exec dncdss-db psql -U dncdss -d dncdss -c "\dt"` → 15 tables
(14 + `alembic_version`).

### 6. Knowledge base

```bash
python scripts/init_knowledge.py
```

Expected tail:

```
  documents            : 25 created, 0 updated, 0 unchanged
  chunks               : 36 written, 36 embedded
  concepts             : 78 created, 0 updated
  variants             : 486 written, 486 embedded
  rulesets             : 1 created, 0 updated
```

### 7. Backend

```bash
cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8010
```

Verify:

```bash
curl -s http://127.0.0.1:8010/api/health | python3 -m json.tool
```

All three components should be `ok`. `models` may show `degraded` until the first
analysis — that is expected with lazy loading. Set `MODEL_LOAD_ON_STARTUP=true` to warm
at boot instead.

### 8. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5180>.

### 9. Verify end to end

```bash
curl -s -o /tmp/r.json -w "HTTP %{http_code}\n" -X POST http://127.0.0.1:8010/api/assessment \
  -H 'Content-Type: application/json' \
  -d '{"text":"मेरे पैरों में तीन महीने से जलन और सुन्नपन है"}'
python3 -c "
import json; d=json.load(open('/tmp/r.json'))
print('score', d['decision']['indicator_score'], '/', d['decision']['max_assessable_score'])
print('concepts', [e['concept_key'] for e in d['entities'] if e['concept_key']])"
```

> Do not use `echo "$VAR" > file` in zsh to save the response — `echo` interprets the
> backslash escapes and corrupts the JSON. Use `curl -o`.

---

## Docker (full stack)

```bash
cp .env.example .env      # set POSTGRES_PASSWORD and DATABASE_URL
docker compose up --build
```

First build takes ~10 minutes (CPU PyTorch wheel + model). The entrypoint waits for the
database, applies migrations, ingests the knowledge base, then serves.

```bash
docker compose logs -f backend
docker compose ps
```

Stop the local dev servers first if they hold ports 8010 or 5180.

---

## Verify the whole installation

```bash
cd backend && pytest -q                    # 122 passed
cd frontend && npm test && npm run typecheck && npm run build
python ml/scripts/build_dataset.py --validate-concepts
python ml/scripts/evaluate_ner.py --split test
```

---

## Troubleshooting

### `port is already allocated`

Another process holds the port.

```bash
lsof -nP -iTCP:8010 -sTCP:LISTEN
docker ps --format '{{.Names}}\t{{.Ports}}'
```

Change the port in `.env` (and `VITE_API_BASE_URL` / `CORS_ALLOW_ORIGINS` if it is the
API port).

### `knowledge_base_unavailable` (503)

The knowledge base was not ingested.

```bash
python scripts/init_knowledge.py
curl -s http://127.0.0.1:8010/api/knowledge/status | python3 -m json.tool
```

### `model_unavailable` (503)

Weights are missing or unreachable.

```bash
python scripts/download_models.py --check
python scripts/download_models.py
```

If you are offline and the cache is populated, set `MODEL_OFFLINE=true` to fail fast
instead of waiting on network timeouts.

### `database_unavailable` (503)

```bash
docker compose ps db
docker compose logs db | tail -20
docker exec dncdss-db pg_isready -U dncdss -d dncdss
```

Check the password in `DATABASE_URL` matches `POSTGRES_PASSWORD`. If you changed
`POSTGRES_PASSWORD` after the volume was created, the old password persists in the
volume — either use the old one or reset:

```bash
docker compose down -v      # destroys the database, including assessments
```

### `Stored chunk embeddings were produced by a different model`

You changed `RETRIEVAL_MODEL_NAME`. The retriever refuses to mix vector spaces.

```bash
python scripts/init_knowledge.py --reembed
```

### `unknown function: now()`

An old migration. Regenerate or pull the current one — the schema uses
`CURRENT_TIMESTAMP` for SQLite compatibility.

### First request takes 30–90 seconds

Expected on a cold cache: it downloads the encoder. Pre-download with
`scripts/download_models.py`, and set `MODEL_LOAD_ON_STARTUP=true` to move the load cost
to startup.

### Frontend shows "API unreachable"

```bash
curl -s http://localhost:8010/api/health          # is the backend up?
grep VITE_API_BASE_URL .env                       # does the URL match?
grep CORS_ALLOW_ORIGINS .env                      # does it include the frontend origin?
```

After changing `VITE_*`, restart `npm run dev` — Vite reads env at startup. In Docker,
rebuild the frontend image.

### Devanagari renders as boxes

The webfont did not load (offline, or blocked). Install Noto Sans Devanagari locally, or
ignore it — only rendering is affected, not processing.

### `pytest` collection errors about `app`

Run pytest from `backend/`, or ensure `pythonpath = ["."]` in `backend/pyproject.toml`.

### Slow inference

Check the device:

```bash
curl -s http://127.0.0.1:8010/api/model/info | python3 -c "
import json,sys; d=json.load(sys.stdin)
print([(m['role'], m['device']) for m in d['loaded_models']])"
```

`cpu` on Apple Silicon means `mps` failed a probe — check the startup logs. Reduce
`EXTRACTION_MAX_NGRAM` to cut candidate count if needed.

---

## Configuration reference

Every variable is documented inline in `.env.example`. The ones you are most likely to
change:

| Variable | Default | Effect |
|---|---|---|
| `APP_ENV` | `development` | `production` disables docs and hides error detail |
| `APP_DEBUG` | `true` | include technical detail in error responses |
| `LOG_LEVEL` / `LOG_FORMAT` | `INFO` / `console` | `json` for log aggregation |
| `LOG_INCLUDE_USER_TEXT` | `false` | **keep false**; logs patient text when true |
| `MODEL_LOAD_ON_STARTUP` | `false` | warm models at boot |
| `MODEL_DEVICE` | `auto` | `auto` / `cpu` / `mps` / `cuda` |
| `EXTRACTION_BACKEND` | `embedding_similarity` | or `token_classification` / `hybrid` |
| `EXTRACTION_MIN_SIMILARITY` | 0.62 | grounding threshold |
| `RETRIEVAL_TOP_K` | 6 | evidence passages returned |
| `INPUT_MAX_CHARS` | 2000 | input limit |

Changing any threshold changes `config_fingerprint`, which is recorded per assessment —
so results stay attributable.
