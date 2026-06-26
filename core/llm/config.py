"""LLM runtime configuration (``LLM_*`` keys), read from the environment.

One settings object serves both sides of the boundary: the sidecar reads the
``runtime`` + per-runtime knobs; the core-side client reads ``service_url`` +
``client_timeout``. Defaults are read per call (``default_factory``) so the
runtime always reflects the container environment, and ``stub`` is the default
so a fresh clone is deterministic and needs no external auth.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

# The runtimes the sidecar knows how to drive.
STUB = "stub"
CODEX_CLI = "codex_cli"
CLAUDE_CLI = "claude_cli"
OPENAI_COMPATIBLE = "openai_compatible"

# Only these two token fields are valid for an OpenAI-compatible payload.
_TOKEN_FIELDS = ("max_completion_tokens", "max_tokens")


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


def _token_field() -> str:
    value = _env("LLM_OPENAI_COMPAT_TOKEN_FIELD", "max_completion_tokens")
    return value if value in _TOKEN_FIELDS else "max_completion_tokens"


@dataclass(frozen=True)
class LLMSettings:
    # --- Active runtime + boundary ----------------------------------------
    runtime: str = field(default_factory=lambda: _env("LLM_RUNTIME", STUB))
    # Core-side client reaches the jarvis-llm sidecar here (Docker-network only).
    service_url: str = field(
        default_factory=lambda: _env("LLM_SERVICE_URL", "http://jarvis-llm:8300")
    )
    # Per-call budget inside the sidecar (subprocess / HTTP timeout).
    runtime_timeout: float = field(default_factory=lambda: _env_float("LLM_REQUEST_TIMEOUT", 60.0))
    # Core -> sidecar HTTP timeout: kept above runtime_timeout so the sidecar's
    # own structured timeout result wins over the client aborting the call.
    client_timeout: float = field(default_factory=lambda: _env_float("LLM_CLIENT_TIMEOUT", 90.0))
    max_output_tokens: int = field(default_factory=lambda: _env_int("LLM_MAX_OUTPUT_TOKENS", 256))

    # --- Codex CLI (codex exec) -------------------------------------------
    codex_binary: str = field(default_factory=lambda: _env("LLM_CODEX_BINARY", "codex"))
    codex_model: str = field(default_factory=lambda: _env("LLM_CODEX_MODEL", ""))
    # Subscription (ChatGPT login) is the default; API-key mode keeps the keys.
    codex_api_key_mode: bool = field(
        default_factory=lambda: _env_bool("LLM_CODEX_API_KEY_MODE", False)
    )

    # --- Claude Code CLI (claude -p) --------------------------------------
    claude_binary: str = field(default_factory=lambda: _env("LLM_CLAUDE_BINARY", "claude"))
    claude_model: str = field(default_factory=lambda: _env("LLM_CLAUDE_MODEL", ""))
    # Subscription (Claude login) is the default; API-key mode keeps the key.
    claude_api_key_mode: bool = field(
        default_factory=lambda: _env_bool("LLM_CLAUDE_API_KEY_MODE", False)
    )

    # --- OpenAI-compatible HTTP (optional; not default acceptance) ---------
    openai_compat_base_url: str = field(
        default_factory=lambda: _env("LLM_OPENAI_COMPAT_BASE_URL", "")
    )
    openai_compat_model: str = field(
        default_factory=lambda: _env("LLM_OPENAI_COMPAT_MODEL", "")
    )
    openai_compat_token: str = field(
        default_factory=lambda: _env("LLM_OPENAI_COMPAT_TOKEN", "")
    )
    openai_compat_token_file: str = field(
        default_factory=lambda: _env("LLM_OPENAI_COMPAT_TOKEN_FILE", "")
    )
    openai_compat_token_field: str = field(default_factory=_token_field)
    # Optional OpenClaw-style backend override sent as the x-openclaw-model header.
    openai_compat_model_header: str = field(
        default_factory=lambda: _env("LLM_OPENAI_COMPAT_MODEL_HEADER", "")
    )


def get_llm_settings() -> LLMSettings:
    """Build settings fresh from the environment (cheap; tests may patch env)."""
    return LLMSettings()
