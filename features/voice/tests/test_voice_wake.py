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
