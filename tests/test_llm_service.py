"""jarvis-llm sidecar API — /health, /ready, /complete.

Deterministic: the default stub runtime needs no auth, and the failed-CLI path
is exercised by selecting codex_cli with no binary on PATH.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from core.llm import runtimes, service
from core.llm.config import LLMSettings

client = TestClient(service.app)


def test_health_liveness():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_ready_stub_needs_no_auth(monkeypatch):
    monkeypatch.setattr(service, "get_llm_settings", lambda: LLMSettings(runtime="stub"))
    resp = client.get("/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["runtime"] == "stub"


def test_ready_cli_runtime_without_binary_is_503(monkeypatch):
    monkeypatch.setattr(service, "get_llm_settings", lambda: LLMSettings(runtime="codex_cli"))
    monkeypatch.setattr(runtimes.shutil, "which", lambda b: None)  # binary missing
    resp = client.get("/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not ready"
    assert body["runtime"] == "codex_cli"
    assert "not found" in body["error"]


def test_complete_stub_returns_completion_result(monkeypatch):
    monkeypatch.setattr(service, "get_llm_settings", lambda: LLMSettings(runtime="stub"))
    resp = client.post("/complete", json={"prompt": "what is the date"})
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"text", "runtime", "model", "latency_s", "status", "usage", "error"}
    assert body["status"] == "ok"
    assert body["runtime"] == "stub"
    assert "what is the date" in body["text"]


def test_complete_requires_a_prompt():
    assert client.post("/complete", json={}).status_code == 422
    assert client.post("/complete", json={"prompt": ""}).status_code == 422
