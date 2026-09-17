# Deployment

> **No endpoint on this stack requires authentication.** Optional sign-in exists
> ([`AUTHENTICATION.md`](AUTHENTICATION.md)) but adds identity, not authorisation, so
> everything below still assumes a local machine or a private network. Read
> [`SECURITY.md`](SECURITY.md) before exposing it anywhere.

## Docker Compose

```bash
cp .env.example .env        # set POSTGRES_PASSWORD and DATABASE_URL
docker compose up --build
```

Three services:

| Service | Image | Port | Healthcheck |
|---|---|---|---|
| `db` | `postgres:17-alpine` | 5434 → 5432 | `pg_isready` |
| `backend` | built from `docker/backend.Dockerfile` | 8010 → 8000 | `/api/health/live` |
| `frontend` | built from `docker/frontend.Dockerfile` | 5180 → 80 | `wget /` |

`backend` waits for `db` to be **healthy**, so migrations never race the database.

Verified behaviour on a clean volume:

```
[entrypoint] waiting up to 90s for the database
[entrypoint] database is reachable
[entrypoint] applying database migrations
[entrypoint] migrations applied
[entrypoint] ingesting terminology, knowledge corpus and decision rules
[entrypoint] knowledge base ready
[entrypoint] starting: uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Measured resource use once warm: backend ~1.0 GB RSS, frontend ~15 MB, database ~36 MB.
Warm request latency in-container on CPU: **~90 ms**.

## Image design

### Backend

Two stages. The builder installs into `/opt/venv`; the runtime copies only that plus the
application, so `build-essential` and pip caches never ship.

Python **3.12** is used in the image rather than 3.14 because it has the widest wheel
coverage for the ML stack on both `linux/amd64` and `linux/arm64`. The application
supports 3.11+.

Dependencies install from the **CPU-only PyTorch index**, which keeps the image roughly
2 GB smaller than the default CUDA build — pointless weight in a container that has no
GPU.

Requirements are copied alone before the source, so editing a `.py` file does not
trigger a torch reinstall.

Runs as non-root (`appuser`, uid 10001). `HF_HOME=/models` points the Hugging Face cache
at a named volume so a rebuild does not re-download weights. `OMP_NUM_THREADS=4` and
`TOKENIZERS_PARALLELISM=false` stop several small containers on one host from each
spawning as many threads as there are cores.

### Frontend

Built with `node:22-alpine`, served by `nginx:1.27-alpine`. No Node runtime in the final
image.

`docker/nginx.conf` handles two things that matter:

- **SPA history fallback.** `try_files $uri $uri/ /index.html`, without which reloading
  `/analysis/<uuid>` returns 404. Verified: that path returns 200.
- **Cache policy.** Content-hashed assets get `immutable` for a year; `index.html` is
  `no-store`, otherwise browsers keep loading a stale bundle referencing deleted chunks.

## The build-time API URL

Vite **inlines** `VITE_*` variables into the bundle. The API URL is therefore a build
argument, not a runtime variable.

```yaml
frontend:
  build:
    args:
      VITE_API_BASE_URL: ${VITE_API_BASE_URL:-http://localhost:8010}
```

Changing it requires a rebuild:

```bash
docker compose build frontend && docker compose up -d frontend
```

If you would rather configure it at runtime, serve a small `/config.json` from nginx and
fetch it at boot instead of reading `import.meta.env`.

## Volumes

| Volume | Contents | Destroying it |
|---|---|---|
| `pgdata` | PostgreSQL data | loses all assessments |
| `modelcache` | Hugging Face weights | forces a ~470 MB re-download |

```bash
docker compose down          # stop, keep volumes
docker compose down -v       # stop and DESTROY data
```

Bind mounts: `./knowledge` and `./ml/reports` are mounted **read-only**, so knowledge can
be edited on the host and re-ingested without rebuilding:

```bash
docker compose exec backend python /app/scripts/init_knowledge.py
```

## Operations

```bash
docker compose logs -f backend
docker compose logs backend | grep entrypoint
docker compose ps
docker stats --no-stream

curl -s http://localhost:8010/api/health | python3 -m json.tool
curl -s http://localhost:8010/api/health/ready

docker compose exec backend python /app/scripts/init_knowledge.py
docker compose exec backend sh -c "cd /app/backend && alembic current"
docker exec -it dncdss-db psql -U dncdss -d dncdss
```

Backup:

```bash
docker exec dncdss-db pg_dump -U dncdss -d dncdss -Fc > backup-$(date +%F).dump
docker exec -i dncdss-db pg_restore -U dncdss -d dncdss --clean < backup.dump
```

Reference data does not need backing up — it is reproducible from `knowledge/`. Only
assessment data is irreplaceable.

## Production-leaning configuration

If you do put this on a private network:

```bash
APP_ENV=production          # disables /api/docs and hides error detail
APP_DEBUG=false
LOG_FORMAT=json             # for log aggregation
LOG_LEVEL=INFO
LOG_INCLUDE_USER_TEXT=false # must stay false
MODEL_LOAD_ON_STARTUP=true  # no cold-start penalty on a user's first request
CORS_ALLOW_ORIGINS=https://your-frontend-origin
```

Also pin model revisions so a moving branch cannot change behaviour under you:

```bash
RETRIEVAL_MODEL_REVISION=<commit-sha>
CLINICAL_MODEL_REVISION=<commit-sha>
```

And add, outside this repository's scope: TLS termination, authentication, rate limiting,
and a data retention policy.

## Scaling notes

**Stateless backend.** All state is in PostgreSQL, so replicas work — but each replica
loads its own copy of the model (~1 GB RSS each). Set `SKIP_MIGRATIONS=true` and
`SKIP_KNOWLEDGE_INIT=true` on all but one replica so they do not race.

**Vector store.** At 36 chunks, exact NumPy search is optimal. Beyond ~10⁴ chunks,
`VECTOR_STORE_BACKEND=faiss` (needs `pip install faiss-cpu`) or migrating to `pgvector`
becomes worthwhile.

**Index build cost.** The vector index and terminology index are built in-process on
first use and cached. Each replica pays that once.

**Database.** The workload is small writes plus indexed reads. Default pooling
(`DATABASE_POOL_SIZE=5`) is ample for a research deployment.

## Non-Docker deployment

The application does not require Docker. Any PostgreSQL 14+ works; point `DATABASE_URL`
at it and follow [`SETUP.md`](SETUP.md). For a long-running process use a supervisor:

```ini
# /etc/systemd/system/dncdss.service
[Service]
User=dncdss
WorkingDirectory=/opt/dncdss/backend
EnvironmentFile=/opt/dncdss/.env
ExecStart=/opt/dncdss/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8010
Restart=on-failure
```

Serve `frontend/dist` (from `npm run build`) with any static file server, applying the
same SPA fallback and cache rules as `docker/nginx.conf`.

## Troubleshooting

**`port is already allocated`** — another process holds it. `lsof -nP -iTCP:8010
-sTCP:LISTEN`, then change the port in `.env`. Note that the local dev servers and the
compose stack use the same defaults, so stop one before starting the other.

**Backend healthy but `models: degraded`** — nothing is resident yet with lazy loading.
Expected; resolves after the first analysis, or set `MODEL_LOAD_ON_STARTUP=true`.

**First request takes 60–90 s in a fresh container** — the model cache volume is empty.
Pre-warm:

```bash
docker compose exec backend python /app/scripts/download_models.py
```

**`Stored chunk embeddings were produced by a different model`** — you changed the
retrieval model. `docker compose exec backend python /app/scripts/init_knowledge.py
--reembed`.

**Frontend loads but cannot reach the API** — the bundle has the old URL compiled in.
Rebuild the frontend image.

**Password authentication failed after changing `POSTGRES_PASSWORD`** — the old password
persists in the existing volume. Use the old one, `ALTER USER` inside the container, or
`docker compose down -v` (destroys data).
