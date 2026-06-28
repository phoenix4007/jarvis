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
from core.llm.config import get_llm_settings
from core.llm.models import CompletionResult
from core.llm.runtimes import StubRuntime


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
        "remember my name is Sir",
        "wake",
        cid,
        str(uuid.uuid4()),
        complete_fn=lambda *a, **k: _ok_completion("Noted, Sir."),
        speak_fn=speak,
    )

    received = query_events(event_type="conversation.received", correlation_id=cid)[0]
    responded = query_events(event_type="conversation.responded", correlation_id=cid)[0]
    assert received["payload"]["text_stored"] is True
    assert received["payload"]["text"] == "remember my name is Sir"
    assert responded["payload"]["text_stored"] is True
    assert responded["payload"]["response_text"] == "Noted, Sir."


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


# --- Blank / whitespace rejection (before any immutable event) -------------

def test_blank_text_is_ignored_before_any_event(db_available):
    cid = str(uuid.uuid4())
    seed = str(uuid.uuid4())

    def boom_complete(*a, **k):
        raise AssertionError("the LLM must not be called for blank text")

    def boom_speak(*a, **k):
        raise AssertionError("speech must not be called for blank text")

    result = conversation.handle_turn(
        "   \n\t  ", "wake", cid, seed, complete_fn=boom_complete, speak_fn=boom_speak
    )
    assert result == {"status": "ignored", "reason": "blank_text"}
    # Nothing was appended for this turn — not received, not a failure event.
    assert query_events(correlation_id=cid) == []


def test_turn_trims_text_for_completion_and_metadata(db_available, monkeypatch):
    monkeypatch.delenv("CONVERSATION_STORE_TEXT", raising=False)  # default: false
    cid = str(uuid.uuid4())
    seen = {}

    def complete(prompt, **kwargs):
        seen["prompt"] = prompt
        return _ok_completion("ok")

    speak = _SpeakRecorder()
    result = conversation.handle_turn(
        "   what time is it   ", "wake", cid, str(uuid.uuid4()),
        complete_fn=complete, speak_fn=speak,
    )
    assert result["status"] == "responded"
    # Both the LLM prompt and the event metadata see the stripped value.
    assert seen["prompt"] == "what time is it"
    received = query_events(event_type="conversation.received", correlation_id=cid)[0]
    assert received["payload"]["text_chars"] == len("what time is it")


def test_turn_stores_trimmed_text_when_enabled(db_available, monkeypatch):
    monkeypatch.setenv("CONVERSATION_STORE_TEXT", "true")
    cid = str(uuid.uuid4())
    speak = _SpeakRecorder()

    conversation.handle_turn(
        "  remember my name is Sir  ", "wake", cid, str(uuid.uuid4()),
        complete_fn=lambda *a, **k: _ok_completion("Noted."), speak_fn=speak,
    )
    received = query_events(event_type="conversation.received", correlation_id=cid)[0]
    assert received["payload"]["text"] == "remember my name is Sir"  # stored trimmed


# --- The real stub runtime drives a full turn (Task 1.5 acceptance runtime) -

def test_turn_through_real_stub_runtime(db_available, monkeypatch):
    """text -> core -> real stub LLM -> /speak -> events, end to end in-process.

    The stub runtime (deterministic, no auth) is the Task 1.5 acceptance runtime.
    This proves the *real* stub output flows through shaping into the responded
    event and to /speak with the full causation chain — no sidecar HTTP needed.
    """
    monkeypatch.delenv("CONVERSATION_STORE_TEXT", raising=False)  # default: false
    cid = str(uuid.uuid4())
    seed = str(uuid.uuid4())  # stands in for the voice.transcribed event
    stub = StubRuntime(get_llm_settings())
    speak = _SpeakRecorder()

    def complete(prompt, **kwargs):
        # The handler also passes correlation_id; the stub ignores extra kwargs.
        return stub.complete(prompt, max_output_tokens=kwargs.get("max_output_tokens"))

    result = conversation.handle_turn(
        "what time is it", "wake", cid, seed, complete_fn=complete, speak_fn=speak
    )
    assert result["status"] == "responded"
    assert result["runtime"] == "stub"

    received = query_events(event_type="conversation.received", correlation_id=cid)[0]
    responded = query_events(event_type="conversation.responded", correlation_id=cid)[0]
    assert responded["payload"]["runtime"] == "stub"
    assert responded["payload"]["model"] == "stub"

    # The stub echoes the prompt; shaping leaves the short line intact.
    expected = "Stub runtime acknowledges: what time is it"
    assert speak.calls == [(expected, cid, str(responded["id"]))]
    # Causation chain: received <- seed transcription; responded <- received.
    assert str(received["causation_id"]) == seed
    assert str(responded["causation_id"]) == str(received["id"])


# --- Persona transport (task 1.7) ------------------------------------------

def test_persona_enabled_builds_system_prompt(monkeypatch):
    monkeypatch.delenv("PERSONALITY_ENABLED", raising=False)  # default: enabled
    sp, version, address = conversation._persona()
    assert sp and "JARVIS" in sp
    assert version
    assert address == "Sir"


def test_persona_disabled_returns_all_none(monkeypatch):
    monkeypatch.setenv("PERSONALITY_ENABLED", "false")
    assert conversation._persona() == (None, None, None)


def test_turn_passes_system_prompt_and_records_persona_metadata(db_available, monkeypatch):
    monkeypatch.delenv("PERSONALITY_ENABLED", raising=False)  # enabled
    monkeypatch.delenv("CONVERSATION_STORE_TEXT", raising=False)
    cid = str(uuid.uuid4())
    seen = {}

    def capture(prompt, **kwargs):
        seen["system_prompt"] = kwargs.get("system_prompt")
        return _ok_completion("Noted.")

    conversation.handle_turn(
        "hello", "wake", cid, str(uuid.uuid4()),
        complete_fn=capture, speak_fn=_SpeakRecorder(),
    )
    # The persona is built and passed SEPARATELY from the user text.
    assert seen["system_prompt"] and "JARVIS" in seen["system_prompt"]
    # responded carries persona provenance (metadata only — no prompt/body).
    responded = query_events(event_type="conversation.responded", correlation_id=cid)[0]
    assert responded["payload"]["persona_version"]
    assert responded["payload"]["address"] == "Sir"
    assert "system_prompt" not in responded["payload"]


def test_disabled_personality_sends_no_system_prompt(db_available, monkeypatch):
    monkeypatch.setenv("PERSONALITY_ENABLED", "false")
    monkeypatch.delenv("CONVERSATION_STORE_TEXT", raising=False)
    cid = str(uuid.uuid4())
    seen = {}

    def capture(prompt, **kwargs):
        seen["system_prompt"] = kwargs.get("system_prompt")
        seen["memory_context"] = kwargs.get("memory_context")  # ordinary memory still flows
        return _ok_completion("ok")

    conversation.handle_turn(
        "hello", "wake", cid, str(uuid.uuid4()),
        complete_fn=capture, speak_fn=_SpeakRecorder(),
    )
    assert seen["system_prompt"] is None
    assert "memory_context" in seen  # memory stage still ran (kwarg present)
    responded = query_events(event_type="conversation.responded", correlation_id=cid)[0]
    assert "persona_version" not in responded["payload"]
    assert "address" not in responded["payload"]
