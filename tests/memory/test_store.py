"""Versioned writes: learn / confirm / correct / retract, atomicity, sensitivity.

DB + the local embedding model are required, so this is skipped where the memory
deps aren't installed. Each test uses a unique scope so the shared store stays
isolated between tests.
"""

from __future__ import annotations

import uuid

import pytest

pytest.importorskip("fastembed")
pytest.importorskip("pgvector")

from pgvector.psycopg import register_vector  # noqa: E402

from core import db  # noqa: E402
from core.event_log import query_events  # noqa: E402
from core.memory import embeddings, store  # noqa: E402
from core.memory.extraction import Upsert  # noqa: E402


@pytest.fixture
def scope():
    return ("user", f"t-{uuid.uuid4().hex[:10]}")


def _active(scope, kind, key):
    conn = db.connect()
    try:
        from psycopg.rows import dict_row

        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, value, content, status, supersedes_id FROM memory_records "
                "WHERE scope_type=%s AND scope_id=%s AND kind=%s AND canonical_key=%s "
                "AND status='active'",
                (scope[0], scope[1], kind, key),
            )
            return cur.fetchall()
    finally:
        conn.close()


def _count(scope, **filters):
    clauses = ["scope_type=%s", "scope_id=%s"]
    params = [scope[0], scope[1]]
    for k, v in filters.items():
        clauses.append(f"{k}=%s")
        params.append(v)
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT count(*) FROM memory_records WHERE {' AND '.join(clauses)}", params
            )
            return cur.fetchone()[0]
    finally:
        conn.close()


def _learn(text, scope, cid):
    return store.learn_from_turn(text, scope=scope, source="test", correlation_id=cid)


# --- learn / confirm / correct / retract ------------------------------------

def test_learn_creates_active_record_and_event(db_available, scope):
    cid = str(uuid.uuid4())
    out = _learn("my name is Fahad", scope, cid)
    assert out["status"] == "learned" and out["operations"][0]["op"] == "learned"

    rows = _active(scope, "fact", "user.name")
    assert len(rows) == 1 and rows[0]["value"] == {"name": "Fahad"}
    assert query_events(event_type="memory.learned", correlation_id=cid)


def test_same_value_confirms_without_duplicate(db_available, scope):
    _learn("my name is Fahad", scope, str(uuid.uuid4()))
    cid = str(uuid.uuid4())
    out = _learn("my name is Fahad", scope, cid)
    assert out["operations"][0]["op"] == "confirmed"
    assert len(_active(scope, "fact", "user.name")) == 1          # no duplicate
    assert query_events(event_type="memory.confirmed", correlation_id=cid)
    assert not query_events(event_type="memory.learned", correlation_id=cid)


def test_different_value_corrects_and_supersedes(db_available, scope):
    _learn("my name is Fahad", scope, str(uuid.uuid4()))
    old = _active(scope, "fact", "user.name")[0]
    cid = str(uuid.uuid4())
    out = _learn("actually my name is Bilal", scope, cid)
    assert out["operations"][0]["op"] == "corrected"

    active = _active(scope, "fact", "user.name")
    assert len(active) == 1 and active[0]["value"] == {"name": "Bilal"}
    assert active[0]["supersedes_id"] == old["id"]
    assert query_events(event_type="memory.corrected", correlation_id=cid)
    # exactly one active for the key; the old row is now superseded
    assert _count(scope, kind="fact", canonical_key="user.name", status="superseded") == 1
    # supersedes link recorded
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM memory_links WHERE from_id=%s AND to_id=%s "
                "AND link_type='supersedes'",
                (active[0]["id"], old["id"]),
            )
            assert cur.fetchone()[0] == 1
    finally:
        conn.close()


def test_forget_retracts_and_excludes_from_active(db_available, scope):
    _learn("my name is Fahad", scope, str(uuid.uuid4()))
    cid = str(uuid.uuid4())
    _learn("forget my name", scope, cid)
    assert _active(scope, "fact", "user.name") == []
    assert query_events(event_type="memory.retracted", correlation_id=cid)


def test_unique_active_index_allows_fact_and_preference_same_key(db_available, scope):
    # The partial unique index keys on (scope, KIND, canonical_key) — so
    # fact:user.name and preference:user.name can both be active at once.
    for kind, value, content in [
        ("fact", {"name": "Fahad"}, "The user's name is Fahad."),
        ("preference", {"text": "go by Fahad"}, "The user prefers to be addressed as Fahad."),
    ]:
        up = Upsert(kind=kind, canonical_key="user.name", subject="user",
                    predicate="name", value=value, content=content,
                    confidence=0.9, importance=0.8)
        vec = embeddings.embed_documents([up.content])[0]
        conn = db.connect()
        try:
            conn.autocommit = True
            register_vector(conn)
            store.apply_upsert(conn, up, vec, scope=scope, source="test",
                               correlation_id=None, causation_id=None, embedding_model="test")
        finally:
            conn.close()
    assert len(_active(scope, "fact", "user.name")) == 1
    assert len(_active(scope, "preference", "user.name")) == 1


# --- atomicity: a failed projection rolls the event back too -----------------

def test_failed_projection_rolls_back_event(db_available, scope, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("forced insert failure")

    monkeypatch.setattr(store, "_insert_record", boom)
    cid = str(uuid.uuid4())
    _learn("my name is Fahad", scope, cid)

    # The memory.learned event must NOT persist (rolled back with the projection).
    assert query_events(event_type="memory.learned", correlation_id=cid) == []
    assert _active(scope, "fact", "user.name") == []
    # ...and the failure is recorded (metadata only).
    failed = query_events(event_type="memory.learning_failed", correlation_id=cid)
    assert failed and "my name is Fahad" not in str(failed[0]["payload"])


# --- sensitive turns never reach a record / embedding / event payload --------

def test_sensitive_turn_is_refused_metadata_only(db_available, scope):
    secret = "hunterValue99"
    cid = str(uuid.uuid4())
    out = store.learn_from_turn(
        f"remember my password is {secret}", scope=scope, source="wake", correlation_id=cid
    )
    assert out["status"] == "sensitive_rejected" and out["category"] == "credential"

    rej = query_events(event_type="memory.sensitive_rejected", correlation_id=cid)
    assert len(rej) == 1
    payload = rej[0]["payload"]
    assert set(payload) == {"category", "source", "char_count", "reason"}
    assert payload["category"] == "credential" and payload["source"] == "wake"
    assert secret not in str(payload)
    # Nothing was learned, nothing embedded into a record.
    assert _count(scope) == 0
    assert query_events(event_type="memory.learned", correlation_id=cid) == []


def test_scope_isolation(db_available, scope):
    other = ("user", f"t-{uuid.uuid4().hex[:10]}")
    _learn("my name is Fahad", scope, str(uuid.uuid4()))
    assert _active(scope, "fact", "user.name")
    assert _active(other, "fact", "user.name") == []
