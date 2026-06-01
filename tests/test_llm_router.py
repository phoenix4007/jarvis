"""LLM router stub — routing table and complete() dispatch."""

from __future__ import annotations

from core.llm_router import complete, route


def test_route_known_task_types():
    assert route("code") == "claude_code"
    assert route("reasoning") == "claude"
    assert route("bulk") == "codex"


def test_route_unknown_defaults_to_codex():
    assert route("anything-else") == "codex"


def test_complete_dispatches_to_routed_engine():
    out = complete("reasoning", "hello")
    assert out == "[stub:claude] hello"
    assert complete("code", "x").startswith("[stub:claude_code]")
