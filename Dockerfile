# Official uv base image, Python 3.12 pinned. uv runs in-container only.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# git: required by the auto-commit helper (and its tests).
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

# Install dependencies first (cached layer), from the committed lockfile.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project

# Application source.
COPY . .

# Default to the core API (jarvis-core); jarvis-web overrides command in compose.
CMD ["uvicorn", "core.api:app", "--host", "0.0.0.0", "--port", "8100"]
