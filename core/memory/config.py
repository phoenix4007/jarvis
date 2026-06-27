"""Memory configuration (``MEMORY_*`` keys), read from the environment.

Defaults are read per call (``default_factory``) so the runtime always reflects
the container environment and tests can patch env. The embedding model + dim are
pinned (the projection schema is ``vector(384)``); changing the model means a new
migration, not a config flip.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


# The single primary user this personal agent serves. The scope id is stable and
# name-independent ("primary"), so the user's *name* is just one fact about them.
DEFAULT_SCOPE_TYPE = "user"
DEFAULT_SCOPE_ID = "primary"

# Memory kinds (the projection's ``kind`` column).
KIND_FACT = "fact"
KIND_PREFERENCE = "preference"
KIND_GOAL = "goal"
KIND_SUMMARY = "summary"
KIND_PROCEDURE = "procedure"
KINDS = (KIND_FACT, KIND_PREFERENCE, KIND_GOAL, KIND_SUMMARY, KIND_PROCEDURE)

# Record status.
STATUS_ACTIVE = "active"
STATUS_SUPERSEDED = "superseded"
STATUS_RETRACTED = "retracted"


@dataclass(frozen=True)
class MemorySettings:
    enabled: bool = field(default_factory=lambda: _env_bool("MEMORY_ENABLED", True))

    # --- Embeddings (local/offline; baked into the image at build) ---------
    embedding_model: str = field(
        default_factory=lambda: _env("MEMORY_EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")
    )
    embedding_dir: str = field(
        default_factory=lambda: _env("MEMORY_EMBEDDING_DIR", "/models/fastembed")
    )
    # Pinned to the projection schema: bge-small-en-v1.5 is exactly 384-d.
    embedding_dim: int = field(default_factory=lambda: _env_int("MEMORY_EMBEDDING_DIM", 384))

    # --- Default scope for first-person turns ------------------------------
    scope_type: str = field(default_factory=lambda: _env("MEMORY_SCOPE_TYPE", DEFAULT_SCOPE_TYPE))
    scope_id: str = field(default_factory=lambda: _env("MEMORY_SCOPE_ID", DEFAULT_SCOPE_ID))

    # --- Recall ranking knobs ----------------------------------------------
    recall_limit: int = field(default_factory=lambda: _env_int("MEMORY_RECALL_LIMIT", 6))
    recall_fetch: int = field(default_factory=lambda: _env_int("MEMORY_RECALL_FETCH", 20))
    mmr_lambda: float = field(default_factory=lambda: _env_float("MEMORY_RECALL_MMR_LAMBDA", 0.7))
    rrf_k: int = field(default_factory=lambda: _env_int("MEMORY_RRF_K", 60))
    # Compact, bounded prompt context. Hard cap on chars regardless of count.
    context_max_chars: int = field(
        default_factory=lambda: _env_int("MEMORY_CONTEXT_MAX_CHARS", 800)
    )


def get_memory_settings() -> MemorySettings:
    return MemorySettings()
