#!/bin/sh
# =============================================================================
# Backend container entrypoint
# =============================================================================
# Brings the service up in a state where the first request can actually be served:
#
#   1. wait for PostgreSQL to accept connections
#   2. apply Alembic migrations
#   3. ingest terminology, knowledge corpus and decision rules (idempotent)
#   4. exec the server
#
# Steps 2 and 3 are safe to repeat: migrations are versioned and ingestion upserts
# by stable keys, so restarting the container does not duplicate anything.
#
# `set -e` matters here: if migrations fail, the container must exit rather than
# start an API that will 503 on every request with a confusing message.
# =============================================================================
set -e

: "${SKIP_MIGRATIONS:=false}"
: "${SKIP_KNOWLEDGE_INIT:=false}"
: "${DB_WAIT_TIMEOUT:=90}"

log() {
    printf '[entrypoint] %s\n' "$1"
}

# -----------------------------------------------------------------------------
# 1. Wait for the database
# -----------------------------------------------------------------------------
if [ -n "$DATABASE_URL" ]; then
    log "waiting up to ${DB_WAIT_TIMEOUT}s for the database"
    elapsed=0
    until python - <<'PY'
import os
import sys

from sqlalchemy import create_engine, text

url = os.environ["DATABASE_URL"]
try:
    engine = create_engine(url, connect_args={"connect_timeout": 3})
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
except Exception:
    sys.exit(1)
sys.exit(0)
PY
    do
        elapsed=$((elapsed + 2))
        if [ "$elapsed" -ge "$DB_WAIT_TIMEOUT" ]; then
            log "database did not become available within ${DB_WAIT_TIMEOUT}s"
            exit 1
        fi
        sleep 2
    done
    log "database is reachable"
fi

# -----------------------------------------------------------------------------
# 2. Migrations
# -----------------------------------------------------------------------------
if [ "$SKIP_MIGRATIONS" != "true" ]; then
    log "applying database migrations"
    cd /app/backend
    alembic upgrade head
    cd /app
    log "migrations applied"
else
    log "skipping migrations (SKIP_MIGRATIONS=true)"
fi

# -----------------------------------------------------------------------------
# 3. Knowledge base
# -----------------------------------------------------------------------------
# This downloads the sentence encoder on a cold cache, which is the slow part of
# a first start. The compose healthcheck allows for it via start_period.
if [ "$SKIP_KNOWLEDGE_INIT" != "true" ]; then
    log "ingesting terminology, knowledge corpus and decision rules"
    python /app/scripts/init_knowledge.py
    log "knowledge base ready"
else
    log "skipping knowledge ingestion (SKIP_KNOWLEDGE_INIT=true)"
fi

# -----------------------------------------------------------------------------
# 4. Start the server
# -----------------------------------------------------------------------------
log "starting: $*"
exec "$@"
