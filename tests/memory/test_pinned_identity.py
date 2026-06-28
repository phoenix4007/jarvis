"""Identity pinning in ordinary recall (task 1.7).

Active ``user.name`` + ``preference.address`` are pinned into every ordinary
recall — guaranteed ahead of MMR, deduped, within the same single SQL + single
query embedding and the same hard char bound — and corrections/retractions take
effect on the very next turn. ``memory.recalled`` stays metadata-only.

New example names here are deliberately NOT the user's identity name (kept out of
the worktree's identity rename); they're throwaway fixtures for correction tests.
"""

from __future__ import annotations

import uuid

import pytest

pytest.importorskip("fastembed")
pytest.importorskip("pgvector")

from pgvector.psycopg import register_vector  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from core import db  # noqa: E402
from core.event_log import query_events  # noqa: E402
from core.memory import embeddings, retrieval, store  # noqa: E402
from core.memory.config import KIND_FACT, KIND_PREFERENCE, get_memory_settings  # noqa: E402
from core.memory.extraction import Upsert  # noqa: E402
from core.memory.seed import seed_locked_preferences  # noqa: E402


@pytest.fixture
def scope():
    return ("user", f"pin-{uuid.uuid4().hex[:10]}")


def _put(scope, kind, key, content, *, predicate="note", confidence=0.7, importance=0.5):
    up = Upsert(kind=kind, canonical_key=key, subject="user", predicate=predicate,
                value={"text": content}, content=content,
                confidence=confidence, importance=importance)
    vec = embeddings.embed_documents([up.content])[0]
    conn = db.connect()
    try:
        conn.autocommit = True
        register_vector(conn)
        res = store.apply_upsert(conn, up, vec, scope=scope, source="test",
                                 correlation_id=None, causation_id=None, embedding_model="test")
    finally:
        conn.close()
    return res["record_id"]


def _active(scope, kind, key):
    conn = db.connect()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, value, content FROM memory_records WHERE scope_type=%s "
                "AND scope_id=%s AND kind=%s AND canonical_key=%s AND status='active'",
                (scope[0], scope[1], kind, key),
            )
            return cur.fetchall()
    finally:
        conn.close()


def _keys(results):
    return [r["canonical_key"] for r in results]


def _learn(scope, text):
    store.learn_from_turn(text, scope=scope, source="test", correlation_id=str(uuid.uuid4()))


# --- pinning ---------------------------------------------------------------

def test_identity_pinned_even_for_unrelated_query(db_available, scope):
    _learn(scope, "my name is Bilal")
    seed_locked_preferences(scope=scope)  # seeds preference.address (+ other locked prefs)
    for i in range(8):
        _put(scope, KIND_FACT, f"note.{i}", f"Unrelated durable fact number {i} about widgets.")

    # A query that shares nothing with name/address still surfaces both.
    results = retrieval.recall("what is the weather forecast for tomorrow", scope=scope, limit=6)
    keys = _keys(results)
    assert "user.name" in keys
    assert "preference.address" in keys
    assert len(results) <= 6
    pinned = {r["canonical_key"] for r in results if r["is_pinned"]}
    assert pinned == {"user.name", "preference.address"}
    # Identity comes first (name before address).
    assert results[0]["canonical_key"] == "user.name"


def test_pinned_when_only_name_known(db_available, scope):
    _learn(scope, "my name is Bilal")  # no address seeded
    results = retrieval.recall("tell me something", scope=scope, limit=6)
    assert "user.name" in _keys(results)
    assert "preference.address" not in _keys(results)  # absent record is not pinned


# --- corrections / retractions take effect next turn -----------------------

def test_correction_takes_effect_next_turn(db_available, scope):
    _learn(scope, "my name is Sam")
    first = retrieval.recall("anything at all", scope=scope, limit=6)
    name1 = [r for r in first if r["canonical_key"] == "user.name"]
    assert name1 and "Sam" in name1[0]["content"]

    _learn(scope, "actually my name is Max")  # correction on a later turn
    second = retrieval.recall("anything at all", scope=scope, limit=6)
    name2 = [r for r in second if r["canonical_key"] == "user.name"]
    assert name2 and "Max" in name2[0]["content"]
    assert "Sam" not in name2[0]["content"]


def test_retraction_removes_pin_next_turn(db_available, scope):
    _learn(scope, "my name is Riley")
    assert any(r["canonical_key"] == "user.name" for r in retrieval.recall("hello", scope=scope))

    _learn(scope, "forget my name")  # retraction
    after = retrieval.recall("hello", scope=scope)
    assert all(r["canonical_key"] != "user.name" for r in after)


# --- dedupe + bound --------------------------------------------------------

def test_pinned_identity_is_deduped_against_identical_content(db_available, scope):
    _learn(scope, "my name is Max")
    name_content = "The user's name is Max. The user prefers to be called Max."
    _put(scope, KIND_FACT, "note.dup", name_content)  # same content as the name fact

    results = retrieval.recall("what should I call you", scope=scope, limit=6)
    same = [r for r in results if retrieval._norm_content(r["content"])
            == retrieval._norm_content(name_content)]
    assert len(same) == 1  # the pinned name fact; the identical note is deduped


def test_recall_respects_context_bound_with_pins(db_available, scope):
    _learn(scope, "my name is Max")
    seed_locked_preferences(scope=scope)
    for i in range(10):
        _put(scope, KIND_FACT, f"note.{i}",
             f"A fairly long durable fact number {i} about the ongoing project and its parts.")
    results = retrieval.recall("project status", scope=scope, limit=6)
    block = retrieval.render_context(results)
    assert len(block) <= get_memory_settings().context_max_chars


# --- one embedding + one SQL (pinning adds neither) -------------------------

def test_recall_uses_exactly_one_query_embedding(db_available, scope, monkeypatch):
    _learn(scope, "my name is Max")
    seed_locked_preferences(scope=scope)
    calls = []
    real = retrieval.embeddings.embed_query

    def counting(q):
        calls.append(q)
        return real(q)

    monkeypatch.setattr(retrieval.embeddings, "embed_query", counting)
    retrieval.recall("what should I call you", scope=scope)
    assert len(calls) == 1  # pinning reuses the same single query embedding


# --- metadata-only recalled event ------------------------------------------

def test_recalled_event_metadata_only_with_pins(db_available, scope):
    _learn(scope, "my name is Max")
    seed_locked_preferences(scope=scope)
    cid = str(uuid.uuid4())
    context, results = retrieval.recall_for_turn(
        "what should I call you", scope=scope, source="conversation", correlation_id=cid
    )
    assert results and "[MEMORY" in context

    events = query_events(event_type="memory.recalled", correlation_id=cid)
    assert len(events) == 1
    payload = events[0]["payload"]
    assert any(s.get("pinned") for s in payload["selected"])      # pin flag is metadata
    assert all(set(s) >= {"id", "final_score", "matched_by", "pinned"}
               for s in payload["selected"])
    assert "Max" not in str(payload)                              # no bodies/names leak


# --- address seed ----------------------------------------------------------

def test_address_seed_carries_address_value_and_anchor(db_available, scope):
    seed_locked_preferences(scope=scope)
    rows = _active(scope, KIND_PREFERENCE, "preference.address")
    assert rows and rows[0]["value"] == {"address": "Sir"}
    assert 'JARVIS uses "Sir" when addressing the user' in rows[0]["content"]


def test_address_seed_is_idempotent(db_available, scope):
    first = seed_locked_preferences(scope=scope)
    assert "preference.address" in first["seeded"]
    again = seed_locked_preferences(scope=scope)
    assert again["seeded"] == []  # nothing re-seeded
