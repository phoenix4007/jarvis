"""Local, offline sentence embeddings via fastembed (BAAI/bge-small-en-v1.5).

384-d, CPU-only — it must never take the voice GPU. The model is baked into the
image at ``MEMORY_EMBEDDING_DIR`` during build, and loaded with
``local_files_only=True`` so a runtime with the network disabled still works (no
first-request download). The model is a cached singleton: load once, reuse.

Documents and queries are embedded with the model's own asymmetric methods
(``embed`` / ``query_embed``) — bge wants a query instruction prefix for recall.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Iterable

import numpy as np

from core.memory.config import get_memory_settings


@lru_cache(maxsize=1)
def get_embedder():
    """Load (once) and cache the fastembed model from the baked local dir.

    Cached so neither the API lifespan, recall, nor learning reloads it. Raises a
    clear error if the model can't load locally (so readiness/startup fail loudly
    rather than silently degrading).
    """
    from fastembed import TextEmbedding

    settings = get_memory_settings()
    return TextEmbedding(
        model_name=settings.embedding_model,
        cache_dir=settings.embedding_dir,
        local_files_only=True,
    )


def _validate_dim(vec: np.ndarray) -> np.ndarray:
    expected = get_memory_settings().embedding_dim
    if vec.shape[-1] != expected:
        raise ValueError(
            f"embedding dim {vec.shape[-1]} != expected {expected} "
            f"(model/schema mismatch)"
        )
    return vec.astype(np.float32, copy=False)


def embed_documents(texts: Iterable[str]) -> list[np.ndarray]:
    """Embed stored memory content (passage side)."""
    model = get_embedder()
    return [_validate_dim(v) for v in model.embed(list(texts))]


def embed_query(text: str) -> np.ndarray:
    """Embed a recall query (query side — adds bge's retrieval instruction)."""
    model = get_embedder()
    vec = next(iter(model.query_embed([text])))
    return _validate_dim(np.asarray(vec))


def warm() -> tuple[bool, str]:
    """Force a load + one tiny embed. Returns (ok, model_name|error).

    Used by the core lifespan to fail fast if the baked model is missing, and by
    the in-process /ready to report a genuine (cached) load without reloading.
    """
    settings = get_memory_settings()
    try:
        vec = embed_query("warmup")
        return vec.shape[-1] == settings.embedding_dim, settings.embedding_model
    except Exception as exc:  # missing/corrupt model dir, dim mismatch, etc.
        return False, str(exc)
