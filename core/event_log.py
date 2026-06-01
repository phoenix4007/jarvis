"""Append-only event log — JARVIS's canonical memory (PRD P6).

One lean, immutable ``events`` table. Rows are never updated or deleted
(enforced at the DB level by a trigger; see db/init/001_event_log.sql). The
schema stays freely extensible — immutability constrains written rows, not the
table structure.

Event types follow the ``feature.past_tense`` convention.
"""

from __future__ import annotations

from typing import Any, Optional
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def append_event(
    event_type: str,
    actor: str,
    payload: Optional[dict[str, Any]] = None,
    *,
    correlation_id: Optional[str] = None,
    causation_id: Optional[str] = None,
    occurred_at: Optional[str] = None,
    conn: Optional[psycopg.Connection] = None,
) -> UUID:
    """Append one event and return its id.

    If ``conn`` is supplied the insert joins the caller's transaction (so a fact
    and its embedding can commit atomically); otherwise a connection is opened
    and committed here.
    """
    own = conn is None
    conn = conn or psycopg.connect(_conninfo())
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO events
                    (event_type, actor, payload, correlation_id, causation_id,
                     occurred_at)
                VALUES (%s, %s, %s, %s, %s, COALESCE(%s::timestamptz, now()))
                RETURNING id
                """,
                (
                    event_type,
                    actor,
                    Jsonb(payload or {}),
                    correlation_id,
                    causation_id,
                    occurred_at,
                ),
            )
            event_id = cur.fetchone()[0]
        if own:
            conn.commit()
        return event_id
    finally:
        if own:
            conn.close()


def query_events(
    *,
    event_type: Optional[str] = None,
    correlation_id: Optional[str] = None,
    limit: int = 100,
    conn: Optional[psycopg.Connection] = None,
) -> list[dict[str, Any]]:
    """Read events newest-first, optionally filtered by type / correlation id."""
    own = conn is None
    conn = conn or psycopg.connect(_conninfo())
    try:
        clauses: list[str] = []
        params: list[Any] = []
        if event_type is not None:
            clauses.append("event_type = %s")
            params.append(event_type)
        if correlation_id is not None:
            clauses.append("correlation_id = %s")
            params.append(correlation_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"SELECT * FROM events {where} ORDER BY occurred_at DESC, created_at DESC LIMIT %s",
                params,
            )
            return cur.fetchall()
    finally:
        if own:
            conn.close()


def _conninfo() -> str:
    # Imported lazily so this module has no import-time DB dependency.
    from core.db import conninfo

    return conninfo()
