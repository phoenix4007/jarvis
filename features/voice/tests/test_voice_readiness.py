"""jarvis-voice /health and /ready — true readiness.

/ready is 200 only when the Piper TTS model loads, the faster-whisper STT model
loads (on the configured device — a real CUDA load when cuda is selected, no
silent fallback), Pulse is reachable, AND Postgres is reachable; 503 otherwise.
``capture_source`` is reported for visibility but a missing mic does NOT fail
readiness (uploads still work). All signals are mocked so the test is
deterministic without audio, a GPU, or a DB.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from core import db
from features.voice import playback, recording, service, stt, tts
from features.voice.config import VoiceSettings

client = TestClient(service.app)


def _all_ok(monkeypatch, *, source="alsa_input.default"):
    monkeypatch.setattr(tts, "get_voice", lambda: object())
    monkeypatch.setattr(stt, "get_model", lambda: object())
    monkeypatch.setattr(playback, "pulse_ready", lambda *a, **k: True)
    monkeypatch.setattr(db, "ping", lambda *a, **k: True)
    monkeypatch.setattr(recording, "default_source", lambda *a, **k: source)


def test_health_liveness():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_ready_when_all_gates_ok_reports_gpu_for_cuda(monkeypatch):
    _all_ok(monkeypatch)
    monkeypatch.setattr(service, "get_voice_settings", lambda: VoiceSettings(stt_device="cuda"))

    resp = client.get("/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["tts_model"] is True
    assert body["stt_model"] is True
    assert body["pulse"] is True
    assert body["postgres"] is True
    assert body["gpu"] is True  # GPU status present + true when cuda selected
    assert body["capture_source"] == "alsa_input.default"
    assert body["wake_word"] == "disabled"


def test_ready_omits_gpu_for_cpu(monkeypatch):
    _all_ok(monkeypatch)
    monkeypatch.setattr(service, "get_voice_settings", lambda: VoiceSettings(stt_device="cpu"))

    resp = client.get("/ready")
    assert resp.status_code == 200
    assert "gpu" not in resp.json()  # only reported when cuda is selected


def test_not_ready_when_cuda_model_cannot_load(monkeypatch):
    """cuda selected + model load fails → 503, stt_model False, gpu False."""
    monkeypatch.setattr(tts, "get_voice", lambda: object())
    monkeypatch.setattr(playback, "pulse_ready", lambda *a, **k: True)
    monkeypatch.setattr(db, "ping", lambda *a, **k: True)
    monkeypatch.setattr(recording, "default_source", lambda *a, **k: "src")
    monkeypatch.setattr(service, "get_voice_settings", lambda: VoiceSettings(stt_device="cuda"))

    def boom():
        raise RuntimeError("CUDA failed to initialize")

    monkeypatch.setattr(stt, "get_model", boom)

    resp = client.get("/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not ready"
    assert body["stt_model"] is False
    assert body["gpu"] is False  # no fake GPU when the CUDA load failed
    assert "CUDA" in body["errors"]["stt_model"]


def test_not_ready_when_tts_model_missing(monkeypatch):
    _all_ok(monkeypatch)

    def boom():
        raise FileNotFoundError("piper model missing")

    monkeypatch.setattr(tts, "get_voice", boom)

    resp = client.get("/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["tts_model"] is False
    assert "errors" in body


def test_not_ready_when_pulse_down(monkeypatch):
    _all_ok(monkeypatch)
    monkeypatch.setattr(playback, "pulse_ready", lambda *a, **k: False)

    resp = client.get("/ready")
    assert resp.status_code == 503
    assert resp.json()["pulse"] is False


def test_not_ready_when_postgres_down(monkeypatch):
    _all_ok(monkeypatch)
    monkeypatch.setattr(db, "ping", lambda *a, **k: False)

    resp = client.get("/ready")
    assert resp.status_code == 503
    assert resp.json()["postgres"] is False


def test_missing_capture_source_does_not_fail_ready(monkeypatch):
    """A missing mic is reported as null but must NOT make /ready fail."""
    _all_ok(monkeypatch, source=None)

    resp = client.get("/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["capture_source"] is None


def test_ready_gates_wake_when_enabled(monkeypatch):
    _all_ok(monkeypatch)
    monkeypatch.setattr(
        service, "get_voice_settings", lambda: VoiceSettings(wake_enabled=True)
    )
    monkeypatch.setattr(service._wake_loop, "readiness", lambda: (False, "missing key"))

    resp = client.get("/ready")

    assert resp.status_code == 503
    body = resp.json()
    assert body["wake_word"] is False
    assert body["errors"]["wake_word"] == "missing key"


def test_ready_accepts_stopped_wake_loop(monkeypatch):
    _all_ok(monkeypatch)
    monkeypatch.setattr(
        service, "get_voice_settings", lambda: VoiceSettings(wake_enabled=True)
    )
    monkeypatch.setattr(service._wake_loop, "readiness", lambda: (True, None))

    resp = client.get("/ready")

    assert resp.status_code == 200
    assert resp.json()["wake_word"] is True
