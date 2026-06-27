"""jarvis-core HTTP API — the orchestration surface jarvis-voice calls.

Endpoints (production health-check standard):
- ``GET /health`` — liveness: the process is up.
- ``GET /ready``  — readiness: reuses ``core.readiness`` (Postgres reachable with
  the ``vector`` extension, an event can append, Redis answers). 503 until ready.
- ``POST /voice/turn`` — run one conversation turn (text -> LLM -> spoken reply).

On startup the orchestrator discovers + starts features (the role the heartbeat
held in task 1.1); the deterministic heartbeat loop itself lands in task 4.3.
The Docker healthcheck stays ``python -m core.readiness`` (same readiness logic).
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Optional

from fastapi import FastAPI, Response
from pydantic import BaseModel

from core import conversation
from core.orchestrator import Orchestrator
from core.readiness import readiness_report

_orchestrator = Orchestrator()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _orchestrator.discover()
    _orchestrator.start_all()
    print(
        "jarvis-core up. features=" + (", ".join(sorted(_orchestrator.features)) or "(none)"),
        flush=True,
    )
    try:
        yield
    finally:
        _orchestrator.stop_all()


app = FastAPI(title="JARVIS Core", lifespan=lifespan)


class TurnRequest(BaseModel):
    # ``text`` is required but blank/whitespace is not rejected here — the core
    # turn boundary (conversation.handle_turn) strips it and returns an "ignored"
    # result, so blank handling lives in exactly one place.
    text: str
    source: str = "wake"
    correlation_id: Optional[str] = None
    causation_id: Optional[str] = None


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/ready")
def ready(response: Response) -> dict:
    report = readiness_report()
    if not report.ready:
        response.status_code = 503
    return {"status": "ready" if report.ready else "not ready", **asdict(report)}


@app.post("/voice/turn")
def voice_turn(req: TurnRequest) -> dict:
    return conversation.handle_turn(
        req.text, req.source, req.correlation_id, req.causation_id
    )
