"""core/llm/client.py — sidecar transport and malformed-response handling.

httpx.post is mocked throughout. Tests cover: transport errors, 4xx errors,
valid 2xx dict responses, 2xx non-JSON bodies, and 2xx non-dict JSON bodies.
Malformed 2xx responses must yield CompletionResult.failure with runtime stamped
from settings (so conversation records stage=llm, not turn_handler). Error
messages must not include response bodies or prompt text.
"""

from __future__ import annotations

import pytest

from core.llm import client
from core.llm.config import LLMSettings
from core.llm.models import FAILED, OK


class _FakeResp:
    def __init__(self, *, status_code=200, json_raises=False, json_val=None):
        self.status_code = status_code
        self._json_raises = json_raises
        self._json_val = json_val

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")

    def json(self):
        if self._json_raises:
            raise ValueError("not valid JSON")
        return self._json_val


def _settings(**kw):
    return LLMSettings(service_url="http://fake-sidecar:8300", **kw)


def _patch_post(monkeypatch, resp):
    monkeypatch.setattr(client.httpx, "post", lambda *a, **kw: resp)


# --- payload: separate first-class fields, never flattened ------------------

def _capture_post(monkeypatch):
    captured = {}

    def fake_post(url, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        return _FakeResp(json_val={
            "text": "ok", "runtime": "stub", "model": "stub",
            "latency_s": 0.0, "status": "ok",
        })

    monkeypatch.setattr(client.httpx, "post", fake_post)
    return captured


def test_payload_keeps_fields_separate_and_unflattened(monkeypatch):
    captured = _capture_post(monkeypatch)
    client.complete(
        "user turn", system_prompt="PERSONA",
        memory_context="[MEMORY]ref[/MEMORY]", max_output_tokens=50,
        settings=_settings(runtime="stub"),
    )
    body = captured["json"]
    assert body["prompt"] == "user turn"  # NOT flattened
    assert body["system_prompt"] == "PERSONA"
    assert body["memory_context"] == "[MEMORY]ref[/MEMORY]"
    assert body["max_output_tokens"] == 50
    # Persona/memory never leak into the prompt field.
    assert "MEMORY" not in body["prompt"] and "PERSONA" not in body["prompt"]


def test_payload_omits_optional_fields_when_absent(monkeypatch):
    captured = _capture_post(monkeypatch)
    client.complete("just a turn", settings=_settings(runtime="stub"))
    body = captured["json"]
    assert body["prompt"] == "just a turn"
    assert "system_prompt" not in body
    assert "memory_context" not in body


# --- transport errors -------------------------------------------------------

def _raise_connection(*a, **kw):
    raise Exception("connection refused")


def test_transport_error_is_failure(monkeypatch):
    monkeypatch.setattr(client.httpx, "post", _raise_connection)
    result = client.complete("hi", settings=_settings(runtime="stub"))
    assert result.status == FAILED
    assert "sidecar unreachable" in result.error
    assert result.runtime == "stub"


def test_transport_error_does_not_include_prompt(monkeypatch):
    SECRET = "my secret prompt"
    monkeypatch.setattr(client.httpx, "post", _raise_connection)
    result = client.complete(SECRET, settings=_settings(runtime="stub"))
    assert SECRET not in (result.error or "")


# --- 4xx / 5xx responses ----------------------------------------------------

def test_4xx_response_is_failure(monkeypatch):
    _patch_post(monkeypatch, _FakeResp(status_code=503))
    result = client.complete("hi", settings=_settings(runtime="stub"))
    assert result.status == FAILED
    assert "sidecar unreachable" in result.error


# --- 2xx valid dict ---------------------------------------------------------

def test_valid_dict_2xx_is_ok(monkeypatch):
    _patch_post(monkeypatch, _FakeResp(json_val={
        "text": "hello", "runtime": "stub", "model": "stub",
        "latency_s": 0.1, "status": "ok",
    }))
    result = client.complete("hi", settings=_settings())
    assert result.status == OK
    assert result.text == "hello"
    assert result.runtime == "stub"


# --- 2xx malformed: non-JSON body -------------------------------------------

def test_non_json_2xx_is_failure(monkeypatch):
    _patch_post(monkeypatch, _FakeResp(json_raises=True))
    result = client.complete("hi", settings=_settings(runtime="codex_cli"))
    assert result.status == FAILED
    assert result.runtime == "codex_cli"
    assert result.error is not None
    assert "malformed" in result.error or "JSON" in result.error


def test_non_json_error_excludes_body(monkeypatch):
    _patch_post(monkeypatch, _FakeResp(json_raises=True))
    result = client.complete("secret payload", settings=_settings(runtime="stub"))
    # No response body content (we didn't get parseable JSON anyway) or prompt.
    assert "secret payload" not in (result.error or "")


# --- 2xx malformed: non-dict JSON -------------------------------------------

def test_json_list_2xx_is_failure(monkeypatch):
    _patch_post(monkeypatch, _FakeResp(json_val=["list", "not", "a", "dict"]))
    result = client.complete("hi", settings=_settings(runtime="claude_cli"))
    assert result.status == FAILED
    assert result.runtime == "claude_cli"
    assert "malformed" in result.error
    # Response body content must not leak into the error.
    assert "list" not in result.error


def test_json_null_2xx_is_failure(monkeypatch):
    _patch_post(monkeypatch, _FakeResp(json_val=None))
    result = client.complete("hi", settings=_settings(runtime="stub"))
    assert result.status == FAILED
    assert "malformed" in result.error


def test_json_scalar_2xx_is_failure(monkeypatch):
    _patch_post(monkeypatch, _FakeResp(json_val=42))
    result = client.complete("hi", settings=_settings(runtime="stub"))
    assert result.status == FAILED
    assert "malformed" in result.error


# --- 2xx malformed: invalid field types ------------------------------------

def test_invalid_latency_s_is_failure(monkeypatch):
    # float("bad") raises ValueError inside from_dict — must fold to failure.
    _patch_post(monkeypatch, _FakeResp(json_val={
        "text": "hello", "runtime": "stub", "model": "stub",
        "latency_s": "bad", "status": "ok",
    }))
    result = client.complete("hi", settings=_settings(runtime="stub"))
    assert result.status == FAILED
    assert result.runtime == "stub"
    assert "malformed" in result.error
    assert "bad" not in result.error  # response value must not appear in error


def test_non_string_text_list_is_failure(monkeypatch):
    # list text passes from_dict silently, then raises at shape_for_speech etc.
    _patch_post(monkeypatch, _FakeResp(json_val={
        "text": ["part1", "part2"], "runtime": "stub", "model": "stub",
        "latency_s": 0.1, "status": "ok",
    }))
    result = client.complete("hi", settings=_settings(runtime="stub"))
    assert result.status == FAILED
    assert result.runtime == "stub"
    assert "malformed" in result.error
    assert "part1" not in result.error  # response content must not appear in error


def test_non_string_text_dict_is_failure(monkeypatch):
    _patch_post(monkeypatch, _FakeResp(json_val={
        "text": {"nested": "value"}, "runtime": "stub", "model": "stub",
        "latency_s": 0.1, "status": "ok",
    }))
    result = client.complete("hi", settings=_settings(runtime="stub"))
    assert result.status == FAILED
    assert "malformed" in result.error
    assert "nested" not in result.error


def test_non_string_status_is_failure(monkeypatch):
    # A non-string status would silently produce ok=False with no error message.
    _patch_post(monkeypatch, _FakeResp(json_val={
        "text": "hello", "runtime": "stub", "model": "stub",
        "latency_s": 0.1, "status": 1,
    }))
    result = client.complete("hi", settings=_settings(runtime="stub"))
    assert result.status == FAILED
    assert "malformed" in result.error
