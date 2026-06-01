"""Event append/query API + pgvector/pgcrypto extensions present."""

from __future__ import annotations

import uuid

import psycopg
import pytest

from core.db import connect
from core.event_log import append_event, query_events


def test_append_and_query_roundtrip(db_available):
    correlation_id = str(uuid.uuid4())
    event_id = append_event(
        "system.test_recorded",
        actor="pytest",
        payload={"k": "v", "n": 1},
        correlation_id=correlation_id,
    )
    assert isinstance(event_id, uuid.UUID)

    rows = query_events(correlation_id=correlation_id)
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == event_id
    assert row["event_type"] == "system.test_recorded"
    assert row["actor"] == "pytest"
    assert row["payload"] == {"k": "v", "n": 1}
    assert row["occurred_at"] is not None


def test_query_filters_by_event_type(db_available):
    cid = str(uuid.uuid4())
    append_event("system.alpha_happened", actor="pytest", correlation_id=cid)
    append_event("system.beta_happened", actor="pytest", correlation_id=cid)
    alphas = query_events(event_type="system.alpha_happened", correlation_id=cid)
    assert len(alphas) == 1
    assert alphas[0]["event_type"] == "system.alpha_happened"


@pytest.mark.parametrize("extension", ["vector", "pgcrypto"])
def test_extensions_enabled(db_available, extension):
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM pg_extension WHERE extname = %s", (extension,)
            )
            assert cur.fetchone() is not None, f"{extension} extension missing"
    finally:
        conn.close()
