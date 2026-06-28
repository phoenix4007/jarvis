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


class _CaptureRuntime:
    name = "stub"

    def __init__(self):
        self.seen = {}

    def complete(self, prompt, *, max_output_tokens=None, system_prompt=None,
                 memory_context=None):
        from core.llm.models import CompletionResult

        self.seen = {
            "prompt": prompt,
            "max_output_tokens": max_output_tokens,
            "system_prompt": system_prompt,
            "memory_context": memory_context,
        }
        return CompletionResult(text="ok", runtime="stub", model="stub", latency_s=0.0)


def test_complete_forwards_system_prompt_and_memory_context(monkeypatch):
    runtime = _CaptureRuntime()
    monkeypatch.setattr(service, "get_runtime", lambda s: runtime)
    resp = client.post("/complete", json={
        "prompt": "u", "system_prompt": "persona", "memory_context": "mem",
        "max_output_tokens": 99,
    })
    assert resp.status_code == 200
    assert runtime.seen == {
        "prompt": "u", "max_output_tokens": 99,
        "system_prompt": "persona", "memory_context": "mem",
    }


def test_complete_defaults_optional_fields_to_none(monkeypatch):
    runtime = _CaptureRuntime()
    monkeypatch.setattr(service, "get_runtime", lambda s: runtime)
    client.post("/complete", json={"prompt": "u"})
    assert runtime.seen["system_prompt"] is None
    assert runtime.seen["memory_context"] is None
