# The game server and the driver. Build context is the PARENT directory, so
# the engine at ../magic-cards-model (a path dependency) is in scope.
FROM --platform=$BUILDPLATFORM node:24.21.0-slim AS web
WORKDIR /build/web
COPY magic-cards-model-api/web/package.json magic-cards-model-api/web/package-lock.json magic-cards-model-api/web/.npmrc ./
RUN npm ci --no-audit
COPY magic-cards-model-api/web ./
# The web UI imports the logic modules it shares with the old UI.
COPY magic-cards-model-api/ui ../ui
RUN npm run build

FROM python:3.13-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_PYTHON_DOWNLOADS=never

# git: the API clones the deck guides for session seats' briefs (`seat_brief.clone_guides`).
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

WORKDIR /app
COPY magic-cards-model /magic-cards-model
COPY magic-cards-model-api /app
COPY --from=web /build/web/dist /app/web/dist

RUN uv sync --frozen --no-dev || uv sync --no-dev

ENV PATH="/app/.venv/bin:${PATH}"

EXPOSE 8000
# A session seat's wait holds its request for minutes; a shutdown must not wait it out.
CMD ["uvicorn", "magic_cards_model_api.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--timeout-graceful-shutdown", "20"]
