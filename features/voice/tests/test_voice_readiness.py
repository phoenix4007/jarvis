"""jarvis-voice /health and /ready — true readiness (model + pulse + postgres).

/ready is 200 only when the Piper model loads, Pulse is reachable, AND Postgres
is reachable; 503 otherwise. Postgres counts because ``voice.spoken`` is an
event-log action — a voice that can't log isn't ready. All three signals are
mocked so the test is deterministic without audio or a DB.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from core import db
from features.voice import playback, service, tts

client = TestClient(service.app)


def test_health_liveness():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_ready_when_model_pulse_and_postgres_ok(monkeypatch):
    monkeypatch.setattr(tts, "get_voice", lambda: object())
    monkeypatch.setattr(playback, "pulse_ready", lambda *a, **k: True)
    monkeypatch.setattr(db, "ping", lambda *a, **k: True)

    resp = client.get("/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["model"] is True
    assert body["pulse"] is True
    assert body["postgres"] is True


def test_not_ready_when_model_missing(monkeypatch):
    def boom():
        raise FileNotFoundError("model missing")

    monkeypatch.setattr(tts, "get_voice", boom)
    monkeypatch.setattr(playback, "pulse_ready", lambda *a, **k: True)
    monkeypatch.setattr(db, "ping", lambda *a, **k: True)

    resp = client.get("/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not ready"
    assert body["model"] is False
    assert "error" in body


def test_not_ready_when_pulse_down(monkeypatch):
    monkeypatch.setattr(tts, "get_voice", lambda: object())
    monkeypatch.setattr(playback, "pulse_ready", lambda *a, **k: False)
    monkeypatch.setattr(db, "ping", lambda *a, **k: True)

    resp = client.get("/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not ready"
    assert body["pulse"] is False


def test_not_ready_when_postgres_down(monkeypatch):
    monkeypatch.setattr(tts, "get_voice", lambda: object())
    monkeypatch.setattr(playback, "pulse_ready", lambda *a, **k: True)
    monkeypatch.setattr(db, "ping", lambda *a, **k: False)

    resp = client.get("/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not ready"
    assert body["postgres"] is False
