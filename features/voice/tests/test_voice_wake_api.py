"""Wake-word service control API."""

from __future__ import annotations

from fastapi.testclient import TestClient

from features.voice import service
from features.voice.config import VoiceSettings

client = TestClient(service.app)


def test_wake_status_runs_real_status_reports_model_no_secret(monkeypatch):
    """GET /wake/status exercises the REAL loop.status() — not a mock of it — and
    reports the openWakeWord engine/model/threshold with no secret (there is none)
    and no transcript text."""
    monkeypatch.setattr(
        service,
        "get_voice_settings",
        lambda: VoiceSettings(
            wake_enabled=False,
            wake_model_path="/models/openwakeword/hey_jarvis_v0.1.onnx",
            wake_threshold=0.5,
        ),
    )

    resp = client.get("/wake/status")

    assert resp.status_code == 200
    body = resp.json()
    assert body["enabled"] is False
    assert body["state"] == "stopped"
    assert body["engine"] == "openwakeword"
    assert body["model"] == "hey_jarvis_v0.1.onnx"
    assert body["threshold"] == 0.5
    assert body["store_transcript"] is False
    # No Picovoice/access-key concept anymore, and never any transcript text.
    assert "access_key" not in body
    assert "text" not in body
    assert "picovoice" not in resp.text.lower()


def test_wake_start_disabled_returns_503(monkeypatch):
    monkeypatch.setattr(
        service, "get_voice_settings", lambda: VoiceSettings(wake_enabled=False)
    )

    resp = client.post("/wake/start")

    assert resp.status_code == 503
    assert resp.json()["status"] == "failed"


def test_wake_stop_disabled_returns_503(monkeypatch):
    """Stop is refused with a clear error when wake is disabled, never 500."""
    monkeypatch.setattr(
        service, "get_voice_settings", lambda: VoiceSettings(wake_enabled=False)
    )

    resp = client.post("/wake/stop")

    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "failed"
    assert "disabled" in body["error"]


def test_wake_start_stop_enabled(monkeypatch):
    calls = []

    class _Loop:
        def start(self, trigger="api"):
            calls.append(("start", trigger))

        def stop(self, trigger="api"):
            calls.append(("stop", trigger))

        def status(self):
            return {"enabled": True, "state": "running", "engine": "openwakeword"}

    monkeypatch.setattr(service, "get_voice_settings", lambda: VoiceSettings(wake_enabled=True))
    monkeypatch.setattr(service, "_wake_loop", _Loop())

    assert client.post("/wake/start").status_code == 200
    assert client.post("/wake/stop").status_code == 200
    assert calls == [("start", "api"), ("stop", "api")]
