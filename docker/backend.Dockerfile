# =============================================================================
# Backend image
# =============================================================================
# Two-stage build. The builder installs dependencies into a virtual environment;
# the runtime stage copies only that environment plus the application source, so
# the compilers and pip caches needed to build wheels never reach the final image.
#
# Python 3.12 is used here rather than 3.14 because it has the widest wheel
# coverage for the ML stack on linux/amd64 and linux/arm64. The application
# supports 3.11+ (see backend/pyproject.toml).
# =============================================================================

# -----------------------------------------------------------------------------
# Stage 1: build dependencies
# -----------------------------------------------------------------------------
FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1

# build-essential is required to compile any sdist-only transitive dependency.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Requirements are copied alone so the dependency layer is cached independently
# of application source changes - editing a .py file must not trigger a torch
# reinstall.
COPY backend/requirements.txt /tmp/requirements.txt

# The CPU-only PyTorch index keeps the image roughly 2 GB smaller than the
# default CUDA build, which is pointless in this container.
RUN pip install --upgrade pip \
    && pip install --extra-index-url https://download.pytorch.org/whl/cpu \
       -r /tmp/requirements.txt

# -----------------------------------------------------------------------------
# Stage 2: runtime
# -----------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    # Keep Hugging Face caches on the mounted volume so a rebuild does not
    # re-download model weights.
    HF_HOME=/models \
    HF_HUB_DISABLE_PROGRESS_BARS=1 \
    # Threads are capped because several small containers on one host otherwise
    # each spawn as many OpenMP threads as there are cores and thrash.
    OMP_NUM_THREADS=4 \
    TOKENIZERS_PARALLELISM=false

# curl is used by the compose healthcheck; libgomp1 is required by torch.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv

# Run as a non-root user. Containers that write to a mounted model cache still
# need ownership of it, hence the explicit chown.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /models /app/var \
    && chown -R appuser:appuser /models /app

WORKDIR /app

# Application source. `knowledge/` is also mounted read-only by compose so it can
# be edited on the host, but it is copied here too so the image runs standalone.
COPY --chown=appuser:appuser backend/ /app/backend/
COPY --chown=appuser:appuser knowledge/ /app/knowledge/
COPY --chown=appuser:appuser ml/scripts/ /app/ml/scripts/
COPY --chown=appuser:appuser ml/data/ /app/ml/data/
COPY --chown=appuser:appuser scripts/ /app/scripts/
COPY --chown=appuser:appuser docker/entrypoint.sh /app/entrypoint.sh

RUN chmod +x /app/entrypoint.sh

USER appuser

# Settings resolve relative resource paths against the repository root, which is
# /app inside the container.
ENV PYTHONPATH=/app/backend

EXPOSE 8000

# The entrypoint waits for PostgreSQL, applies migrations and ingests the
# knowledge base before starting the server, so a fresh volume comes up ready.
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--app-dir", "/app/backend"]
