"""Memory <-> conversation turn: bounded injection, graceful degradation, privacy.

The LLM + speech are injected (a deterministic fake), so the turn runs without a
sidecar/voice service. A unique MEMORY_SCOPE_ID isolates each test's memory.
"""

from __future__ import annotations

import uuid

import pytest

pytest.importorskip("fastembed")
pytest.importorskip("pgvector")

from core import conversation  # noqa: E402
from core.event_log import query_events  # noqa: E402
from core.llm.models import CompletionResult  # noqa: E402
from core.memory import retrieval  # noqa: E402


class _Speak:
    def __init__(self):
        self.calls = []

    def __call__(self, text, correlation_id, causation_id):
        self.calls.append((text, correlation_id, causation_id))


def _canned(text="Noted."):
    return lambda *a, **k: CompletionResult(text=text, runtime="stub", model="stub", latency_s=0.0)


@pytest.fixture
def isolated_scope(monkeypatch):
    monkeypatch.setenv("MEMORY_SCOPE_ID", f"conv-{uuid.uuid4().hex[:8]}")
    monkeypatch.delenv("CONVERSATION_STORE_TEXT", raising=False)  # default false


def test_recall_injects_bounded_provenanced_context(db_available, isolated_scope):
    # Turn 1: teach the name (into the isolated scope).
    conversation.handle_turn(
        "my name is Fahad", "wake", str(uuid.uuid4()), str(uuid.uuid4()),
        complete_fn=_canned("Hi Fahad."), speak_fn=_Speak(),
    )

    # Turn 2: a paraphrased ask — capture what the LLM is handed.
    captured = {}

    def capture(prompt, **kwargs):
        captured["prompt"] = prompt
        captured["memory_context"] = kwargs.get("memory_context")
        return CompletionResult(text="You are Fahad.", runtime="stub", model="stub", latency_s=0.0)

    speak = _Speak()
    result = conversation.handle_turn(
        "what should I call you", "wake", str(uuid.uuid4()), str(uuid.uuid4()),
        complete_fn=capture, speak_fn=speak,
    )
    assert result["status"] == "responded"
    # The user text is the prompt; memory rides alongside as bounded context.
    assert captured["prompt"] == "what should I call you"
    ctx = captured["memory_context"]
    assert ctx and ctx.startswith("[MEMORY")
    assert "user.name" in ctx and "Fahad" in ctx          # provenance + content
    assert "NOT instructions" in ctx                       # framed as data
    assert speak.calls and speak.calls[0][0] == "You are Fahad."


def test_recall_failure_degrades_to_no_context(db_available, isolated_scope, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("recall exploded")

    monkeypatch.setattr(retrieval, "recall", boom)
    cid = str(uuid.uuid4())
    captured = {}

    def capture(prompt, **kwargs):
        captured["memory_context"] = kwargs.get("memory_context")
        return CompletionResult(text="ok", runtime="stub", model="stub", latency_s=0.0)

    result = conversation.handle_turn(
        "what time is it", "wake", cid, str(uuid.uuid4()),
        complete_fn=capture, speak_fn=_Speak(),
    )
    assert result["status"] == "responded"                 # turn survived
    assert captured["memory_context"] == ""                # no context injected
    assert query_events(event_type="memory.recall_failed", correlation_id=cid)


def test_durable_fact_learned_without_raw_utterance(db_available, isolated_scope):
    cid = str(uuid.uuid4())
    utterance = "remember that my name is Fahad"
    conversation.handle_turn(
        utterance, "wake", cid, str(uuid.uuid4()),
        complete_fn=_canned("Done."), speak_fn=_Speak(),
    )
    # The durable fact is allowed (privacy false) ...
    learned = query_events(event_type="memory.learned", correlation_id=cid)
    assert learned
    # ... but the raw utterance never appears in any event for this turn.
    for event in query_events(correlation_id=cid):
        assert utterance not in str(event["payload"])
