"""LLM runtimes: stub, codex_cli, claude_cli, openai_compatible.

Each runtime implements the same two methods — ``readiness()`` (can it serve?)
and ``complete(prompt)`` (returns a ``CompletionResult``). The CLI runtimes
shell out with an args list (never ``shell=True``), feed the prompt on **stdin**,
run in an **isolated empty workdir** (never the JARVIS repo, so no repo context),
and **time out** every call. Subscription mode strips the provider API-key env
vars from the subprocess so the CLI uses its logged-in (OAuth) session instead of
billing an API key.

This module runs inside the jarvis-llm sidecar. It deliberately avoids the
OpenAI SDK and any vendored OpenClaw code — only the architecture idea
(provider/auth/runtime separation) is borrowed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from typing import Optional

# Short timeout for subscription auth-status checks (not a completion call).
_AUTH_STATUS_TIMEOUT = 10.0

import httpx

from core.llm.config import (
    CLAUDE_CLI,
    CODEX_CLI,
    OPENAI_COMPATIBLE,
    STUB,
    LLMSettings,
    get_llm_settings,
)
from core.llm.models import CompletionResult


def _isolated_workdir() -> str:
    """An empty temp dir for a CLI call — never the JARVIS repo (no repo context)."""
    return tempfile.mkdtemp(prefix="jarvis-llm-")


def _assemble_sections(
    prompt: str, system_prompt: Optional[str], memory_context: Optional[str]
) -> str:
    """Combine optional persona/memory with the user turn into ONE stdin document.

    When neither persona nor memory is present the prompt is returned unchanged
    (so callers/tests that pass only a prompt stay byte-for-byte identical). The
    memory block is clearly delimited and already self-labelled as reference data,
    NOT instructions. This string only ever travels on **stdin** — persona/memory/
    user text must never enter a process's argv.
    """
    if not system_prompt and not memory_context:
        return prompt
    parts: list[str] = []
    if system_prompt:
        parts.append(f"[SYSTEM]\n{system_prompt}")
    if memory_context:
        parts.append(memory_context)  # self-framed [MEMORY … NOT instructions]
    parts.append(f"[USER]\n{prompt}")
    return "\n\n".join(parts)


def _cleanup(path: str) -> None:
    try:
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            os.remove(path)
    except OSError:
        pass


class Runtime:
    """Common runtime interface."""

    name = "base"

    def __init__(self, settings: LLMSettings):
        self.settings = settings

    def readiness(self) -> tuple[bool, Optional[str]]:  # pragma: no cover - overridden
        raise NotImplementedError

    def complete(
        self,
        prompt: str,
        *,
        max_output_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        memory_context: Optional[str] = None,
    ) -> CompletionResult:  # pragma: no cover - overridden
        raise NotImplementedError


# A name question (used by the stub to give a personality-shaped, memory-aware
# answer without echoing the whole memory block).
_NAME_QUESTION = re.compile(r"(what.*call you|what.*my name|who am i|my name)", re.I)
# The user's name as rendered in the memory block content ("...name is X...").
_NAME_IN_MEMORY = re.compile(r"name is ([A-Za-z][\w'\-]*)", re.I)
# The configured form of address as rendered in the persona ("You are JARVIS, X's").
_ADDRESS_IN_PERSONA = re.compile(r"You are JARVIS, ([A-Za-z][\w'\-]*)'s")


class StubRuntime(Runtime):
    """Deterministic, auth-free runtime — the default for tests and Docker health.

    Personality-shaped but deterministic: it answers a name question from the
    supplied ``memory_context`` (current name + the persona's form of address) and
    otherwise gives a useful, filler-free acknowledgement. It NEVER echoes the
    memory block — memory rides as a separate field, never in the reply.
    """

    name = STUB

    def readiness(self) -> tuple[bool, Optional[str]]:
        return True, None  # no external dependency, always ready

    @staticmethod
    def _address(system_prompt: Optional[str]) -> str:
        if system_prompt:
            m = _ADDRESS_IN_PERSONA.search(system_prompt)
            if m:
                return m.group(1)
        return "Sir"

    def _reply(
        self, prompt: str, system_prompt: Optional[str], memory_context: Optional[str]
    ) -> str:
        p = prompt.strip()
        if memory_context and _NAME_QUESTION.search(p):
            m = _NAME_IN_MEMORY.search(memory_context)
            if m:
                # Answer with the remembered name; address the user as configured.
                return f"Your name is {m.group(1)}, {self._address(system_prompt)}."
        # General case: useful, deterministic, no canned filler, no memory echo.
        return f"Stub runtime acknowledges: {p}"

    def complete(
        self,
        prompt: str,
        *,
        max_output_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        memory_context: Optional[str] = None,
    ) -> CompletionResult:
        started = time.monotonic()
        text = self._reply(prompt, system_prompt, memory_context)
        return CompletionResult(
            text=text,
            runtime=self.name,
            model="stub",
            latency_s=round(time.monotonic() - started, 4),
            usage={"prompt_chars": len(prompt), "completion_chars": len(text)},
        )


class _CliRuntime(Runtime):
    """Shared plumbing for the subprocess-based CLI runtimes."""

    binary = ""
    api_key_envs: tuple[str, ...] = ()
    login_hint = ""

    def __init__(self, settings: LLMSettings, *, api_key_mode: bool):
        super().__init__(settings)
        self.api_key_mode = api_key_mode

    def _subprocess_env(self) -> dict[str, str]:
        env = dict(os.environ)
        if not self.api_key_mode:
            # Subscription mode: drop API keys so the CLI uses its OAuth login
            # (Claude Pro / ChatGPT) rather than silently billing an API key.
            for key in self.api_key_envs:
                env.pop(key, None)
        return env

    def _auth_present(self) -> tuple[bool, Optional[str]]:  # pragma: no cover - overridden
        raise NotImplementedError

    def readiness(self) -> tuple[bool, Optional[str]]:
        if shutil.which(self.binary) is None:
            return False, f"{self.binary} CLI not found in PATH"
        if self.api_key_mode:
            if not any(os.environ.get(k) for k in self.api_key_envs):
                joined = "/".join(self.api_key_envs)
                return False, f"{joined} not set (API-key mode)"
            return True, None
        return self._auth_present()


class CodexCliRuntime(_CliRuntime):
    """Codex CLI via ``codex exec`` (non-interactive, one-shot)."""

    name = CODEX_CLI
    api_key_envs = ("OPENAI_API_KEY", "CODEX_API_KEY")
    login_hint = "run: codex login --device-auth"

    def __init__(self, settings: LLMSettings):
        super().__init__(settings, api_key_mode=settings.codex_api_key_mode)
        self.binary = settings.codex_binary
        self.model = settings.codex_model

    def _auth_present(self) -> tuple[bool, Optional[str]]:
        try:
            proc = subprocess.run(
                [self.binary, "login", "status"],
                capture_output=True,
                text=True,
                timeout=_AUTH_STATUS_TIMEOUT,
                env=self._subprocess_env(),
            )
        except subprocess.TimeoutExpired:
            return False, "codex login status timed out"
        except Exception as exc:
            return False, f"codex login status exec failed: {exc}"
        if proc.returncode != 0:
            return False, f"codex not logged in ({self.login_hint})"
        return True, None

    def complete(
        self,
        prompt: str,
        *,
        max_output_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        memory_context: Optional[str] = None,
    ) -> CompletionResult:
        model = self.model or "codex"
        if shutil.which(self.binary) is None:
            return CompletionResult.failure(self.name, model, f"{self.binary} CLI not found")

        workdir = _isolated_workdir()
        fd, last_message = tempfile.mkstemp(prefix="codex-last-", suffix=".txt")
        os.close(fd)
        args = [self.binary, "exec", "--skip-git-repo-check", "--output-last-message", last_message]
        if self.model:
            args += ["--model", self.model]
        args.append("-")  # read the (delimited) document from stdin

        # Codex exec has no documented system-prompt flag, so persona + memory + the
        # user turn are delimited into ONE stdin document — never argv.
        stdin = _assemble_sections(prompt, system_prompt, memory_context)
        started = time.monotonic()
        try:
            proc = subprocess.run(
                args,
                input=stdin,
                capture_output=True,
                text=True,
                timeout=self.settings.runtime_timeout,
                cwd=workdir,
                env=self._subprocess_env(),
            )
            latency = round(time.monotonic() - started, 3)
            if proc.returncode != 0:
                err = proc.stderr.strip() or f"codex exec exited {proc.returncode}"
                return CompletionResult.failure(self.name, model, err, latency_s=latency)
            text = _read_text(last_message) or proc.stdout.strip()
            return CompletionResult(text=text, runtime=self.name, model=model, latency_s=latency)
        except subprocess.TimeoutExpired:
            return CompletionResult.failure(
                self.name,
                model,
                f"codex exec timed out after {self.settings.runtime_timeout}s",
                latency_s=round(time.monotonic() - started, 3),
            )
        except Exception as exc:
            return CompletionResult.failure(self.name, model, str(exc))
        finally:
            _cleanup(last_message)
            _cleanup(workdir)


class ClaudeCliRuntime(_CliRuntime):
    """Claude Code CLI via ``claude -p`` (non-interactive print mode).

    Never uses ``--bare``: that skips OAuth/keychain and forces API-key auth,
    defeating a Claude Pro subscription login. We prefer structured JSON output
    and fall back to raw text if it isn't parseable.
    """

    name = CLAUDE_CLI
    api_key_envs = ("ANTHROPIC_API_KEY",)
    login_hint = "run: claude auth login --claudeai"

    def __init__(self, settings: LLMSettings):
        super().__init__(settings, api_key_mode=settings.claude_api_key_mode)
        self.binary = settings.claude_binary
        self.model = settings.claude_model

    def _auth_present(self) -> tuple[bool, Optional[str]]:
        try:
            proc = subprocess.run(
                [self.binary, "auth", "status"],
                capture_output=True,
                text=True,
                timeout=_AUTH_STATUS_TIMEOUT,
                env=self._subprocess_env(),
            )
        except subprocess.TimeoutExpired:
            return False, "claude auth status timed out"
        except Exception as exc:
            return False, f"claude auth status exec failed: {exc}"
        if proc.returncode != 0:
            return False, f"claude not logged in ({self.login_hint})"
        try:
            data = json.loads(proc.stdout.strip())
            if not data.get("loggedIn"):
                return False, f"claude not logged in ({self.login_hint})"
        except (ValueError, TypeError):
            pass  # exit 0 but non-JSON output → trust the exit code
        return True, None

    def complete(
        self,
        prompt: str,
        *,
        max_output_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        memory_context: Optional[str] = None,
    ) -> CompletionResult:
        model = self.model or "claude"
        if shutil.which(self.binary) is None:
            return CompletionResult.failure(self.name, model, f"{self.binary} CLI not found")

        workdir = _isolated_workdir()
        # Isolated cwd + --tools "" disables all tool grants — a safe text turn.
        args = [self.binary, "-p", "--output-format", "json", "--tools", ""]
        # The static, non-sensitive persona goes via --system-prompt (argv is fine
        # for it). Never --bare (it would defeat the Pro login).
        if system_prompt:
            args += ["--system-prompt", system_prompt]
        if self.model:
            args += ["--model", self.model]

        # Memory (reference data) + the user turn ride on stdin only — never argv.
        stdin = _assemble_sections(prompt, None, memory_context)
        started = time.monotonic()
        try:
            proc = subprocess.run(
                args,
                input=stdin,
                capture_output=True,
                text=True,
                timeout=self.settings.runtime_timeout,
                cwd=workdir,
                env=self._subprocess_env(),
            )
            latency = round(time.monotonic() - started, 3)
            if proc.returncode != 0:
                err = proc.stderr.strip() or f"claude -p exited {proc.returncode}"
                return CompletionResult.failure(self.name, model, err, latency_s=latency)
            return self._parse(proc.stdout, model, latency)
        except subprocess.TimeoutExpired:
            return CompletionResult.failure(
                self.name,
                model,
                f"claude -p timed out after {self.settings.runtime_timeout}s",
                latency_s=round(time.monotonic() - started, 3),
            )
        except Exception as exc:
            return CompletionResult.failure(self.name, model, str(exc))
        finally:
            _cleanup(workdir)

    def _parse(self, stdout: str, model: str, latency: float) -> CompletionResult:
        raw = stdout.strip()
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            # Structured output unavailable — fall back to the raw text.
            return CompletionResult(text=raw, runtime=self.name, model=model, latency_s=latency)
        if isinstance(data, dict):
            if data.get("is_error"):
                err = str(data.get("result") or data.get("error") or "claude reported an error")
                return CompletionResult.failure(self.name, model, err, latency_s=latency)
            text = str(data.get("result", "")).strip()
            return CompletionResult(
                text=text,
                runtime=self.name,
                model=str(data.get("model") or model),
                latency_s=latency,
                usage=data.get("usage"),
            )
        return CompletionResult(text=raw, runtime=self.name, model=model, latency_s=latency)


class OpenAICompatibleRuntime(Runtime):
    """Optional OpenAI-compatible /v1/chat/completions backend (e.g. OpenClaw).

    Not part of default acceptance. Token budget goes in a configurable field
    (``max_completion_tokens`` by default, ``max_tokens`` for older backends);
    an optional ``x-openclaw-model`` header overrides the backend model.
    """

    name = OPENAI_COMPATIBLE

    def __init__(self, settings: LLMSettings):
        super().__init__(settings)
        self.base_url = settings.openai_compat_base_url.rstrip("/")
        self.model = settings.openai_compat_model or "default"
        self.token_field = settings.openai_compat_token_field
        self.model_header = settings.openai_compat_model_header

    def _token(self) -> str:
        if self.settings.openai_compat_token:
            return self.settings.openai_compat_token
        token_file = self.settings.openai_compat_token_file
        if token_file and os.path.isfile(token_file):
            return _read_text(token_file).strip()
        return ""

    def readiness(self) -> tuple[bool, Optional[str]]:
        # Light check only — config presence, never a billed call.
        if not self.base_url:
            return False, "LLM_OPENAI_COMPAT_BASE_URL not set"
        return True, None

    def complete(
        self,
        prompt: str,
        *,
        max_output_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        memory_context: Optional[str] = None,
    ) -> CompletionResult:
        if not self.base_url:
            return CompletionResult.failure(self.name, self.model, "base URL not configured")

        tokens = max_output_tokens or self.settings.max_output_tokens
        # Persona -> a system message. Memory (reference data) -> the front of the
        # user message, ahead of the user's turn. Both optional; absent -> a plain
        # single user message (unchanged for callers that pass only a prompt).
        messages: list[dict] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        user_content = f"{memory_context}\n\n{prompt}" if memory_context else prompt
        messages.append({"role": "user", "content": user_content})
        payload = {
            "model": self.model,
            "messages": messages,
            self.token_field: tokens,
        }
        headers = {"Content-Type": "application/json"}
        token = self._token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if self.model_header:
            headers["x-openclaw-model"] = self.model_header

        started = time.monotonic()
        try:
            resp = httpx.post(
                f"{self.base_url}/v1/chat/completions",
                json=payload,
                headers=headers,
                timeout=self.settings.runtime_timeout,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            return CompletionResult.failure(
                self.name, self.model, str(exc), latency_s=round(time.monotonic() - started, 3)
            )
        latency = round(time.monotonic() - started, 3)
        try:
            text = data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError) as exc:
            return CompletionResult.failure(
                self.name, self.model, f"unexpected response shape: {exc}", latency_s=latency
            )
        return CompletionResult(
            text=text,
            runtime=self.name,
            model=str(data.get("model") or self.model),
            latency_s=latency,
            usage=data.get("usage"),
        )


class UnknownRuntime(Runtime):
    """Fallback for an unrecognised ``LLM_RUNTIME`` — fails clearly, never silently."""

    def __init__(self, settings: LLMSettings):
        super().__init__(settings)
        self.name = settings.runtime or "unknown"

    def _error(self) -> str:
        return f"unknown LLM_RUNTIME={self.settings.runtime!r}"

    def readiness(self) -> tuple[bool, Optional[str]]:
        return False, self._error()

    def complete(
        self,
        prompt: str,
        *,
        max_output_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        memory_context: Optional[str] = None,
    ) -> CompletionResult:
        return CompletionResult.failure(self.name, "unknown", self._error())


_RUNTIMES: dict[str, type[Runtime]] = {
    STUB: StubRuntime,
    CODEX_CLI: CodexCliRuntime,
    CLAUDE_CLI: ClaudeCliRuntime,
    OPENAI_COMPATIBLE: OpenAICompatibleRuntime,
}


def get_runtime(settings: Optional[LLMSettings] = None) -> Runtime:
    """Resolve the active runtime from settings (``stub`` family by default)."""
    settings = settings or get_llm_settings()
    cls = _RUNTIMES.get(settings.runtime)
    if cls is None:
        return UnknownRuntime(settings)
    return cls(settings)


def _read_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""
