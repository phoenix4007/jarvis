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
