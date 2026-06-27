"""Project-wide pytest fixtures (root conftest, applies to all test dirs).

DB-backed tests need a reachable Postgres (provided by jarvis-postgres when run
via ``docker compose run``). If Postgres is unreachable they skip rather than
error, so the pure-Python tests still run anywhere.
"""

from __future__ import annotations

import psycopg
import pytest

from core.db import conninfo


def _postgres_available() -> bool:
    try:
        conn = psycopg.connect(conninfo(), connect_timeout=3)
        conn.close()
        return True
    except Exception:
        return False


@pytest.fixture(scope="session")
def db_available() -> bool:
    if not _postgres_available():
        pytest.skip("Postgres not reachable — run inside Docker compose")
    return True


@pytest.fixture(scope="session", autouse=True)
def _memory_schema_ready() -> None:
    """Apply DB migrations once per session so memory-backed tests have a schema.

    Idempotent and advisory-locked; only the cheap psycopg path is imported, so
    this is safe even in images without the memory deps (it just creates tables in
    the shared Postgres). No-op when Postgres is unreachable.
    """
    if not _postgres_available():
        return
    try:
        from core.memory.migrations import apply_migrations

        apply_migrations()
    except Exception:
        pass

