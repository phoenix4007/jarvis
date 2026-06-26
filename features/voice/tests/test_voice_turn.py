"""Task 1.5 voice wiring: wake -> core turn hand-off + /speak causation_id.

The wake loop hands a finished transcript to an injected ``turn_trigger`` (the
service wires this to a POST to jarvis-core); these tests prove it fires with the
turn's correlation_id and the voice.transcribed event as causation, respects the
empty-transcript and privacy rules, and that /speak persists causation_id.
"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from core.event_log import query_events
from features.voice import endpointing, playback, service, tts, wake
from features.voice.config import VoiceSettings
from features.voice.playback import PlaybackError
from features.voice.tts import SynthesisResult

client = TestClient(service.app)


_RESULT = {
    "text": "what time is it",
    "language": "en",
    "language_probability": 0.98,
    "duration_s": 1.0,
    "latency_s": 0.1,
    "model": "base.en",
    "device": "cuda",
    "compute_type": "float16",
    "segments": [{"start": 0.0, "end": 1.0, "text": "what time is it"}],
}


class _Manager:
    def status(self):
        return {"source": "mic.source"}


class _OneFrameSub:
    """Yields one 30 ms VAD frame, then the loop ends via the fake endpoint."""

    def __init__(self):
        self._chunks = [b"\x00\x00" * 480]  # 960 bytes == endpointing.FRAME_BYTES

    def read(self, timeout=0.25):
        if self._chunks:
            return self._chunks.pop(0)
        raise TimeoutError("drained")

    def flush(self):
        pass

    def close(self):
        pass


def _fake_endpoint(reason):
    class _Endpoint:
        def __init__(self, config):
            pass

        def process(self, frame):
            return reason

    return _Endpoint


def _loop(events, turn_calls, *, result, store_transcript=True):
    def sink(event_type, payload, correlation_id, causation_id):
        eid = uuid.uuid4()
        events.append((eid, event_type, payload, correlation_id, causation_id))
        return eid

    def turn_trigger(text, source, correlation_id, causation_id):
        turn_calls.append((text, source, correlation_id, causation_id))

    return wake.WakeWordLoop(
        _Manager(),
        event_sink=sink,
        settings_factory=lambda: VoiceSettings(
            wake_enabled=True, wake_store_transcript=store_transcript
        ),
        transcriber=lambda pcm, language=None: dict(result),
        play_chime=lambda pcm: None,
        turn_trigger=turn_trigger,
    )


# --- Wake -> core turn hand-off --------------------------------------------

def test_wake_transcript_triggers_turn_with_correlation_and_causation(monkeypatch):
    monkeypatch.setattr(endpointing, "SpeechEndpoint", _fake_endpoint("silence"))
    events, turn_calls = [], []
    loop = _loop(events, turn_calls, result=_RESULT)

    loop._handle_detection(_OneFrameSub())

    assert [e[1] for e in events] == ["voice.wake_detected", "voice.transcribed"]
    transcribed = events[1]
    assert len(turn_calls) == 1
    text, source, correlation_id, causation_id = turn_calls[0]
    assert text == "what time is it"           # the live transcript drives the turn
    assert source == "wake"
    assert correlation_id == transcribed[3]     # shared turn correlation_id
    assert causation_id == str(transcribed[0])  # caused by voice.transcribed


def test_empty_transcript_does_not_trigger_a_turn(monkeypatch):
    monkeypatch.setattr(endpointing, "SpeechEndpoint", _fake_endpoint("silence"))
    events, turn_calls = [], []
    silent = {**_RESULT, "text": "   ", "segments": []}
    loop = _loop(events, turn_calls, result=silent)

    loop._handle_detection(_OneFrameSub())

    assert [e[1] for e in events] == ["voice.wake_detected", "voice.transcribed"]
    assert turn_calls == []  # silence -> nothing to answer


def test_turn_gets_live_text_even_when_transcript_storage_off(monkeypatch):
    """Privacy constrains the log, not the response: with storage off the event
    is scrubbed but the turn still receives the real text."""
    monkeypatch.setattr(endpointing, "SpeechEndpoint", _fake_endpoint("silence"))
    events, turn_calls = [], []
    sensitive = {**_RESULT, "text": "delete all my emails"}
    loop = _loop(events, turn_calls, result=sensitive, store_transcript=False)

    loop._handle_detection(_OneFrameSub())

    transcribed_payload = events[1][2]
    assert transcribed_payload["text_stored"] is False
    assert "text" not in transcribed_payload
    assert "delete all my emails" not in str(transcribed_payload)
    # ...but the live turn still gets the real text to answer.
    assert turn_calls[0][0] == "delete all my emails"


# --- /speak persists causation_id ------------------------------------------

def test_speak_logs_causation_id_on_voice_spoken(db_available, monkeypatch):
    cid, caus = str(uuid.uuid4()), str(uuid.uuid4())
    monkeypatch.setattr(
        tts, "synthesize_to_wav", lambda text, path: SynthesisResult(path, 22050, 1000, 0.045)
    )
    monkeypatch.setattr(playback, "play_wav", lambda *a, **k: None)

    resp = client.post(
        "/speak", json={"text": "The time is noon.", "correlation_id": cid, "causation_id": caus}
    )
    assert resp.status_code == 200

    rows = query_events(event_type="voice.spoken", correlation_id=cid)
    assert len(rows) == 1
    assert str(rows[0]["causation_id"]) == caus  # links back to conversation.responded


def test_speech_failure_logs_causation_id(db_available, monkeypatch):
    cid, caus = str(uuid.uuid4()), str(uuid.uuid4())
    monkeypatch.setattr(
        tts, "synthesize_to_wav", lambda text, path: SynthesisResult(path, 22050, 1000, 0.045)
    )

    def boom(*a, **k):
        raise PlaybackError("no sink")

    monkeypatch.setattr(playback, "play_wav", boom)

    resp = client.post(
        "/speak", json={"text": "This fails.", "correlation_id": cid, "causation_id": caus}
    )
    assert resp.status_code == 500

    rows = query_events(event_type="voice.speech_failed", correlation_id=cid)
    assert len(rows) == 1
    assert str(rows[0]["causation_id"]) == caus
