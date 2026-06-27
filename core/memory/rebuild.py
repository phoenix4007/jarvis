"""Rebuild the derived memory tables from the canonical ``memory.*`` events.

The event log is ground truth (PRD P6). Projections (``memory_records`` /
``memory_links`` / ``memory_feedback``) can be dropped and reconstructed by
replaying the events in their canonical order, recomputing embeddings with the
pinned model. Supersessions and retractions replay identically, so the rebuilt
state matches the live state exactly.

``memory_episodes`` are manually-curated source rows (not derived from events),
so they are left untouched.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pgvector.psycopg import register_vector

from core import db
from core.memory import embeddings
from core.memory.config import get_memory_settings
from core.memory.store import (
    _insert_feedback,
    _insert_link,
    _insert_record,
    _set_status,
)

# Events that (re)create a record and therefore need an embedding recomputed.
_RECORD_EVENTS = {"memory.learned", "memory.seeded", "memory.corrected", "memory.procedure_learned"}


def _load_memory_events(conn) -> list[dict]:
    from psycopg.rows import dict_row

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT id, event_type, payload FROM events "
            "WHERE event_type LIKE 'memory.%%' "
            "ORDER BY occurred_at ASC, created_at ASC"
        )
        return cur.fetchall()


_RECORD_FIELDS = ("record_id", "kind", "scope_type", "scope_id", "canonical_key", "content")


def _apply(conn, event: dict, emb_by_event: dict[UUID, Any], model: str) -> bool:
    """Project one canonical event. Returns False if skipped (no projection)."""
    etype = event["event_type"]
    p = event["payload"]
    event_id = event["id"]

    # Defensive: a record-creating event with an incomplete payload (e.g. a
    # hand-written/legacy probe event) is skipped rather than crashing the rebuild.
    if etype in _RECORD_EVENTS and not all(p.get(f) is not None for f in _RECORD_FIELDS):
        return False

    if etype in ("memory.learned", "memory.seeded"):
        _insert_record(
            conn, record_id=UUID(p["record_id"]), kind=p["kind"],
            scope=(p["scope_type"], p["scope_id"]), canonical_key=p["canonical_key"],
            subject=p.get("subject"), predicate=p.get("predicate"), value=p.get("value", {}),
            content=p["content"], confidence=p.get("confidence", 0.6),
            importance=p.get("importance", 0.5), source_event_id=event_id,
            embedding=emb_by_event.get(event_id), embedding_model=model,
        )
    elif etype == "memory.corrected":
        supersedes_id = UUID(p["supersedes_id"]) if p.get("supersedes_id") else None
        if supersedes_id is not None:
            _set_status(conn, supersedes_id, "superseded")
        _insert_record(
            conn, record_id=UUID(p["record_id"]), kind=p["kind"],
            scope=(p["scope_type"], p["scope_id"]), canonical_key=p["canonical_key"],
            subject=p.get("subject"), predicate=p.get("predicate"), value=p.get("value", {}),
            content=p["content"], confidence=p.get("confidence", 0.6),
            importance=p.get("importance", 0.5), source_event_id=event_id,
            embedding=emb_by_event.get(event_id), embedding_model=model,
            supersedes_id=supersedes_id,
        )
        if supersedes_id is not None:
            _insert_link(conn, UUID(p["record_id"]), supersedes_id, "supersedes")
    elif etype == "memory.procedure_learned":
        episode = UUID(p["source_episode_id"]) if p.get("source_episode_id") else None
        _insert_record(
            conn, record_id=UUID(p["record_id"]), kind=p["kind"],
            scope=(p["scope_type"], p["scope_id"]), canonical_key=p["canonical_key"],
            subject=p.get("subject"), predicate=p.get("predicate"), value=p.get("value", {}),
            content=p["content"], confidence=p.get("confidence", 0.8),
            importance=p.get("importance", 0.7), source_event_id=event_id,
            embedding=emb_by_event.get(event_id), embedding_model=model,
            source_episode_id=episode,
        )
    elif etype == "memory.retracted":
        if not p.get("record_id"):
            return False
        _set_status(conn, UUID(p["record_id"]), "retracted")
    elif etype == "memory.confirmed":
        if not p.get("record_id"):
            return False
        _insert_feedback(
            conn, memory_id=UUID(p["record_id"]), feedback_event_id=event_id,
            kind="confirmed", weight=1.0,
        )
    elif etype == "memory.feedback_recorded":
        if not p.get("memory_id"):
            return False
        _insert_feedback(
            conn, memory_id=UUID(p["memory_id"]), feedback_event_id=event_id,
            kind=p.get("kind", "helpful"), weight=p.get("weight", 1.0),
        )
    else:
        # recalled / sensitive_rejected / learning_failed / recall_failed: no projection.
        return False
    return True


def rebuild_projections() -> dict:
    """Truncate and replay derived memory tables from canonical events."""
    settings = get_memory_settings()
    conn = db.connect()
    try:
        conn.autocommit = True  # the conn.transaction() below is one atomic rebuild
        register_vector(conn)
        events = _load_memory_events(conn)

        # Recompute embeddings (pinned model) for every record-creating event.
        targets = [(e["id"], e["payload"]["content"]) for e in events
                   if e["event_type"] in _RECORD_EVENTS and e["payload"].get("content")]
        vectors = embeddings.embed_documents([c for _, c in targets]) if targets else []
        emb_by_event = {eid: vec for (eid, _), vec in zip(targets, vectors)}

        replayed = 0
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("TRUNCATE memory_records, memory_links, memory_feedback")
            for event in events:
                if _apply(conn, event, emb_by_event, settings.embedding_model):
                    replayed += 1
        return {"status": "rebuilt", "events_seen": len(events), "events_replayed": replayed}
    finally:
        conn.close()
