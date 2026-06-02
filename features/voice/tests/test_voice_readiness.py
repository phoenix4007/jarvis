"""jarvis-voice /health and /ready — true voice readiness (model + pulse).

/ready is 200 only when the Piper model loads AND Pulse is reachable; 503
otherwise. Both signals are mocked so the test is deterministic without audio.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from features.voice import playback, service, tts

client = TestClient(service.app)


def test_health_liveness():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_ready_when_model_and_pulse_ok(monkeypatch):
    monkeypatch.setattr(tts, "get_voice", lambda: object())
    monkeypatch.setattr(playback, "pulse_ready", lambda *a, **k: True)

    resp = client.get("/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["model"] is True
    assert body["pulse"] is True


def test_not_ready_when_model_missing(monkeypatch):
    def boom():
        raise FileNotFoundError("model missing")

    monkeypatch.setattr(tts, "get_voice", boom)
    monkeypatch.setattr(playback, "pulse_ready", lambda *a, **k: True)

    resp = client.get("/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not ready"
    assert body["model"] is False
    assert "error" in body


def test_not_ready_when_pulse_down(monkeypatch):
    monkeypatch.setattr(tts, "get_voice", lambda: object())
    monkeypatch.setattr(playback, "pulse_ready", lambda *a, **k: False)

    resp = client.get("/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not ready"
    assert body["pulse"] is False
