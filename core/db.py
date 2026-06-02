"""Postgres access for JARVIS.

One store for everything (events + structured state + pgvector embeddings).
Short-lived connections keep readiness probes and one-off processes simple;
long-lived services open their own connection per request.
"""

from __future__ import annotations

import psycopg

from core.config import get_settings


def conninfo() -> str:
    return get_settings().database_url


def connect() -> psycopg.Connection:
    """Open a new Postgres connection. Caller owns its lifecycle."""
    return psycopg.connect(conninfo())


def ping(connect_timeout: int = 5) -> bool:
    """True when Postgres answers a trivial ``SELECT 1`` — a cheap readiness probe.

    Opens a short-lived connection (closed by the context manager) and never
    raises, so callers can use it directly as a boolean health signal.
    """
    try:
        with psycopg.connect(conninfo(), connect_timeout=connect_timeout) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        return True
    except Exception:
        return False
