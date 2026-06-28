"""jarvis-core HTTP API — the orchestration surface jarvis-voice calls.

Endpoints (production health-check standard):
- ``GET /health`` — liveness: the process is up.
- ``GET /ready``  — readiness: Postgres, pgvector, event append, Redis, and (when
  enabled) the memory schema and local embedding model. 503 until ready.
- ``POST /voice/turn`` — run one conversation turn (text -> LLM -> spoken reply).

On startup the orchestrator discovers + starts features (the role the heartbeat
held in task 1.1); the deterministic heartbeat loop itself lands in task 4.3.
The Docker healthcheck calls this endpoint so it uses the complete readiness gate.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Optional

from fastapi import FastAPI, Response
from pydantic import BaseModel

from core import conversation
from core.memory.config import get_memory_settings
from core.orchestrator import Orchestrator
from core.readiness import readiness_report
from features.personality import personality_readiness as _feature_personality_readiness

_orchestrator = Orchestrator()


def _init_memory() -> None:
    """Migrate the (possibly existing) volume, seed prefs, warm the model.

    Migrations must apply before we serve — they're idempotent and advisory-locked
    — so a failure there is fatal (re-raised: the container is correctly unhealthy).
    Seeding and the model warm-up are best-effort: a degraded memory subsystem
    must not stop core from handling voice turns (fail to nothing).
    """
    from core.memory.migrations import apply_migrations

    applied = apply_migrations()
    print(f"jarvis-core: memory migrations -> {applied or '(up to date)'}", flush=True)

    try:
        from core.memory.seed import seed_locked_preferences

        seeded = seed_locked_preferences()
        print(f"jarvis-core: seeded preferences -> {seeded.get('seeded')}", flush=True)
    except Exception as exc:  # non-fatal
        print(f"jarvis-core: preference seeding skipped: {exc}", flush=True)

    try:
        from core.memory import embeddings

        ok, info = embeddings.warm()
        print(f"jarvis-core: embedding model warm -> ok={ok} ({info})", flush=True)
    except Exception as exc:  # non-fatal
        print(f"jarvis-core: embedding model warm skipped: {exc}", flush=True)


def _memory_readiness() -> tuple[bool, bool]:
    """(memory_schema, embedding_model) — guarded, never raises.

    The embedding model is read from the cached (lifespan-warmed) singleton, so
    this does NOT reload it during normal operation.
    """
    schema = False
    model = False
    try:
        from core.memory.migrations import memory_schema_present

        schema = memory_schema_present()
    except Exception:
        pass
    try:
        from core.memory import embeddings

        model, _ = embeddings.warm()
    except Exception:
        pass
    return schema, model


def _personality_readiness() -> tuple[bool, bool, str]:
    """(enabled, loaded, persona_version) — DB-free wrapper, monkeypatchable in tests."""
    return _feature_personality_readiness()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _init_memory()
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
    memory_enabled = get_memory_settings().enabled
    if memory_enabled:
        memory_schema, embedding_model = _memory_readiness()
    else:
        memory_schema, embedding_model = False, False
    memory_ready = not memory_enabled or (memory_schema and embedding_model)
    # Personality gates only its prompt/profile initialization, never the greeting:
    # an enabled persona that cannot build its system prompt makes core not-ready.
    personality_enabled, personality_loaded, persona_version = _personality_readiness()
    personality_ready = not personality_enabled or personality_loaded
    is_ready = report.ready and memory_ready and personality_ready
    if not is_ready:
        response.status_code = 503
    return {
        "status": "ready" if is_ready else "not ready",
        **asdict(report),
        "memory_enabled": memory_enabled,
        "memory_schema": memory_schema,
        "embedding_model": embedding_model,
        "personality_enabled": personality_enabled,
        "personality_loaded": personality_loaded,
        "persona_version": persona_version,
    }


@app.post("/voice/turn")
def voice_turn(req: TurnRequest) -> dict:
    return conversation.handle_turn(
        req.text, req.source, req.correlation_id, req.causation_id
    )
