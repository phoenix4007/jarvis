"""LLM runtimes — stub determinism + mocked CLI/HTTP behavior.

No real Codex/Claude/OpenAI auth is used: subprocess and httpx are mocked. The
assertions cover the contract the task pins down — stdin prompt, args list /
never shell=True, subscription env-key clearing, isolated workdir, timeout
handling, the openai_compatible payload/header shape, and the CompletionResult
shape for every runtime.
"""

from __future__ import annotations

import json
import subprocess
import types

import pytest

from core.llm import runtimes
from core.llm.config import LLMSettings

_RESULT_KEYS = {"text", "runtime", "model", "latency_s", "status", "usage", "error"}


class _Recorder:
    """Stand-in for subprocess.run — records the call, returns a fake process."""

    def __init__(self, *, stdout="", stderr="", returncode=0, raise_timeout=False):
        self.calls: list[tuple] = []
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode
        self.raise_timeout = raise_timeout

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        if self.raise_timeout:
            raise subprocess.TimeoutExpired(cmd=args, timeout=kwargs.get("timeout"))
        return types.SimpleNamespace(
            returncode=self.returncode, stdout=self.stdout, stderr=self.stderr
        )

    @property
    def args(self):
        return self.calls[0][0]

    @property
    def kwargs(self):
        return self.calls[0][1]


def _which_found(monkeypatch):
    monkeypatch.setattr(runtimes.shutil, "which", lambda b: f"/usr/bin/{b}")


# --- Stub ------------------------------------------------------------------

def test_stub_is_ready_and_deterministic():
    runtime = runtimes.StubRuntime(LLMSettings(runtime="stub"))
    assert runtime.readiness() == (True, None)

    result = runtime.complete("  hello jarvis  ")
    assert result.status == "ok"
    assert result.runtime == "stub"
    assert result.model == "stub"
    assert "hello jarvis" in result.text
    assert set(result.as_dict()) == _RESULT_KEYS  # full CompletionResult shape


# --- Codex CLI -------------------------------------------------------------

def test_codex_feeds_stdin_isolated_workdir_and_args_list(monkeypatch):
    _which_found(monkeypatch)
    rec = _Recorder(stdout="codex replies here")
    monkeypatch.setattr(runtimes.subprocess, "run", rec)

    runtime = runtimes.CodexCliRuntime(LLMSettings(runtime="codex_cli"))
    result = runtime.complete("what is the time")

    assert result.status == "ok"
    assert result.runtime == "codex_cli"
    assert result.text == "codex replies here"  # last-message file empty -> stdout
    # args is a list, never a shell string, and runs `codex exec`.
    assert isinstance(rec.args, list)
    assert rec.args[0] == "codex" and "exec" in rec.args
    assert rec.args[-1] == "-"  # prompt read from stdin
    assert "--skip-git-repo-check" in rec.args
    assert rec.kwargs.get("shell") in (None, False)
    assert rec.kwargs["input"] == "what is the time"  # prompt via stdin
    # Isolated, empty workdir — never the JARVIS repo.
    cwd = rec.kwargs["cwd"]
    assert "jarvis-llm-" in cwd


def test_codex_subscription_clears_api_keys(monkeypatch):
    _which_found(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("CODEX_API_KEY", "codex-test")
    rec = _Recorder(stdout="ok")
    monkeypatch.setattr(runtimes.subprocess, "run", rec)

    # Default (subscription) mode: keys must be stripped from the subprocess env.
    runtimes.CodexCliRuntime(LLMSettings(runtime="codex_cli")).complete("hi")
    env = rec.kwargs["env"]
    assert "OPENAI_API_KEY" not in env
    assert "CODEX_API_KEY" not in env


def test_codex_api_key_mode_keeps_keys(monkeypatch):
    _which_found(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    rec = _Recorder(stdout="ok")
    monkeypatch.setattr(runtimes.subprocess, "run", rec)

    runtimes.CodexCliRuntime(
        LLMSettings(runtime="codex_cli", codex_api_key_mode=True)
    ).complete("hi")
    assert rec.kwargs["env"].get("OPENAI_API_KEY") == "sk-test"


def test_codex_timeout_is_a_failed_result(monkeypatch):
    _which_found(monkeypatch)
    monkeypatch.setattr(
        runtimes.subprocess, "run", _Recorder(raise_timeout=True)
    )
    result = runtimes.CodexCliRuntime(
        LLMSettings(runtime="codex_cli", runtime_timeout=3)
    ).complete("hi")
    assert result.status == "failed"
    assert "timed out" in result.error


def test_codex_missing_binary_fails_fast(monkeypatch):
    monkeypatch.setattr(runtimes.shutil, "which", lambda b: None)
    result = runtimes.CodexCliRuntime(LLMSettings(runtime="codex_cli")).complete("hi")
    assert result.status == "failed"
    assert "not found" in result.error


def test_codex_readiness_binary_not_found(monkeypatch):
    monkeypatch.setattr(runtimes.shutil, "which", lambda b: None)
    ok, err = runtimes.CodexCliRuntime(LLMSettings(runtime="codex_cli")).readiness()
    assert ok is False and "not found" in err


def test_codex_subscription_readiness_login_status_ok(monkeypatch):
    _which_found(monkeypatch)
    rec = _Recorder(stdout="Logged in using ChatGPT", returncode=0)
    monkeypatch.setattr(runtimes.subprocess, "run", rec)
    ok, err = runtimes.CodexCliRuntime(LLMSettings(runtime="codex_cli")).readiness()
    assert ok is True and err is None
    # Runs `codex login status` as an args list, never shell=True.
    assert rec.args == ["codex", "login", "status"]
    assert rec.kwargs.get("shell") in (None, False)


def test_codex_subscription_readiness_login_status_nonzero(monkeypatch):
    _which_found(monkeypatch)
    monkeypatch.setattr(runtimes.subprocess, "run", _Recorder(returncode=1))
    ok, err = runtimes.CodexCliRuntime(LLMSettings(runtime="codex_cli")).readiness()
    assert ok is False and "not logged in" in err


def test_codex_subscription_readiness_login_status_timeout(monkeypatch):
    _which_found(monkeypatch)
    monkeypatch.setattr(runtimes.subprocess, "run", _Recorder(raise_timeout=True))
    ok, err = runtimes.CodexCliRuntime(LLMSettings(runtime="codex_cli")).readiness()
    assert ok is False and "timed out" in err


def test_codex_subscription_readiness_login_status_exec_error(monkeypatch):
    _which_found(monkeypatch)
    def _raise(*args, **kwargs):
        raise OSError("no such file")
    monkeypatch.setattr(runtimes.subprocess, "run", _raise)
    ok, err = runtimes.CodexCliRuntime(LLMSettings(runtime="codex_cli")).readiness()
    assert ok is False and "exec failed" in err


def test_codex_api_key_mode_readiness_key_present(monkeypatch):
    _which_found(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    ok, err = runtimes.CodexCliRuntime(
        LLMSettings(runtime="codex_cli", codex_api_key_mode=True)
    ).readiness()
    assert ok is True and err is None


def test_codex_api_key_mode_readiness_no_key(monkeypatch):
    _which_found(monkeypatch)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("CODEX_API_KEY", raising=False)
    ok, err = runtimes.CodexCliRuntime(
        LLMSettings(runtime="codex_cli", codex_api_key_mode=True)
    ).readiness()
    assert ok is False and "not set" in err


# --- Claude CLI readiness --------------------------------------------------

def test_claude_subscription_readiness_auth_status_ok(monkeypatch):
    _which_found(monkeypatch)
    rec = _Recorder(stdout='{"loggedIn": true, "email": "user@example.com"}', returncode=0)
    monkeypatch.setattr(runtimes.subprocess, "run", rec)
    ok, err = runtimes.ClaudeCliRuntime(LLMSettings(runtime="claude_cli")).readiness()
    assert ok is True and err is None
    # Runs `claude auth status` as an args list, never shell=True.
    assert rec.args == ["claude", "auth", "status"]
    assert rec.kwargs.get("shell") in (None, False)


def test_claude_subscription_readiness_auth_status_logged_out(monkeypatch):
    _which_found(monkeypatch)
    rec = _Recorder(stdout='{"loggedIn": false}', returncode=0)
    monkeypatch.setattr(runtimes.subprocess, "run", rec)
    ok, err = runtimes.ClaudeCliRuntime(LLMSettings(runtime="claude_cli")).readiness()
    assert ok is False and "not logged in" in err


def test_claude_subscription_readiness_auth_status_nonzero(monkeypatch):
    _which_found(monkeypatch)
    monkeypatch.setattr(runtimes.subprocess, "run", _Recorder(returncode=1))
    ok, err = runtimes.ClaudeCliRuntime(LLMSettings(runtime="claude_cli")).readiness()
    assert ok is False and "not logged in" in err


def test_claude_subscription_readiness_auth_status_timeout(monkeypatch):
    _which_found(monkeypatch)
    monkeypatch.setattr(runtimes.subprocess, "run", _Recorder(raise_timeout=True))
    ok, err = runtimes.ClaudeCliRuntime(LLMSettings(runtime="claude_cli")).readiness()
    assert ok is False and "timed out" in err


def test_claude_subscription_readiness_auth_status_exec_error(monkeypatch):
    _which_found(monkeypatch)
    def _raise(*args, **kwargs):
        raise OSError("exec failed")
    monkeypatch.setattr(runtimes.subprocess, "run", _raise)
    ok, err = runtimes.ClaudeCliRuntime(LLMSettings(runtime="claude_cli")).readiness()
    assert ok is False and "exec failed" in err


def test_claude_subscription_readiness_non_json_output_trusts_exit_code(monkeypatch):
    _which_found(monkeypatch)
    rec = _Recorder(stdout="Successfully logged in", returncode=0)
    monkeypatch.setattr(runtimes.subprocess, "run", rec)
    ok, err = runtimes.ClaudeCliRuntime(LLMSettings(runtime="claude_cli")).readiness()
    assert ok is True and err is None


def test_claude_api_key_mode_readiness_key_present(monkeypatch):
    _which_found(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    ok, err = runtimes.ClaudeCliRuntime(
        LLMSettings(runtime="claude_cli", claude_api_key_mode=True)
    ).readiness()
    assert ok is True and err is None


def test_claude_api_key_mode_readiness_no_key(monkeypatch):
    _which_found(monkeypatch)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    ok, err = runtimes.ClaudeCliRuntime(
        LLMSettings(runtime="claude_cli", claude_api_key_mode=True)
    ).readiness()
    assert ok is False and "not set" in err


# --- Claude CLI completion -------------------------------------------------

def test_claude_parses_json_and_never_uses_bare(monkeypatch):
    _which_found(monkeypatch)
    payload = {
        "type": "result",
        "is_error": False,
        "result": "hello there",
        "usage": {"input_tokens": 5, "output_tokens": 3},
        "model": "claude-test",
    }
    rec = _Recorder(stdout=json.dumps(payload))
    monkeypatch.setattr(runtimes.subprocess, "run", rec)

    result = runtimes.ClaudeCliRuntime(LLMSettings(runtime="claude_cli")).complete("hi")

    assert result.status == "ok"
    assert result.text == "hello there"
    assert result.usage == {"input_tokens": 5, "output_tokens": 3}
    assert result.model == "claude-test"
    assert rec.args[:2] == ["claude", "-p"]
    assert "--output-format" in rec.args and "json" in rec.args
    assert "--bare" not in rec.args  # --bare would defeat the Pro login
    # --tools "" explicitly disables all tool grants — no repo access, no Bash.
    assert "--tools" in rec.args
    assert rec.args[rec.args.index("--tools") + 1] == ""
    assert rec.kwargs["input"] == "hi"  # prompt via stdin
    assert "jarvis-llm-" in rec.kwargs["cwd"]


def test_claude_subscription_clears_anthropic_key(monkeypatch):
    _which_found(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant")
    rec = _Recorder(stdout='{"is_error": false, "result": "ok"}')
    monkeypatch.setattr(runtimes.subprocess, "run", rec)

    runtimes.ClaudeCliRuntime(LLMSettings(runtime="claude_cli")).complete("hi")
    assert "ANTHROPIC_API_KEY" not in rec.kwargs["env"]


def test_claude_falls_back_to_text_when_not_json(monkeypatch):
    _which_found(monkeypatch)
    rec = _Recorder(stdout="just plain text")
    monkeypatch.setattr(runtimes.subprocess, "run", rec)

    result = runtimes.ClaudeCliRuntime(LLMSettings(runtime="claude_cli")).complete("hi")
    assert result.status == "ok"
    assert result.text == "just plain text"


def test_claude_is_error_json_is_failed(monkeypatch):
    _which_found(monkeypatch)
    rec = _Recorder(stdout='{"is_error": true, "result": "model overloaded"}')
    monkeypatch.setattr(runtimes.subprocess, "run", rec)

    result = runtimes.ClaudeCliRuntime(LLMSettings(runtime="claude_cli")).complete("hi")
    assert result.status == "failed"
    assert "overloaded" in result.error


# --- OpenAI-compatible -----------------------------------------------------

class _FakeResp:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


def _capture_post(monkeypatch, data):
    captured = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        return _FakeResp(data)

    monkeypatch.setattr(runtimes.httpx, "post", fake_post)
    return captured


def test_openai_compat_default_token_field_and_no_header(monkeypatch):
    data = {"choices": [{"message": {"content": "hi from backend"}}], "model": "m"}
    captured = _capture_post(monkeypatch, data)

    runtime = runtimes.OpenAICompatibleRuntime(
        LLMSettings(
            runtime="openai_compatible",
            openai_compat_base_url="http://host.docker.internal:9000",
            openai_compat_model="gpt-x",
        )
    )
    result = runtime.complete("hello", max_output_tokens=42)

    assert result.status == "ok"
    assert result.text == "hi from backend"
    assert captured["url"].endswith("/v1/chat/completions")
    # Default token field; the alternate field is absent.
    assert captured["json"]["max_completion_tokens"] == 42
    assert "max_tokens" not in captured["json"]
    assert "x-openclaw-model" not in captured["headers"]


def test_openai_compat_alt_token_field_and_openclaw_header(monkeypatch):
    data = {"choices": [{"message": {"content": "ok"}}]}
    captured = _capture_post(monkeypatch, data)

    runtime = runtimes.OpenAICompatibleRuntime(
        LLMSettings(
            runtime="openai_compatible",
            openai_compat_base_url="http://backend:9000",
            openai_compat_token_field="max_tokens",
            openai_compat_model_header="claude-3-5",
            openai_compat_token="secret-token",
        )
    )
    result = runtime.complete("hello")

    assert "max_tokens" in captured["json"]
    assert "max_completion_tokens" not in captured["json"]
    assert captured["headers"]["x-openclaw-model"] == "claude-3-5"
    assert captured["headers"]["Authorization"] == "Bearer secret-token"
    assert set(result.as_dict()) == _RESULT_KEYS


def test_openai_compat_unconfigured_is_not_ready():
    runtime = runtimes.OpenAICompatibleRuntime(LLMSettings(runtime="openai_compatible"))
    ok, err = runtime.readiness()
    assert ok is False and "BASE_URL" in err


# --- Runtime selection -----------------------------------------------------

@pytest.mark.parametrize(
    "name,cls",
    [
        ("stub", runtimes.StubRuntime),
        ("codex_cli", runtimes.CodexCliRuntime),
        ("claude_cli", runtimes.ClaudeCliRuntime),
        ("openai_compatible", runtimes.OpenAICompatibleRuntime),
    ],
)
def test_get_runtime_resolves_each(name, cls):
    assert isinstance(runtimes.get_runtime(LLMSettings(runtime=name)), cls)


def test_get_runtime_unknown_fails_clearly():
    runtime = runtimes.get_runtime(LLMSettings(runtime="bogus"))
    ok, err = runtime.readiness()
    assert ok is False and "unknown" in err.lower()
    assert runtime.complete("hi").status == "failed"
