"""LLM router — provider abstraction (PRD §3 "LLM Routing").

``complete(task_type, prompt)`` dispatches to the right engine by task type.
Task 1.1 ships the routing skeleton with a deterministic stub instead of real
provider calls; the dispatch path is wired and testable end-to-end. Real
provider clients drop in behind ``_ENGINES`` later without changing callers.
"""

from __future__ import annotations

# task_type -> engine. One config table; reroute a path with one line.
_ROUTES: dict[str, str] = {
    "code": "claude_code",      # writing/editing JARVIS code, project setup, debugging
    "reasoning": "claude",      # core reasoning: trade decisions, strategy, analysis
    "bulk": "codex",            # search summaries, drafts, news, chat, voice
}

_DEFAULT_ENGINE = "codex"


def route(task_type: str) -> str:
    """Resolve a task type to an engine name."""
    return _ROUTES.get(task_type, _DEFAULT_ENGINE)


def complete(task_type: str, prompt: str) -> str:
    """Dispatch a completion to the routed engine.

    Stub for task 1.1: returns a deterministic string tagged with the chosen
    engine so routing is observable in tests. No network call yet.
    """
    engine = route(task_type)
    return f"[stub:{engine}] {prompt}"
