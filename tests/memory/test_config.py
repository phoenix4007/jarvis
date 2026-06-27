"""MemorySettings env wiring — the contract the compose file must forward.

Pure (only os/dataclasses), so it runs in every image. Locks both halves of the
fix: the code defaults the compose file mirrors, and the exact env names that map
to each recall knob (so the documented MEMORY_* vars actually take effect).
"""

from __future__ import annotations

import pytest

from core.memory.config import get_memory_settings

# (env var, settings attribute, code default) — defaults must match the
# docker-compose.yml jarvis-core defaults and .env.example.
_RECALL_KNOBS = [
    ("MEMORY_RECALL_LIMIT", "recall_limit", 6),
    ("MEMORY_RECALL_FETCH", "recall_fetch", 20),
    ("MEMORY_RECALL_MMR_LAMBDA", "mmr_lambda", 0.7),
    ("MEMORY_RRF_K", "rrf_k", 60),
    ("MEMORY_CONTEXT_MAX_CHARS", "context_max_chars", 800),
]


def test_recall_knob_defaults(monkeypatch):
    for env_name, _attr, _default in _RECALL_KNOBS:
        monkeypatch.delenv(env_name, raising=False)
    settings = get_memory_settings()
    for _env_name, attr, default in _RECALL_KNOBS:
        assert getattr(settings, attr) == default


@pytest.mark.parametrize("env_name,attr,default", _RECALL_KNOBS)
def test_recall_knob_read_from_env(monkeypatch, env_name, attr, default):
    # A distinct, non-default value proves the exact env name is honored.
    override = {"recall_limit": 3, "recall_fetch": 11, "mmr_lambda": 0.42,
               "rrf_k": 25, "context_max_chars": 512}[attr]
    monkeypatch.setenv(env_name, str(override))
    assert getattr(get_memory_settings(), attr) == override
