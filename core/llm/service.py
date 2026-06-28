"""jarvis-llm sidecar — owns the LLM runtimes/auth, exposes an internal API.

Endpoints (production health-check standard):
- ``GET /health``   — liveness: the process is up.
- ``GET /ready``    — readiness: the active runtime can serve. ``stub`` is ready
  with no external auth; CLI runtimes require their binary + a login/auth home;
  ``openai_compatible`` only needs its base URL configured (lightly).
- ``POST /complete`` — run one completion through the active runtime and return a
  ``CompletionResult``. Always 200 with a ``status`` field — a runtime failure is
  reported in the body (``status: "failed"`` + ``error``), not as an HTTP 5xx.

Not host-published — reachable only on the Docker network at
``http://jarvis-llm:8300`` (see docker-compose.yml). The runtime is selected by
``LLM_RUNTIME`` (default ``stub``).
"""

from __future__ import annotations

from typing import Optional

from fastapi import FastAPI, Response
from pydantic import BaseModel, Field

from core.llm.config import get_llm_settings
from core.llm.runtimes import get_runtime

app = FastAPI(title="JARVIS LLM")


class CompletionRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    max_output_tokens: Optional[int] = None
    correlation_id: Optional[str] = None
    # First-class, optional, kept separate from prompt (never flattened in core):
    # a non-sensitive persona and a bounded memory reference block.
    system_prompt: Optional[str] = None
    memory_context: Optional[str] = None


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/ready")
def ready(response: Response) -> dict:
    runtime = get_runtime(get_llm_settings())
    ok, err = runtime.readiness()
    body: dict = {"status": "ready" if ok else "not ready", "runtime": runtime.name}
    if not ok:
        body["error"] = err
        response.status_code = 503
    return body


@app.post("/complete")
def complete(req: CompletionRequest) -> dict:
    runtime = get_runtime(get_llm_settings())
    result = runtime.complete(
        req.prompt,
        max_output_tokens=req.max_output_tokens,
        system_prompt=req.system_prompt,
        memory_context=req.memory_context,
    )
    return result.as_dict()
