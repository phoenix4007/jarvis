"""Admin: event-backed retirement of a personal name from ACTIVE memory.

A one-off (idempotent) maintenance operation for when the user's name changes
across the whole store — e.g. the rename to "Sir". It walks every ACTIVE
projection row whose content/value still mentions the old name and fixes it
**only through the existing event-backed memory APIs**:

- the PRIMARY ``fact/user.name`` is CORRECTED to ``replacement``
  (``store.learn_from_turn`` -> ``memory.corrected`` + projection), so the live
  identity becomes the new name;
- every OTHER active row that mentions the old name (test scopes, dual
  ``preference/user.name`` rows, stray notes) is RETRACTED
  (``store.apply_forget`` -> ``memory.retracted`` + projection).

The canonical ``events`` table is never updated or deleted — only new corrective
events are appended; superseded/retracted projection rows and the immutable
historical events keep their prior values by design. Idempotent: a second run
finds nothing active and is a no-op.
"""

from __future__ import annotations

from typing import Optional
from uuid import uuid4

from psycopg.rows import dict_row

from core import db
from core.memory.config import KIND_FACT, get_memory_settings
from core.memory.extraction import Forget
from core.memory import store

NAME_KEY = "user.name"


def _active_with_name(conn, needle: str) -> list[dict]:
    """Active projection rows whose content OR value mentions ``needle``."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT scope_type, scope_id, kind, canonical_key
            FROM memory_records
            WHERE status = 'active'
              AND (content ILIKE %(p)s OR value::text ILIKE %(p)s)
            ORDER BY scope_type, scope_id, kind, canonical_key
            """,
            {"p": f"%{needle}%"},
        )
        return cur.fetchall()


def count_active_with_name(needle: str) -> int:
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM memory_records WHERE status='active' "
                "AND (content ILIKE %(p)s OR value::text ILIKE %(p)s)",
                {"p": f"%{needle}%"},
            )
            return cur.fetchone()[0]
    finally:
        conn.close()


def retire_name(
    old: str,
    *,
    replacement: str = "Sir",
    primary_scope: Optional[tuple[str, str]] = None,
) -> dict:
    """Correct the primary identity to ``replacement``; retract every other row.

    Returns a metadata-only summary (scopes/keys + counts + the event types
    appended). Never raises on an empty store — it simply does nothing.
    """
    settings = get_memory_settings()
    primary = primary_scope or (settings.scope_type, settings.scope_id)
    correlation_id = str(uuid4())  # ties this admin pass's corrective events together

    conn = db.connect()
    try:
        rows = _active_with_name(conn, old)
    finally:
        conn.close()

    corrected: list[dict] = []
    retracted: list[dict] = []
    handled: set[tuple] = set()

    # 1) Correct the primary fact/user.name (the one identity we keep) -> Sir.
    for r in rows:
        ident = (r["scope_type"], r["scope_id"], r["kind"], r["canonical_key"])
        if (r["scope_type"], r["scope_id"]) == primary and r["kind"] == KIND_FACT \
                and r["canonical_key"] == NAME_KEY:
            store.learn_from_turn(
                f"my name is {replacement}", scope=primary, source="admin",
                correlation_id=correlation_id,
            )
            corrected.append({"scope": [primary[0], primary[1]], "kind": r["kind"],
                              "canonical_key": r["canonical_key"]})
            handled.add(ident)

    # 2) Retract every remaining active row that still mentions the old name.
    conn = db.connect()
    try:
        conn.autocommit = True  # apply_forget commits per conn.transaction()
        for r in rows:
            ident = (r["scope_type"], r["scope_id"], r["kind"], r["canonical_key"])
            if ident in handled:
                continue
            results = store.apply_forget(
                conn,
                Forget(canonical_key=r["canonical_key"], kind=r["kind"]),
                scope=(r["scope_type"], r["scope_id"]),
                source="admin",
                correlation_id=correlation_id,
                causation_id=None,
            )
            if results:
                retracted.append({"scope": [r["scope_type"], r["scope_id"]],
                                  "kind": r["kind"], "canonical_key": r["canonical_key"]})
                handled.add(ident)
    finally:
        conn.close()

    return {
        "status": "ok",
        "old": old,
        "replacement": replacement,
        "primary_scope": [primary[0], primary[1]],
        "corrected_count": len(corrected),
        "retracted_count": len(retracted),
        "event_types": sorted(
            ({"memory.corrected"} if corrected else set())
            | ({"memory.retracted"} if retracted else set())
        ),
        "correlation_id": correlation_id,
        "corrected": corrected,
        "retracted": retracted,
    }
