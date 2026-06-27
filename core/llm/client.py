"""Core-side client for the jarvis-llm sidecar.

``complete(prompt)`` POSTs to the sidecar's ``/complete`` and returns a
``CompletionResult``. Any transport problem (sidecar down, timeout, bad status)
is folded into a ``status="failed"`` result so the caller treats "the LLM is
unreachable" the same as "the LLM failed" — one failure stage to handle.
"""

from __future__ import annotations

from typing import Optional

import httpx

from core.llm.config import LLMSettings, get_llm_settings
from core.llm.models import CompletionResult


def _compose(prompt: str, memory_context: Optional[str]) -> str:
    """Prepend the bounded memory block (if any) as reference data, then the turn.

    The memory block is rendered + escaped + provenance-stamped upstream (in
    core.memory.retrieval); here it is just a prefix string, so callers/tests that
    forward only ``prompt`` are unaffected.
    """
    if memory_context:
        return f"{memory_context}\n\n{prompt}"
    return prompt


def complete(
    prompt: str,
    *,
    max_output_tokens: Optional[int] = None,
    correlation_id: Optional[str] = None,
    memory_context: Optional[str] = None,
    settings: Optional[LLMSettings] = None,
) -> CompletionResult:
    settings = settings or get_llm_settings()
    payload: dict = {"prompt": _compose(prompt, memory_context), "correlation_id": correlation_id}
    if max_output_tokens is not None:
        payload["max_output_tokens"] = max_output_tokens
    try:
        resp = httpx.post(
            f"{settings.service_url}/complete",
            json=payload,
            timeout=settings.client_timeout,
        )
        resp.raise_for_status()
    except Exception as exc:
        return CompletionResult.failure(
            settings.runtime, "unknown", f"llm sidecar unreachable: {exc}"
        )
    try:
        body = resp.json()
    except Exception:
        return CompletionResult.failure(
            settings.runtime, "unknown", "malformed sidecar response (not valid JSON)"
        )
    if not isinstance(body, dict):
        return CompletionResult.failure(
            settings.runtime, "unknown", "malformed sidecar response (non-object body)"
        )
    # text must be a string — a list/dict passes from_dict silently then raises
    # downstream (e.g. at shape_for_speech).  status must be a string so result.ok
    # and error routing behave correctly.
    if not isinstance(body.get("text", ""), str) or not isinstance(
        body.get("status", "failed"), str
    ):
        return CompletionResult.failure(
            settings.runtime, "unknown", "malformed sidecar response (invalid field types)"
        )
    try:
        return CompletionResult.from_dict(body)
    except Exception:
        # Catches type-conversion errors such as float("bad") for latency_s.
        return CompletionResult.failure(
            settings.runtime, "unknown", "malformed sidecar response (invalid field types)"
        )
