"""openWakeWord wake loop helpers and privacy-sensitive event payloads.

Deterministic and credential-free: openWakeWord's ``Model`` is faked, so no real
ONNX model files or audio are needed. Real WebRTC VAD is exercised elsewhere.
"""

from __future__ import annotations

import threading
import time
import uuid

import numpy as np
import pytest

from features.voice import endpointing, wake
from features.voice.config import VoiceSettings


class _FakeOWWModel:
    """Stand-in for openwakeword.model.Model with a fixed per-frame score."""

    def __init__(self, score: float = 0.0, *, key: str = "hey_jarvis_v0.1"):
        self._score = score
        self.models = {key: object()}
        self._key = key
        self.reset_calls = 0
        self.predicted: list[int] = []

    def predict(self, samples):
        self.predicted.append(len(samples))
        return {self._key: self._score}

    def reset(self):
        self.reset_calls += 1


def _make_model_files(tmp_path):
    """Create the three local model files the loader checks for."""
    wake_path = tmp_path / "hey_jarvis_v0.1.onnx"
    wake_path.write_bytes(b"wake")
    (tmp_path / "melspectrogram.onnx").write_bytes(b"mel")
    (tmp_path / "embedding_model.onnx").write_bytes(b"emb")
    return wake_path


def _settings(tmp_path, **overrides):
    base = dict(
        wake_enabled=True,
        wake_model_dir=str(tmp_path),
        wake_model_path=str(tmp_path / "hey_jarvis_v0.1.onnx"),
        wake_inference_framework="onnx",
    )
    base.update(overrides)
    return VoiceSettings(**base)


# --- Model loading ---------------------------------------------------------

def test_get_model_loads_from_local_paths(tmp_path, monkeypatch):
    wake.reset_model()
    _make_model_files(tmp_path)
    created = []
    fake = _FakeOWWModel()

    def Model(**kwargs):
        created.append(kwargs)
        return fake

    monkeypatch.setattr(wake.oww_model, "Model", Model)
    settings = _settings(tmp_path, wake_threshold=0.42)

    assert wake.get_model(settings) is fake
    assert wake.get_model(settings) is fake  # cached — built once
    assert len(created) == 1
    assert created[0]["wakeword_models"] == [str(tmp_path / "hey_jarvis_v0.1.onnx")]
    assert created[0]["melspec_model_path"] == str(tmp_path / "melspectrogram.onnx")
    assert created[0]["embedding_model_path"] == str(tmp_path / "embedding_model.onnx")
    assert created[0]["inference_framework"] == "onnx"
    wake.reset_model()


def test_get_model_missing_wake_file_is_hard_error(tmp_path):
    wake.reset_model()
    # No model files created at all.
    with pytest.raises(wake.WakeConfigError, match="wake model file is missing"):
        wake.get_model(_settings(tmp_path))


def test_get_model_missing_feature_model_is_hard_error(tmp_path):
    wake.reset_model()
    (tmp_path / "hey_jarvis_v0.1.onnx").write_bytes(b"wake")  # only the wake model
    with pytest.raises(wake.WakeConfigError, match="melspectrogram model is missing"):
        wake.get_model(_settings(tmp_path))


def test_get_model_rejects_when_configured_key_absent(tmp_path, monkeypatch):
    """If the loaded model doesn't expose the configured key, fail fast rather
    than scanning forever and never triggering."""
    wake.reset_model()
    _make_model_files(tmp_path)
    monkeypatch.setattr(
        wake.oww_model, "Model", lambda **k: _FakeOWWModel(key="some_other_model")
    )
    with pytest.raises(wake.WakeConfigError, match="not found"):
        wake.get_model(_settings(tmp_path))
    wake.reset_model()


def test_concurrent_first_init_creates_model_once(tmp_path, monkeypatch):
    wake.reset_model()
    _make_model_files(tmp_path)
    fake = _FakeOWWModel()
    calls = []

    def Model(**kwargs):
        time.sleep(0.05)
        calls.append(kwargs)
        return fake

    monkeypatch.setattr(wake.oww_model, "Model", Model)
    settings = _settings(tmp_path)

    results = []
    threads = [threading.Thread(target=lambda: results.append(wake.get_model(settings))) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)

    assert results == [fake, fake]
    assert len(calls) == 1
    wake.reset_model()


# --- Transcribed payload privacy -------------------------------------------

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
    # The wake_detected payload reports the openWakeWord model + threshold, no secret.
    detected_payload = events[0][2]
    assert detected_payload["engine"] == "openwakeword"
    assert detected_payload["model"] == "hey_jarvis_v0.1.onnx"
    assert "access_key" not in detected_payload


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


# --- Wake scan loop with fake predictions ----------------------------------

class _ScriptedSub:
    """Serves a fixed list of chunks across the scan + command phases, then ends
    the loop. Frames feed both wake scanning and (post-detection) VAD capture."""

    def __init__(self, frames):
        self._frames = list(frames)
        self.loop = None
        self.flush_calls = 0

    def read(self, timeout=0.25):
        if self._frames:
            return self._frames.pop(0)
        if self.loop is not None:
            self.loop._stop.set()  # drained -> let the scan loop exit
        raise TimeoutError("drained")

    def flush(self):
        self.flush_calls += 1

    def close(self):
        pass


class _ManagerWithSub:
    state = "running"

    def __init__(self, sub):
        self._sub = sub

    def subscribe(self):
        return self._sub

    def start(self):
        pass

    def status(self):
        return {"source": "mic.source", "state": "running", "last_error": None}


def _run_loop_once(score, frames, *, monkeypatch, store_transcript=True):
    fake = _FakeOWWModel(score=score)
    monkeypatch.setattr(wake, "get_model", lambda settings=None: fake)
    monkeypatch.setattr(endpointing, "SpeechEndpoint", _fake_endpoint("silence"))
    sub = _ScriptedSub(frames)
    manager = _ManagerWithSub(sub)
    events = []
    loop = wake.WakeWordLoop(
        manager,
        event_sink=_recording_sink(events),
        settings_factory=lambda: VoiceSettings(
            wake_enabled=True, wake_store_transcript=store_transcript, wake_threshold=0.5
        ),
        transcriber=lambda pcm, language=None: dict(_FULL_RESULT),
        play_chime=lambda pcm: None,
    )
    sub.loop = loop
    loop._run()
    return events, fake


def test_scan_loop_emits_event_chain_on_high_score(monkeypatch):
    """A fake prediction above threshold drives the full chain through _run:
    wake_detected -> transcribed, with correlation/causation intact."""
    wake_frame = b"\x00\x00" * 1280   # 2560 bytes == one openWakeWord frame
    vad_frame = b"\x00\x00" * 480     # 960 bytes  == one WebRTC VAD frame
    events, fake = _run_loop_once(0.99, [wake_frame, vad_frame], monkeypatch=monkeypatch)

    assert [e[1] for e in events] == ["voice.wake_detected", "voice.transcribed"]
    assert events[0][3] == events[1][3]            # shared correlation_id
    assert events[1][4] == str(events[0][0])       # causation_id → wake_detected
    assert events[1][2]["text"] == "delete all my emails"  # store_transcript=True here
    # predict() ran on a 1280-sample frame (2560 bytes / 2).
    assert fake.predicted and fake.predicted[0] == 1280
    assert fake.reset_calls >= 1                    # buffer reset around detection


def test_scan_loop_ignores_scores_below_threshold(monkeypatch):
    wake_frame = b"\x00\x00" * 1280
    events, fake = _run_loop_once(0.10, [wake_frame], monkeypatch=monkeypatch)

    assert events == []          # below threshold -> no detection, no events
    assert fake.predicted == [1280]


# --- Status (no secrets) + readiness ---------------------------------------

def test_status_reports_model_and_threshold_without_secret_or_transcript():
    """status() exposes the openWakeWord model + threshold and NEVER an access
    key (there is none) or any transcript text."""
    loop = wake.WakeWordLoop(
        _StubManager(),
        event_sink=lambda *a, **k: uuid.uuid4(),
        settings_factory=lambda: VoiceSettings(
            wake_enabled=True,
            wake_model_path="/models/openwakeword/hey_jarvis_v0.1.onnx",
            wake_threshold=0.42,
        ),
    )

    status = loop.status()
    assert status["enabled"] is True
    assert status["engine"] == "openwakeword"
    assert status["model"] == "hey_jarvis_v0.1.onnx"
    assert status["threshold"] == 0.42
    assert status["store_transcript"] is False
    assert "access_key" not in status          # no secret concept anymore
    assert "text" not in status                # status never carries transcript text


def test_readiness_disabled_needs_no_model(tmp_path):
    loop = wake.WakeWordLoop(
        _StubManager(),
        event_sink=lambda *a, **k: uuid.uuid4(),
        settings_factory=lambda: VoiceSettings(
            wake_enabled=False,
            wake_model_dir=str(tmp_path),
            wake_model_path=str(tmp_path / "absent.onnx"),
        ),
    )
    # Disabled mode is healthy with no wake model files present at all.
    assert loop.readiness() == (True, None)


def test_readiness_enabled_fails_when_model_missing(tmp_path):
    """Enabled wake hard-gates on the local model: a missing file is unhealthy."""
    wake.reset_model()
    loop = wake.WakeWordLoop(
        _StubManager(),
        event_sink=lambda *a, **k: uuid.uuid4(),
        settings_factory=lambda: _settings(tmp_path),  # files not created
    )
    ok, err = loop.readiness()
    assert ok is False
    assert "missing" in err
