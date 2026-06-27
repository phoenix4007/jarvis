"""Versioned memory writes: learn / confirm / correct / retract, atomically.

Every write commits the canonical ``memory.*`` event **and** its projection row(s)
in one transaction via ``append_event(conn=conn)`` — so they can never drift, and
a failed projection rolls the event back too. ``conversation.received`` is already
committed separately and is NOT pulled into this transaction (per the task).

Versioning rules (per active scope+kind+canonical_key):
- no active record           -> ``memory.learned`` + new active row
- same value                 -> ``memory.confirmed`` (+ positive feedback), no dup
- different value            -> ``memory.corrected`` (supersede old, insert new, link)
- explicit forget            -> ``memory.retracted`` (exclude from active recall)

Embeddings are generated BEFORE the transaction opens (CPU, offline). Sensitive
turns are refused upstream in ``extract`` and never reach here.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional
from uuid import UUID, uuid4

import numpy as np
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from core import db
from core.event_log import append_event
from core.memory import embeddings
from core.memory.config import (
    KIND_FACT,
    KIND_PROCEDURE,
    STATUS_ACTIVE,
    get_memory_settings,
)
from core.memory.extraction import Forget, Upsert, extract

ACTOR = "jarvis-core"

Scope = tuple[str, str]  # (scope_type, scope_id)


# --- value signatures + projection helpers --------------------------------

def _value_sig(value: Any) -> str:
    """Order-independent, case-insensitive signature for confirm-vs-correct."""
    return json.dumps(value, sort_keys=True, separators=(",", ":")).lower()


def _anchor(text: str) -> Optional[str]:
    words = [w for w in re.findall(r"[A-Za-z]{3,}", text)]
    if not words:
        return None
    return max(words, key=len).lower()


def _find_active(conn, scope: Scope, kind: str, key: str) -> Optional[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT id, kind, canonical_key, value, content
            FROM memory_records
            WHERE scope_type=%s AND scope_id=%s AND kind=%s AND canonical_key=%s
              AND status='active'
            LIMIT 1
            """,
            (scope[0], scope[1], kind, key),
        )
        return cur.fetchone()


def _find_active_by_content(conn, scope: Scope, anchor: str) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT id, kind, canonical_key, value, content
            FROM memory_records
            WHERE scope_type=%s AND scope_id=%s AND status='active'
              AND content ILIKE %s
            """,
            (scope[0], scope[1], f"%{anchor}%"),
        )
        return cur.fetchall()


def _insert_record(
    conn,
    *,
    record_id: UUID,
    kind: str,
    scope: Scope,
    canonical_key: str,
    subject: Optional[str],
    predicate: Optional[str],
    value: Any,
    content: str,
    confidence: float,
    importance: float,
    source_event_id: UUID,
    embedding: Optional[np.ndarray],
    embedding_model: Optional[str],
    supersedes_id: Optional[UUID] = None,
    source_episode_id: Optional[UUID] = None,
    status: str = STATUS_ACTIVE,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO memory_records
                (id, kind, scope_type, scope_id, canonical_key, subject, predicate,
                 value, content, confidence, importance, status, source_event_id,
                 supersedes_id, source_episode_id, embedding, embedding_model)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (
                record_id, kind, scope[0], scope[1], canonical_key, subject, predicate,
                Jsonb(value), content, confidence, importance, status, source_event_id,
                supersedes_id, source_episode_id, embedding, embedding_model,
            ),
        )


def _set_status(conn, record_id: UUID, status: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE memory_records SET status=%s, valid_until=now(), updated_at=now() WHERE id=%s",
            (status, record_id),
        )


def _insert_link(conn, from_id: UUID, to_id: UUID, link_type: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO memory_links (from_id, to_id, link_type) VALUES (%s,%s,%s)",
            (from_id, to_id, link_type),
        )


def _insert_feedback(conn, *, memory_id: UUID, feedback_event_id: UUID, kind: str, weight: float) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO memory_feedback (memory_id, feedback_event_id, kind, weight)
            VALUES (%s,%s,%s,%s)
            """,
            (memory_id, feedback_event_id, kind, weight),
        )


def _record_payload(
    record_id: UUID, up: Upsert, scope: Scope, source: str, supersedes_id: Optional[UUID]
) -> dict:
    """Self-contained payload so a rebuild can reconstruct the row + embedding.

    Content here is always non-sensitive (sensitive turns are refused upstream).
    """
    payload = {
        "record_id": str(record_id),
        "kind": up.kind,
        "scope_type": scope[0],
        "scope_id": scope[1],
        "canonical_key": up.canonical_key,
        "subject": up.subject,
        "predicate": up.predicate,
        "value": up.value,
        "content": up.content,
        "confidence": up.confidence,
        "importance": up.importance,
        "source": source,
    }
    if supersedes_id is not None:
        payload["supersedes_id"] = str(supersedes_id)
    return payload


# --- upsert / forget (the conversation + seed write paths) -----------------

def apply_upsert(
    conn,
    up: Upsert,
    embedding: Optional[np.ndarray],
    *,
    scope: Scope,
    source: str,
    correlation_id: Optional[str],
    causation_id: Optional[str],
    embedding_model: Optional[str],
    learned_event: str = "memory.learned",
) -> dict:
    """Apply one fact/preference, returning a metadata-only result dict.

    ``conn`` MUST be in autocommit mode: each ``conn.transaction()`` block then
    commits the event + projection together as one independent transaction (so a
    failed projection rolls its event back, and a success persists).
    """
    active = _find_active(conn, scope, up.kind, up.canonical_key)

    if active is not None and _value_sig(active["value"]) == _value_sig(up.value):
        with conn.transaction():
            event_id = append_event(
                "memory.confirmed",
                actor=ACTOR,
                payload={
                    "record_id": str(active["id"]),
                    "kind": up.kind,
                    "scope_type": scope[0],
                    "scope_id": scope[1],
                    "canonical_key": up.canonical_key,
                    "source": source,
                },
                correlation_id=correlation_id,
                causation_id=causation_id,
                conn=conn,
            )
            _insert_feedback(
                conn, memory_id=active["id"], feedback_event_id=event_id,
                kind="confirmed", weight=1.0,
            )
        return {"op": "confirmed", "record_id": str(active["id"]),
                "kind": up.kind, "canonical_key": up.canonical_key}

    record_id = uuid4()
    supersedes_id = active["id"] if active is not None else None
    event_type = "memory.corrected" if active is not None else learned_event
    with conn.transaction():
        if supersedes_id is not None:
            _set_status(conn, supersedes_id, "superseded")  # free the active slot first
        event_id = append_event(
            event_type,
            actor=ACTOR,
            payload=_record_payload(record_id, up, scope, source, supersedes_id),
            correlation_id=correlation_id,
            causation_id=causation_id,
            conn=conn,
        )
        _insert_record(
            conn, record_id=record_id, kind=up.kind, scope=scope,
            canonical_key=up.canonical_key, subject=up.subject, predicate=up.predicate,
            value=up.value, content=up.content, confidence=up.confidence,
            importance=up.importance, source_event_id=event_id, embedding=embedding,
            embedding_model=embedding_model, supersedes_id=supersedes_id,
        )
        if supersedes_id is not None:
            _insert_link(conn, record_id, supersedes_id, "supersedes")
    return {"op": event_type.split(".", 1)[1], "record_id": str(record_id),
            "kind": up.kind, "canonical_key": up.canonical_key,
            "supersedes_id": str(supersedes_id) if supersedes_id else None}


def apply_forget(
    conn,
    forget: Forget,
    *,
    scope: Scope,
    source: str,
    correlation_id: Optional[str],
    causation_id: Optional[str],
) -> list[dict]:
    """Retract active records matched by exact key or content anchor."""
    targets: list[dict] = []
    if forget.canonical_key:
        row = _find_active(conn, scope, forget.kind or KIND_FACT, forget.canonical_key)
        if row:
            targets.append(row)
    elif forget.match_text:
        anchor = _anchor(forget.match_text)
        if anchor:
            targets.extend(_find_active_by_content(conn, scope, anchor))

    results: list[dict] = []
    for row in targets:
        with conn.transaction():
            append_event(
                "memory.retracted",
                actor=ACTOR,
                payload={
                    "record_id": str(row["id"]),
                    "kind": row["kind"],
                    "scope_type": scope[0],
                    "scope_id": scope[1],
                    "canonical_key": row["canonical_key"],
                    "source": source,
                },
                correlation_id=correlation_id,
                causation_id=causation_id,
                conn=conn,
            )
            _set_status(conn, row["id"], "retracted")
        results.append({"op": "retracted", "record_id": str(row["id"]),
                        "canonical_key": row["canonical_key"]})
    return results


# --- sensitive + failure events -------------------------------------------

def log_sensitive_rejected(
    category: str, reason: str, *, source: str, char_count: int,
    correlation_id: Optional[str], causation_id: Optional[str],
) -> None:
    """Metadata-only refusal record. NEVER the value, quote, partial, or hash."""
    append_event(
        "memory.sensitive_rejected",
        actor=ACTOR,
        payload={"category": category, "source": source,
                 "char_count": char_count, "reason": reason},
        correlation_id=correlation_id,
        causation_id=causation_id,
    )


def log_learning_failed(
    error: str, *, source: str, correlation_id: Optional[str], causation_id: Optional[str]
) -> None:
    """Learning failure — metadata only (never the turn text)."""
    append_event(
        "memory.learning_failed",
        actor=ACTOR,
        payload={"error": error, "source": source},
        correlation_id=correlation_id,
        causation_id=causation_id,
    )


# --- the conversation-facing entry point ----------------------------------

def learn_from_turn(
    text: str,
    *,
    scope: Optional[Scope] = None,
    source: str = "conversation",
    correlation_id: Optional[str] = None,
    causation_id: Optional[str] = None,
) -> dict:
    """Extract + persist durable memory from one accepted turn.

    Returns a metadata-only summary. A sensitive turn is refused (logged as
    ``memory.sensitive_rejected``). Per-candidate failures are isolated and logged
    as ``memory.learning_failed`` so one bad write never sinks the rest (or the
    conversation).
    """
    settings = get_memory_settings()
    if not settings.enabled:
        return {"status": "disabled"}
    scope = scope or (settings.scope_type, settings.scope_id)

    extraction = extract(text)
    if extraction.is_sensitive:
        log_sensitive_rejected(
            extraction.sensitive.category, extraction.sensitive.reason,
            source=source, char_count=len(text),
            correlation_id=correlation_id, causation_id=causation_id,
        )
        return {"status": "sensitive_rejected", "category": extraction.sensitive.category}
    if extraction.empty:
        return {"status": "noop"}

    # Embeddings BEFORE the DB transaction (CPU, offline).
    contents = [u.content for u in extraction.upserts]
    vectors = embeddings.embed_documents(contents) if contents else []

    results: list[dict] = []
    conn = db.connect()
    try:
        conn.autocommit = True  # each conn.transaction() commits independently
        register_vector(conn)
        for up, vec in zip(extraction.upserts, vectors):
            try:
                results.append(apply_upsert(
                    conn, up, vec, scope=scope, source=source,
                    correlation_id=correlation_id, causation_id=causation_id,
                    embedding_model=settings.embedding_model,
                ))
            except Exception as exc:  # isolate one bad candidate
                log_learning_failed(
                    f"upsert {up.canonical_key}: {exc}", source=source,
                    correlation_id=correlation_id, causation_id=causation_id,
                )
                results.append({"op": "failed", "canonical_key": up.canonical_key})
        for forget in extraction.forgets:
            try:
                results.extend(apply_forget(
                    conn, forget, scope=scope, source=source,
                    correlation_id=correlation_id, causation_id=causation_id,
                ))
            except Exception as exc:
                log_learning_failed(
                    f"forget: {exc}", source=source,
                    correlation_id=correlation_id, causation_id=causation_id,
                )
    finally:
        conn.close()
    return {"status": "learned", "operations": results}


# --- feedback + manual procedure/episode foundation ------------------------

def record_feedback(
    memory_id: str,
    kind: str,
    *,
    weight: float = 1.0,
    source: str = "manual",
    correlation_id: Optional[str] = None,
    causation_id: Optional[str] = None,
) -> dict:
    """Record explicit feedback (helpful|harmful|confirmed) on a record."""
    conn = db.connect()
    try:
        conn.autocommit = True
        with conn.transaction():
            event_id = append_event(
                "memory.feedback_recorded",
                actor=ACTOR,
                payload={"memory_id": memory_id, "kind": kind, "weight": weight, "source": source},
                correlation_id=correlation_id,
                causation_id=causation_id,
                conn=conn,
            )
            _insert_feedback(
                conn, memory_id=UUID(memory_id), feedback_event_id=event_id,
                kind=kind, weight=weight,
            )
    finally:
        conn.close()
    return {"status": "recorded", "memory_id": memory_id, "kind": kind}


def record_episode(
    *,
    objective: str,
    workflow_type: Optional[str] = None,
    outcome: Optional[str] = None,
    quality: Optional[float] = None,
    agent_role: Optional[str] = None,
    scope: Optional[Scope] = None,
    correlation_id: Optional[str] = None,
    parent_episode_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> str:
    """Store one manually-judged episode (outcome/quality supplied by a human).

    Detailed steps live in the event log, never here; no chain-of-thought.
    """
    settings = get_memory_settings()
    scope = scope or (settings.scope_type, settings.scope_id)
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO memory_episodes
                    (correlation_id, parent_episode_id, workflow_type, scope_type,
                     scope_id, agent_role, objective, outcome, quality, metadata)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING id
                """,
                (correlation_id, parent_episode_id, workflow_type, scope[0], scope[1],
                 agent_role, objective, outcome, quality, Jsonb(metadata or {})),
            )
            episode_id = cur.fetchone()[0]
        conn.commit()
        return str(episode_id)
    finally:
        conn.close()


def learn_procedure(
    name: str,
    content: str,
    *,
    scope: Optional[Scope] = None,
    source_episode_id: Optional[str] = None,
    importance: float = 0.7,
    correlation_id: Optional[str] = None,
    causation_id: Optional[str] = None,
) -> dict:
    """Manually create a reusable procedure memory (no auto-distillation).

    A procedure is a normal record (``kind=procedure``) but is excluded from
    ordinary conversation recall — it is retrieved only on explicit request.
    """
    settings = get_memory_settings()
    scope = scope or (settings.scope_type, settings.scope_id)
    from core.memory.extraction import _slug  # local: slug helper, no public surface

    key = f"procedure.{_slug(name)}"
    vec = embeddings.embed_documents([content])[0]
    record_id = uuid4()
    episode_uuid = UUID(source_episode_id) if source_episode_id else None
    conn = db.connect()
    try:
        conn.autocommit = True
        register_vector(conn)
        with conn.transaction():
            event_id = append_event(
                "memory.procedure_learned",
                actor=ACTOR,
                payload={
                    "record_id": str(record_id), "kind": KIND_PROCEDURE,
                    "scope_type": scope[0], "scope_id": scope[1], "canonical_key": key,
                    "subject": "assistant", "predicate": "procedure",
                    "value": {"name": name}, "content": content,
                    "confidence": 0.8, "importance": importance,
                    "source_episode_id": source_episode_id,
                },
                correlation_id=correlation_id,
                causation_id=causation_id,
                conn=conn,
            )
            _insert_record(
                conn, record_id=record_id, kind=KIND_PROCEDURE, scope=scope,
                canonical_key=key, subject="assistant", predicate="procedure",
                value={"name": name}, content=content, confidence=0.8,
                importance=importance, source_event_id=event_id, embedding=vec,
                embedding_model=settings.embedding_model, source_episode_id=episode_uuid,
            )
    finally:
        conn.close()
    return {"status": "learned", "record_id": str(record_id), "canonical_key": key}
