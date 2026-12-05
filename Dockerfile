# aiAdaptiv app image. Written per PLAN.md step 1; not built in the build
# sessions (owner runs `docker compose up`).
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:$PATH" \
    AIADAPTIV_POLICY_FILE=/app/aiadaptiv.example.yaml \
    AIADAPTIV_FASTEMBED_CACHE_DIR=/app/cache/fastembed

WORKDIR /app

# Dependencies first (cached layer), then the project itself.
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev

# --- step 5: spaCy model for Presidio (matches redaction.spacy_model; the uv
# venv has no pip, so `spacy download` would fail; install the wheel directly).
# Keep the model version in step with spaCy's minor version (3.8.x). ---
RUN uv pip install --python /app/.venv/bin/python https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl

COPY aiadaptiv.example.yaml ./

RUN useradd --create-home --uid 1000 aiadaptiv \
    && mkdir -p /app/cache/fastembed \
    && chown -R aiadaptiv:aiadaptiv /app/cache
USER aiadaptiv

EXPOSE 8000
CMD ["sh", "-c", "aiadaptiv initdb && exec uvicorn aiadaptiv.app:create_app --factory --host 0.0.0.0 --port 8000"]
