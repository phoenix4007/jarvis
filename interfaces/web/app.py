"""jarvis-web FastAPI app.

Two probes per the production health-check standard:
- ``/health`` — liveness: the process is up.
- ``/ready``  — readiness: Postgres is reachable and the ``vector`` extension is
  present. Returns 503 until it can actually serve. The Docker healthcheck
  targets ``/ready`` so "healthy" means "ready", never merely "running".
"""

from __future__ import annotations

from fastapi import FastAPI, Response

from core.db import connect

app = FastAPI(title="JARVIS Web")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/ready")
def ready(response: Response) -> dict:
    try:
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
                vector_present = cur.fetchone() is not None
        finally:
            conn.close()
    except Exception as exc:  # postgres unreachable
        response.status_code = 503
        return {"status": "not ready", "postgres": False, "error": str(exc)}

    if not vector_present:
        response.status_code = 503
        return {"status": "not ready", "postgres": True, "vector_extension": False}

    return {"status": "ready", "postgres": True, "vector_extension": True}
