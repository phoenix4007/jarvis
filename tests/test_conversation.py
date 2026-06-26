"""Conversation turn handler — event chain, causation, redaction, failure stages.

The LLM client and the /speak call are injected, so the turn runs without a live
sidecar or voice service. Event assertions read the real Postgres event log
(db_available), filtered by a unique correlation_id per test.
"""

from __future__ import annotations

import uuid

import pytest

from core import conversation
from core.event_log import query_events
from core.llm.models import CompletionResult


def _ok_completion(text="The time is noon."):
    return CompletionResult(
        text=text, runtime="stub", model="stub", latency_s=0.01, usage={"calls": 1}
    )


class _SpeakRecorder:
    def __init__(self, *, fail=False):
        self.calls = []
        self.fail = fail

    def __call__(self, text, correlation_id, causation_id):
        self.calls.append((text, correlation_id, causation_id))
        if self.fail:
            raise RuntimeError("no sink")


# --- Shaping (pure) --------------------------------------------------------

def test_shape_for_speech_flattens_markup_and_truncates():
    shaped = conversation.shape_for_speech("- **Hi** there\n\nwith `code`", 200)
    assert shaped == "Hi there with code"

    long = "Sentence one is here. " + "x" * 400
    out = conversation.shape_for_speech(long, 60)
    assert len(out) <= 61  # truncated at the sentence boundary (+ optional ellipsis)
    assert out.startswith("Sentence one is here.")


# --- Full chain + redaction ------------------------------------------------

def test_turn_chain_redacted_by_default(db_available, monkeypatch):
    monkeypatch.delenv("CONVERSATION_STORE_TEXT", raising=False)  # default: false
    cid = str(uuid.uuid4())
    transcribed_id = str(uuid.uuid4())  # stands in for the voice.transcribed event
    speak = _SpeakRecorder()

    result = conversation.handle_turn(
        "what time is it",
        "wake",
        cid,
        transcribed_id,
        complete_fn=lambda *a, **k: _ok_completion(),
        speak_fn=speak,
    )
    assert result["status"] == "responded"
    assert result["runtime"] == "stub"

    received = query_events(event_type="conversation.received", correlation_id=cid)
    responded = query_events(event_type="conversation.responded", correlation_id=cid)
    assert len(received) == 1 and len(responded) == 1

    # Redacted: metadata only, no raw text and no hash.
    rpayload = received[0]["payload"]
    assert set(rpayload) == {"text_stored", "text_chars", "source", "runtime"}
    assert rpayload["text_stored"] is False
    assert rpayload["text_chars"] == len("what time is it")
    assert rpayload["source"] == "wake"
    assert rpayload["runtime"] == "stub"
    assert "what time is it" not in str(rpayload)

    ppayload = responded[0]["payload"]
    assert ppayload["text_stored"] is False
    assert "response_text" not in ppayload
    assert "The time is noon." not in str(ppayload)
    assert ppayload["response_chars"] > 0
    assert ppayload["model"] == "stub"
    assert ppayload["usage"] == {"calls": 1}

    # Causation chain: received <- voice.transcribed; responded <- received.
    assert str(received[0]["causation_id"]) == transcribed_id
    assert str(responded[0]["causation_id"]) == str(received[0]["id"])

    # /speak invoked with the turn correlation + responded as causation.
    assert speak.calls == [("The time is noon.", cid, str(responded[0]["id"]))]


def test_turn_stores_text_when_enabled(db_available, monkeypatch):
    monkeypatch.setenv("CONVERSATION_STORE_TEXT", "true")
    cid = str(uuid.uuid4())
    speak = _SpeakRecorder()

    conversation.handle_turn(
        "remember my name is Fahad",
        "wake",
        cid,
        str(uuid.uuid4()),
        complete_fn=lambda *a, **k: _ok_completion("Noted, Fahad."),
        speak_fn=speak,
    )

    received = query_events(event_type="conversation.received", correlation_id=cid)[0]
    responded = query_events(event_type="conversation.responded", correlation_id=cid)[0]
    assert received["payload"]["text_stored"] is True
    assert received["payload"]["text"] == "remember my name is Fahad"
    assert responded["payload"]["text_stored"] is True
    assert responded["payload"]["response_text"] == "Noted, Fahad."


# --- Failure stages (LLM vs speech are distinguishable) --------------------

def test_llm_failure_records_stage_llm(db_available, monkeypatch):
    monkeypatch.delenv("CONVERSATION_STORE_TEXT", raising=False)
    cid = str(uuid.uuid4())
    speak = _SpeakRecorder()

    result = conversation.handle_turn(
        "hello",
        "wake",
        cid,
        str(uuid.uuid4()),
        complete_fn=lambda *a, **k: CompletionResult.failure("stub", "stub", "model down"),
        speak_fn=speak,
    )
    assert result == {"status": "failed", "stage": "llm", "error": "model down"}
    assert speak.calls == []  # never spoke

    failed = query_events(event_type="conversation.response_failed", correlation_id=cid)
    assert len(failed) == 1
    assert failed[0]["payload"]["stage"] == "llm"
    assert "model down" in failed[0]["payload"]["error"]
    # No responded event on an LLM failure.
    assert query_events(event_type="conversation.responded", correlation_id=cid) == []
    # response_failed is caused by conversation.received.
    received = query_events(event_type="conversation.received", correlation_id=cid)[0]
    assert str(failed[0]["causation_id"]) == str(received["id"])


def test_speech_failure_records_stage_speech(db_available, monkeypatch):
    monkeypatch.delenv("CONVERSATION_STORE_TEXT", raising=False)
    cid = str(uuid.uuid4())
    speak = _SpeakRecorder(fail=True)

    result = conversation.handle_turn(
        "hello",
        "wake",
        cid,
        str(uuid.uuid4()),
        complete_fn=lambda *a, **k: _ok_completion("Hi."),
        speak_fn=speak,
    )
    assert result["status"] == "failed"
    assert result["stage"] == "speech"
    assert "no sink" in result["error"]

    # The response was generated (responded logged) before speech failed.
    responded = query_events(event_type="conversation.responded", correlation_id=cid)[0]
    failed = query_events(event_type="conversation.response_failed", correlation_id=cid)[0]
    assert failed["payload"]["stage"] == "speech"
    assert str(failed["causation_id"]) == str(responded["id"])
