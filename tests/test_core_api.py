"""jarvis-core API — /health, /ready, /voice/turn.

The turn handler and readiness probe are mocked, so these are deterministic and
need no DB, LLM sidecar, or voice service.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from core import api
from core.readiness import Readiness

client = TestClient(api.app)


def test_health_liveness():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_ready_ok_when_report_ready(monkeypatch):
    monkeypatch.setattr(
        api,
        "readiness_report",
        lambda: Readiness(postgres=True, vector_extension=True, can_append_event=True, redis=True),
    )
    resp = client.get("/ready")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ready"


def test_ready_503_when_report_not_ready(monkeypatch):
    monkeypatch.setattr(
        api,
        "readiness_report",
        lambda: Readiness(postgres=False, vector_extension=False, can_append_event=False, redis=False),
    )
    resp = client.get("/ready")
    assert resp.status_code == 503
    assert resp.json()["status"] == "not ready"


def test_voice_turn_delegates_to_handler(monkeypatch):
    seen = {}

    def fake_handle_turn(text, source, correlation_id, causation_id):
        seen.update(
            text=text, source=source, correlation_id=correlation_id, causation_id=causation_id
        )
        return {"status": "responded", "runtime": "stub", "response_chars": 5}

    monkeypatch.setattr(api.conversation, "handle_turn", fake_handle_turn)

    resp = client.post(
        "/voice/turn",
        json={
            "text": "what time is it",
            "source": "wake",
            "correlation_id": "corr-1",
            "causation_id": "caus-1",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "responded"
    assert seen == {
        "text": "what time is it",
        "source": "wake",
        "correlation_id": "corr-1",
        "causation_id": "caus-1",
    }


def test_voice_turn_requires_text():
    assert client.post("/voice/turn", json={}).status_code == 422


def test_voice_turn_blank_text_is_ignored():
    # Whitespace-only reaches the handler, which rejects it before any event,
    # LLM call, or speech (so this needs no DB / mocks).
    resp = client.post("/voice/turn", json={"text": "   "})
    assert resp.status_code == 200
    assert resp.json() == {"status": "ignored", "reason": "blank_text"}


def test_voice_turn_empty_text_is_ignored():
    # Empty string also routes to the handler — the core boundary owns blank
    # handling, so the API no longer pre-rejects it at the validation layer.
    resp = client.post("/voice/turn", json={"text": ""})
    assert resp.status_code == 200
    assert resp.json() == {"status": "ignored", "reason": "blank_text"}
