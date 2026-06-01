"""Service readiness: core readiness probe + web /health and /ready."""

from __future__ import annotations

from fastapi.testclient import TestClient

from core.readiness import readiness_report
from interfaces.web.app import app

client = TestClient(app)


def test_core_readiness_report(db_available):
    report = readiness_report()
    assert report.postgres is True
    assert report.vector_extension is True
    assert report.can_append_event is True
    assert report.redis is True
    assert report.ready is True


def test_readiness_probe_is_side_effect_free(db_available):
    """The probe rolls back its append — it must not persist a row."""
    from core.event_log import query_events

    before = len(query_events(event_type="core.readiness_probed", limit=1000))
    readiness_report()
    after = len(query_events(event_type="core.readiness_probed", limit=1000))
    assert after == before


def test_web_health_liveness():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_web_ready_readiness(db_available):
    resp = client.get("/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["vector_extension"] is True
