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

# Install dependencies first (cached layer), from the committed lockfile. The
# `memory` group adds fastembed + pgvector (durable memory, task 1.6); kept out
# of jarvis-llm so the sidecar stays lean.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --group memory

# Bake the local embedding model (BAAI/bge-small-en-v1.5, 384-d, CPU) into the
# image, then prove it loads OFFLINE (local_files_only) — so the runtime never
# reaches Hugging Face at request time. Network is used HERE (build) only.
ARG MEMORY_EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
ENV MEMORY_EMBEDDING_MODEL=${MEMORY_EMBEDDING_MODEL} \
    MEMORY_EMBEDDING_DIR=/models/fastembed
RUN python -c "import os; from fastembed import TextEmbedding; mdl=os.environ['MEMORY_EMBEDDING_MODEL']; d=os.environ['MEMORY_EMBEDDING_DIR']; TextEmbedding(model_name=mdl, cache_dir=d); m=TextEmbedding(model_name=mdl, cache_dir=d, local_files_only=True); v=next(iter(m.embed(['ok']))); assert len(v)==384, len(v); print('fastembed baked + offline OK, dim', len(v))"

# Application source.
COPY . .

# Default to the core API (jarvis-core); jarvis-web overrides command in compose.
CMD ["uvicorn", "core.api:app", "--host", "0.0.0.0", "--port", "8100"]
