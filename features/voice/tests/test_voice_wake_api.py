"""Wake-word service control API."""

from __future__ import annotations

from fastapi.testclient import TestClient

from features.voice import service
from features.voice.config import VoiceSettings

client = TestClient(service.app)


def test_wake_status_redacts_key_and_never_includes_transcript(monkeypatch):
    monkeypatch.setattr(
        service._wake_loop,
        "status",
        lambda: {
            "enabled": False,
            "state": "stopped",
            "access_key": "configured",
            "store_transcript": False,
            "last_text": None,
            "capture": {"state": "stopped"},
        },
    )

    resp = client.get("/wake/status")

    assert resp.status_code == 200
    body = resp.json()
    assert body["access_key"] == "configured"
    assert "secret phrase" not in str(body).lower()


def test_wake_start_disabled_returns_503(monkeypatch):
    monkeypatch.setattr(
        service, "get_voice_settings", lambda: VoiceSettings(wake_enabled=False)
    )

    resp = client.post("/wake/start")

    assert resp.status_code == 503
    assert resp.json()["status"] == "failed"


def test_wake_start_stop_enabled(monkeypatch):
    calls = []

    class _Loop:
        def start(self, trigger="api"):
            calls.append(("start", trigger))

        def stop(self, trigger="api"):
            calls.append(("stop", trigger))

        def status(self):
            return {"enabled": True, "state": "running", "access_key": "configured"}

    monkeypatch.setattr(service, "get_voice_settings", lambda: VoiceSettings(wake_enabled=True))
    monkeypatch.setattr(service, "_wake_loop", _Loop())

    assert client.post("/wake/start").status_code == 200
    assert client.post("/wake/stop").status_code == 200
    assert calls == [("start", "api"), ("stop", "api")]
