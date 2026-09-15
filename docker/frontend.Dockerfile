# =============================================================================
# Frontend image
# =============================================================================
# Vite inlines `VITE_*` variables into the bundle at build time, so the API URL
# must be supplied as a build argument rather than a runtime environment
# variable. Changing the API URL therefore requires a rebuild - noted in
# docs/DEPLOYMENT.md.
#
# The result is static files served by nginx; no Node runtime ships in the final
# image.
# =============================================================================

# -----------------------------------------------------------------------------
# Stage 1: build
# -----------------------------------------------------------------------------
FROM node:22-alpine AS builder

WORKDIR /build

# Lockfile-first so the dependency layer caches independently of source changes.
COPY frontend/package.json frontend/package-lock.json* ./
# `npm ci` when a lockfile exists (exact, reproducible), otherwise fall back.
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi

COPY frontend/ ./

ARG VITE_API_BASE_URL=http://localhost:8010
ARG VITE_APP_NAME="DN-CDSS Hindi"
ARG VITE_REQUEST_TIMEOUT_MS=180000
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL \
    VITE_APP_NAME=$VITE_APP_NAME \
    VITE_REQUEST_TIMEOUT_MS=$VITE_REQUEST_TIMEOUT_MS

# `vite build` alone: type checking runs in CI and in `npm run build` locally, and
# a type error must not block an image build from a known-good commit.
RUN npx vite build

# -----------------------------------------------------------------------------
# Stage 2: serve
# -----------------------------------------------------------------------------
FROM nginx:1.27-alpine AS runtime

COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /build/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget --quiet --tries=1 --spider http://127.0.0.1/ || exit 1

CMD ["nginx", "-g", "daemon off;"]
