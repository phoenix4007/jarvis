"""Wake-word service control API."""

from __future__ import annotations

from fastapi.testclient import TestClient

from features.voice import service
from features.voice.config import VoiceSettings

client = TestClient(service.app)


def test_wake_status_runs_real_status_and_redacts_key(tmp_path, monkeypatch):
    """GET /wake/status exercises the REAL loop.status() — not a mock of it —
    and the raw access key value never appears in the response (only the
    "configured"/"missing" state), nor is any transcript text exposed."""
    keyfile = tmp_path / "picovoice_access_key"
    keyfile.write_text("pv-SUPER-SECRET-KEY-VALUE\n")
    monkeypatch.setattr(
        service,
        "get_voice_settings",
        lambda: VoiceSettings(wake_enabled=False, picovoice_access_key_file=str(keyfile)),
    )

    resp = client.get("/wake/status")

    assert resp.status_code == 200
    body = resp.json()
    # State is reported, the secret itself is not.
    assert body["access_key"] == "configured"
    assert body["enabled"] is False
    assert body["state"] == "stopped"
    assert body["store_transcript"] is False
    raw = resp.text
    assert "pv-SUPER-SECRET-KEY-VALUE" not in raw
    # No transcript text field is ever surfaced by status.
    assert "text" not in body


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
            return {"enabled": True, "state": "running", "access_key": "configured"}

    monkeypatch.setattr(service, "get_voice_settings", lambda: VoiceSettings(wake_enabled=True))
    monkeypatch.setattr(service, "_wake_loop", _Loop())

    assert client.post("/wake/start").status_code == 200
    assert client.post("/wake/stop").status_code == 200
    assert calls == [("start", "api"), ("stop", "api")]
