"""Porcupine wake loop helpers and privacy-sensitive event payloads."""

from __future__ import annotations

import threading
import time
import uuid

import pytest

from features.voice import endpointing, wake
from features.voice.config import VoiceSettings


class _FakePorcupine:
    sample_rate = 16000
    frame_length = 512

    def __init__(self):
        self.deleted = False

    def process(self, frame):
        return -1

    def delete(self):
        self.deleted = True


def test_get_porcupine_uses_secret_file_keyword_sensitivity_and_cpu(tmp_path, monkeypatch):
    wake.reset_porcupine()
    key = tmp_path / "key"
    key.write_text("secret\n")
    ppn = tmp_path / "hey_jarvis_linux.ppn"
    ppn.write_bytes(b"ppn")
    created = []
    fake = _FakePorcupine()

    def create(**kwargs):
        created.append(kwargs)
        return fake

    monkeypatch.setattr(wake.pvporcupine, "create", create)
    settings = VoiceSettings(
        wake_enabled=True,
        picovoice_access_key_file=str(key),
        wake_keyword_path=str(ppn),
        wake_sensitivity=0.42,
        wake_device="cpu",
    )

    assert wake.get_porcupine(settings) is fake
    assert wake.get_porcupine(settings) is fake
    assert len(created) == 1
    assert created[0]["access_key"] == "secret"
    assert created[0]["keyword_paths"] == [str(ppn)]
    assert created[0]["sensitivities"] == [0.42]
    assert created[0]["device"] == "cpu"
    wake.reset_porcupine()
    assert fake.deleted is True


def test_concurrent_first_init_creates_porcupine_once(tmp_path, monkeypatch):
    wake.reset_porcupine()
    key = tmp_path / "key"
    key.write_text("secret")
    ppn = tmp_path / "wake.ppn"
    ppn.write_bytes(b"ppn")
    fake = _FakePorcupine()
    calls = []

    def create(**kwargs):
        time.sleep(0.05)
        calls.append(kwargs)
        return fake

    monkeypatch.setattr(wake.pvporcupine, "create", create)
    settings = VoiceSettings(
        wake_enabled=True,
        picovoice_access_key_file=str(key),
        wake_keyword_path=str(ppn),
    )

    results = []
    threads = [threading.Thread(target=lambda: results.append(wake.get_porcupine(settings))) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)

    assert results == [fake, fake]
    assert len(calls) == 1
    wake.reset_porcupine()


def test_sample_rate_mismatch_is_hard_error(tmp_path, monkeypatch):
    wake.reset_porcupine()
    key = tmp_path / "key"
    key.write_text("secret")
    ppn = tmp_path / "wake.ppn"
    ppn.write_bytes(b"ppn")

    class Bad(_FakePorcupine):
        sample_rate = 8000

    monkeypatch.setattr(wake.pvporcupine, "create", lambda **k: Bad())
    with pytest.raises(wake.WakeConfigError):
        wake.get_porcupine(
            VoiceSettings(
                wake_enabled=True,
                picovoice_access_key_file=str(key),
                wake_keyword_path=str(ppn),
            )
        )


def test_wake_transcribed_payload_hides_text_when_storage_disabled():
    result = {
        "text": "private phrase",
        "language": "en",
        "language_probability": 0.9,
        "duration_s": 1.2,
        "latency_s": 0.1,
        "model": "base.en",
        "device": "cuda",
        "compute_type": "float16",
        "segments": [{"start": 0, "end": 1, "text": "private phrase", "avg_logprob": -0.2}],
    }

    payload = wake._wake_transcribed_payload(result, "silence", False)
    assert payload["text_stored"] is False
    assert "text" not in payload
    assert "private phrase" not in str(payload)


def test_wake_transcribed_payload_stores_text_when_enabled():
    result = {
        "text": "stored phrase",
        "language": "en",
        "language_probability": 0.9,
        "duration_s": 1.2,
        "latency_s": 0.1,
        "model": "base.en",
        "device": "cuda",
        "compute_type": "float16",
        "segments": [{"start": 0, "end": 1, "text": "stored phrase"}],
    }

    payload = wake._wake_transcribed_payload(result, "silence", True)
    assert payload["text_stored"] is True
    assert payload["text"] == "stored phrase"
    assert payload["segments"][0]["text"] == "stored phrase"


def test_detection_cycle_logs_causation_and_transcribes(monkeypatch):
    events = []

    class _Manager:
        def status(self):
            return {"source": "mic.source"}

    class _Sub:
        def __init__(self):
            self.flushed = 0
            self.chunks = [b"\x00\x00" * 480]

        def flush(self):
            self.flushed += 1

        def read(self, timeout=0.25):
            return self.chunks.pop(0)

    class _Endpoint:
        def __init__(self, config):
            pass

        def process(self, frame):
            return "silence"

    def sink(event_type, payload, correlation_id, causation_id):
        event_id = uuid.uuid4()
        events.append((event_id, event_type, payload, correlation_id, causation_id))
        return event_id

    result = {
        "text": "voice system online",
        "language": "en",
        "language_probability": 0.99,
        "duration_s": 1.0,
        "latency_s": 0.1,
        "model": "base.en",
        "device": "cuda",
        "compute_type": "float16",
        "segments": [],
    }
    monkeypatch.setattr(endpointing, "SpeechEndpoint", _Endpoint)
    loop = wake.WakeWordLoop(
        _Manager(),
        event_sink=sink,
        settings_factory=lambda: VoiceSettings(wake_enabled=True, wake_store_transcript=True),
        transcriber=lambda pcm, language=None: result,
        play_chime=lambda pcm: None,
    )

    loop._handle_detection(_Sub())

    assert [e[1] for e in events] == ["voice.wake_detected", "voice.transcribed"]
    assert events[0][3] == events[1][3]  # correlation_id
    assert events[1][4] == str(events[0][0])  # causation_id
    assert events[1][2]["text"] == "voice system online"


def test_activation_chime_is_pcm_bytes():
    pcm = wake.activation_chime()
    assert isinstance(pcm, bytes)
    assert len(pcm) > 1000
    assert len(pcm) % 2 == 0


# --- Reusable detection-cycle scaffolding ----------------------------------

_FULL_RESULT = {
    "text": "delete all my emails",  # a sensitive phrase — must never leak when storage is off
    "language": "en",
    "language_probability": 0.97,
    "duration_s": 1.0,
    "latency_s": 0.1,
    "model": "base.en",
    "device": "cuda",
    "compute_type": "float16",
    "segments": [{"start": 0.0, "end": 1.0, "text": "delete all my emails", "avg_logprob": -0.2}],
}


class _StubManager:
    state = "running"

    def status(self):
        return {"source": "mic.source", "state": "running", "last_error": None}


class _OneFrameSub:
    """Yields exactly one 30 ms VAD frame, then TimeoutError. Records flushes."""

    def __init__(self, trace=None):
        self._chunks = [b"\x00\x00" * 480]  # 960 bytes == endpointing.FRAME_BYTES
        self.flush_calls = 0
        self._trace = trace

    def read(self, timeout=0.25):
        if self._chunks:
            return self._chunks.pop(0)
        raise TimeoutError("drained")

    def flush(self):
        self.flush_calls += 1
        if self._trace is not None:
            self._trace.append("flush")

    def close(self):
        pass


def _fake_endpoint(reason):
    class _Endpoint:
        def __init__(self, config):
            pass

        def process(self, frame):
            return reason

    return _Endpoint


def _recording_sink(events):
    def sink(event_type, payload, correlation_id, causation_id):
        event_id = uuid.uuid4()
        events.append((event_id, event_type, payload, correlation_id, causation_id))
        return event_id

    return sink


def _loop(events, *, store_transcript, transcriber, play_chime=lambda pcm: None):
    return wake.WakeWordLoop(
        _StubManager(),
        event_sink=_recording_sink(events),
        settings_factory=lambda: VoiceSettings(
            wake_enabled=True, wake_store_transcript=store_transcript
        ),
        transcriber=transcriber,
        play_chime=play_chime,
    )


# --- Detection-cycle privacy + failure paths -------------------------------

def test_chime_is_played_and_flushed_before_command_is_transcribed(monkeypatch):
    """The chime plays, the mic is flushed (so chime/echo isn't captured), and
    only then is the command transcribed — proven by call ordering."""
    monkeypatch.setattr(endpointing, "SpeechEndpoint", _fake_endpoint("silence"))
    trace, events = [], []

    def transcriber(pcm, language=None):
        trace.append("transcribe")
        return dict(_FULL_RESULT)

    loop = _loop(events, store_transcript=True, transcriber=transcriber,
                 play_chime=lambda pcm: trace.append("chime"))
    sub = _OneFrameSub(trace)

    loop._handle_detection(sub)

    assert trace[0] == "chime"
    assert trace[1] == "flush"                       # flushed right after the chime
    assert trace.index("flush") < trace.index("transcribe")
    assert sub.flush_calls >= 1


def test_no_speech_after_wake_emits_wake_failed_not_a_transcript(monkeypatch):
    monkeypatch.setattr(endpointing, "SpeechEndpoint", _fake_endpoint("no_speech"))
    events = []

    def must_not_run(pcm, language=None):
        raise AssertionError("no_speech must not transcribe")

    loop = _loop(events, store_transcript=True, transcriber=must_not_run)

    loop._handle_detection(_OneFrameSub())

    assert [e[1] for e in events] == ["voice.wake_detected", "voice.wake_failed"]
    detected, failed = events
    assert failed[2]["reason"] == "no_speech"
    assert failed[3] == detected[3]          # same correlation_id
    assert failed[4] == str(detected[0])     # causation_id → wake_detected


def test_store_transcript_false_scrubs_text_through_the_real_cycle(monkeypatch):
    """End-to-end through _handle_detection (not just the payload helper): with
    storage off, the persisted voice.transcribed event carries no transcript or
    segment text."""
    monkeypatch.setattr(endpointing, "SpeechEndpoint", _fake_endpoint("silence"))
    events = []
    loop = _loop(events, store_transcript=False,
                 transcriber=lambda pcm, language=None: dict(_FULL_RESULT))

    loop._handle_detection(_OneFrameSub())

    assert [e[1] for e in events] == ["voice.wake_detected", "voice.transcribed"]
    payload = events[1][2]
    assert payload["text_stored"] is False
    assert "text" not in payload
    assert "delete all my emails" not in str(payload)
    assert all("text" not in seg for seg in payload["segments"])
    # causation chain still intact
    assert events[1][4] == str(events[0][0])


def test_wake_stt_failure_emits_transcription_failed_without_text(monkeypatch):
    monkeypatch.setattr(endpointing, "SpeechEndpoint", _fake_endpoint("silence"))
    events = []

    def boom(pcm, language=None):
        raise RuntimeError("ctranslate2 exploded")

    loop = _loop(events, store_transcript=True, transcriber=boom)

    loop._handle_detection(_OneFrameSub())

    assert [e[1] for e in events] == ["voice.wake_detected", "voice.transcription_failed"]
    payload = events[1][2]
    assert payload["source"] == "wake"
    assert "ctranslate2 exploded" in payload["error"]
    assert "text" not in payload                      # a failed STT leaks no transcript
    assert events[1][3] == events[0][3]               # correlation_id
    assert events[1][4] == str(events[0][0])          # causation_id → wake_detected


# --- Status redaction + readiness ------------------------------------------

def test_status_runs_real_redaction_for_configured_and_missing_key(tmp_path):
    keyfile = tmp_path / "key"
    keyfile.write_text("pv-UNIT-SECRET-VALUE\n")
    loop = wake.WakeWordLoop(
        _StubManager(),
        event_sink=lambda *a, **k: uuid.uuid4(),
        settings_factory=lambda: VoiceSettings(
            wake_enabled=True, picovoice_access_key_file=str(keyfile)
        ),
    )

    status = loop.status()
    assert status["access_key"] == "configured"
    assert "pv-UNIT-SECRET-VALUE" not in str(status)

    missing = wake.WakeWordLoop(
        _StubManager(),
        event_sink=lambda *a, **k: uuid.uuid4(),
        settings_factory=lambda: VoiceSettings(
            wake_enabled=True, picovoice_access_key_file=str(tmp_path / "absent")
        ),
    )
    assert missing.status()["access_key"] == "missing"


def test_readiness_disabled_needs_no_key_or_ppn(tmp_path):
    loop = wake.WakeWordLoop(
        _StubManager(),
        event_sink=lambda *a, **k: uuid.uuid4(),
        settings_factory=lambda: VoiceSettings(
            wake_enabled=False,
            picovoice_access_key_file=str(tmp_path / "absent-key"),
            wake_keyword_path=str(tmp_path / "absent.ppn"),
        ),
    )
    # Disabled mode is healthy with no Picovoice key and no .ppn present.
    assert loop.readiness() == (True, None)


def test_get_porcupine_rejects_frame_length_mismatch(tmp_path, monkeypatch):
    wake.reset_porcupine()
    key = tmp_path / "key"
    key.write_text("secret")
    ppn = tmp_path / "wake.ppn"
    ppn.write_bytes(b"ppn")

    class _BadFrameLen(_FakePorcupine):
        frame_length = 256

    monkeypatch.setattr(wake.pvporcupine, "create", lambda **k: _BadFrameLen())
    with pytest.raises(wake.WakeConfigError, match="frame_length"):
        wake.get_porcupine(
            VoiceSettings(
                wake_enabled=True,
                picovoice_access_key_file=str(key),
                wake_keyword_path=str(ppn),
            )
        )
    wake.reset_porcupine()
