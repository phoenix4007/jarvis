"""Task 1.5 hardening: durable ``voice.response_failed`` on a failed core hand-off.

``_post_core_turn`` hands a finished transcript to jarvis-core. The hand-off
counts as successful only when core returns a 2xx *and* a JSON body whose
``status == "responded"``. Every other outcome (transport error, non-2xx,
unparseable/non-object body, or a body status that isn't ``responded``) must
append an immutable ``voice.response_failed`` event (``stage=core_turn``) that
preserves the original correlation/causation ids and records useful non-secret
metadata — never the transcript text or the response body. These tests drive
each branch against the real Postgres event log (``db_available``).
"""

from __future__ import annotations

import uuid

import httpx

from core.event_log import query_events
from features.voice import service

# A sentinel transcript that must never appear in a persisted event payload.
_SECRET = "secret transcript do not store"


def _call(monkeypatch, post_impl) -> tuple[str, str]:
    cid, caus = str(uuid.uuid4()), str(uuid.uuid4())
    monkeypatch.setattr(service.httpx, "post", post_impl)
    service._post_core_turn(_SECRET, "wake", cid, caus)
    return cid, caus


def _failed_rows(cid: str) -> list:
    return query_events(event_type="voice.response_failed", correlation_id=cid)


def test_success_logs_no_failure_event(db_available, monkeypatch):
    def post(url, **kwargs):
        return httpx.Response(200, json={"status": "responded", "runtime": "stub"})

    cid, _ = _call(monkeypatch, post)
    assert _failed_rows(cid) == []  # a clean hand-off records nothing voice-side


def test_transport_exception_logs_failure(db_available, monkeypatch):
    def post(url, **kwargs):
        raise httpx.ConnectError("connection refused")

    cid, caus = _call(monkeypatch, post)
    rows = _failed_rows(cid)
    assert len(rows) == 1
    payload = rows[0]["payload"]
    assert payload["stage"] == "core_turn"
    assert "request failed" in payload["error"]
    assert "status_code" not in payload  # core was never reached
    assert str(rows[0]["correlation_id"]) == cid
    assert str(rows[0]["causation_id"]) == caus  # voice.transcribed preserved
    # Privacy: the transcript is never persisted.
    assert "text" not in payload
    assert _SECRET not in str(payload)


def test_non_2xx_logs_failure_with_status_code(db_available, monkeypatch):
    def post(url, **kwargs):
        return httpx.Response(503, json={"status": "error"})

    cid, caus = _call(monkeypatch, post)
    rows = _failed_rows(cid)
    assert len(rows) == 1
    payload = rows[0]["payload"]
    assert payload["stage"] == "core_turn"
    assert payload["status_code"] == 503
    assert str(rows[0]["causation_id"]) == caus
    assert _SECRET not in str(payload)


def test_malformed_non_json_body_logs_failure(db_available, monkeypatch):
    def post(url, **kwargs):
        return httpx.Response(200, text="not json{")

    cid, _ = _call(monkeypatch, post)
    rows = _failed_rows(cid)
    assert len(rows) == 1
    payload = rows[0]["payload"]
    assert payload["stage"] == "core_turn"
    assert payload["status_code"] == 200  # core answered, the body was unusable
    assert "JSON" in payload["error"]


def test_non_object_json_body_logs_failure(db_available, monkeypatch):
    def post(url, **kwargs):
        return httpx.Response(200, json=["not", "an", "object"])

    cid, _ = _call(monkeypatch, post)
    rows = _failed_rows(cid)
    assert len(rows) == 1
    payload = rows[0]["payload"]
    assert payload["stage"] == "core_turn"
    assert payload["status_code"] == 200


def test_2xx_status_not_responded_logs_failure(db_available, monkeypatch):
    # Core returns HTTP 200 but the turn itself failed (e.g. the LLM stage).
    def post(url, **kwargs):
        return httpx.Response(200, json={"status": "failed", "stage": "llm"})

    cid, caus = _call(monkeypatch, post)
    rows = _failed_rows(cid)
    assert len(rows) == 1
    payload = rows[0]["payload"]
    assert payload["stage"] == "core_turn"
    assert payload["status_code"] == 200
    assert payload["response_status"] == "failed"  # non-secret status core reported
    assert payload["response_stage"] == "llm"      # ...and the stage it failed at
    assert str(rows[0]["causation_id"]) == caus
    assert _SECRET not in str(payload)
