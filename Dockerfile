# syntax=docker/dockerfile:1

# ---- Frontend build ----
# Built once on the runner's own platform: the output is the same for every architecture.
FROM --platform=$BUILDPLATFORM node:24-slim AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- PO token server (bgutil) ----
# Its npm dependencies, built for the target platform (canvas ships native binaries). Deno in the
# runtime image runs it. The version must match bgutil-ytdlp-pot-provider in pyproject.toml.
# pot-server/ holds upstream's package.json and lockfile with vulnerable packages updated; redo it
# when changing the version (see docs/DESIGN.md).
FROM node:24-bookworm-slim AS potserver
ARG BGUTIL_VERSION=2.0.2
ADD https://github.com/Brainicism/bgutil-ytdlp-pot-provider/archive/refs/tags/${BGUTIL_VERSION}.tar.gz /tmp/bgutil.tar.gz
RUN mkdir /pot \
 && tar -xzf /tmp/bgutil.tar.gz -C /tmp \
 && cd /tmp/bgutil-ytdlp-pot-provider-${BGUTIL_VERSION}/server \
 && cp -r deno.json tsconfig.json src types /pot/
COPY pot-server/package.json pot-server/package-lock.json /pot/
RUN cd /pot && npm ci --omit=dev --no-audit --no-fund

# ---- Runtime ----
FROM python:3.13-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
# yt-dlp needs a JavaScript runtime to solve YouTube's player challenges.
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

# CI passes the date, so a cached copy of this layer never hides a Debian security update for
# longer than a day.
ARG PACKAGES_DATE=""
RUN echo "System packages as of ${PACKAGES_DATE:-the build}" \
 && apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && apt-get install -y --no-install-recommends ffmpeg tini curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-build --no-dev --no-install-project
COPY backend/ ./
RUN uv sync --frozen --no-build --no-dev --no-editable
COPY --from=frontend /src/dist /app/static
# For the dependency check: the web app's packages are bundled into static/, so list them.
COPY frontend/package-lock.json /app/sbom/web/package-lock.json
# The PO token server, with its Deno dependency cache baked in (read-only at runtime).
COPY --from=potserver /pot /opt/bgutil-pot
RUN DENO_DIR=/opt/bgutil-pot/.cache/deno DENO_NO_UPDATE_CHECK=1 \
    deno cache --no-lock /opt/bgutil-pot/src/main.ts
# The browser extension, offered for download on each person's Profile page.
COPY extension/ /app/extension/

ENV PATH=/app/.venv/bin:$PATH \
    YTARR_CONFIG_DIR=/config \
    YTARR_MEDIA_DIR=/media \
    YTARR_STATIC_DIR=/app/static \
    YTARR_POT_SERVER_DIR=/opt/bgutil-pot \
    YTARR_SBOM_DIR=/app/sbom \
    YTARR_EXTENSION_DIR=/app/extension \
    XDG_CACHE_HOME=/config/cache \
    DENO_DIR=/config/cache/deno \
    HOME=/config/home

# The commit CI built from, shown on the System page. Declared late so it doesn't bust the cache.
ARG YTARR_COMMIT=""
ENV YTARR_COMMIT=$YTARR_COMMIT

LABEL org.opencontainers.image.source="https://github.com/BenJonesVA/YTarr" \
      org.opencontainers.image.title="YTarr" \
      org.opencontainers.image.description="Self-hosted YouTube channel subscriptions for Plex"

# Runs unprivileged. Pick the uid:gid that should own your files with compose's `user:`
# (or `docker run --user`); the image never needs root at runtime.
RUN mkdir -p /config /media && chown 1000:1000 /config /media
USER 1000:1000
VOLUME ["/config", "/media"]
EXPOSE 8484
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD curl -fsS http://localhost:8484/api/health || exit 1
ENTRYPOINT ["tini", "--"]
CMD ["ytarr"]
