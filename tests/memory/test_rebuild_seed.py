"""Rebuild-from-events identity, idempotent seeding (represented by CLAUDE.md),
and an offline embedding smoke test.
"""

from __future__ import annotations

import os
import uuid

import pytest

pytest.importorskip("fastembed")
pytest.importorskip("pgvector")

from core import db  # noqa: E402
from core.memory import embeddings, rebuild, retrieval, store  # noqa: E402
from core.memory.config import KIND_PREFERENCE  # noqa: E402
from core.memory.seed import SEED_PREFERENCES, seed_locked_preferences  # noqa: E402

_CLAUDE_MD = os.path.join(os.path.dirname(__file__), "..", "..", "CLAUDE.md")


def _active(scope, kind, key):
    conn = db.connect()
    try:
        from psycopg.rows import dict_row

        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, value, content, status FROM memory_records "
                "WHERE scope_type=%s AND scope_id=%s AND kind=%s AND canonical_key=%s "
                "AND status='active'",
                (scope[0], scope[1], kind, key),
            )
            return cur.fetchall()
    finally:
        conn.close()


def _status_count(scope, key, status):
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM memory_records WHERE scope_type=%s AND scope_id=%s "
                "AND canonical_key=%s AND status=%s",
                (scope[0], scope[1], key, status),
            )
            return cur.fetchone()[0]
    finally:
        conn.close()


# --- rebuild replays supersession + retraction identically ------------------

def test_rebuild_replays_supersession_and_retraction(db_available):
    scope = ("user", f"t-{uuid.uuid4().hex[:10]}")
    store.learn_from_turn("my name is Fahad", scope=scope, source="test",
                          correlation_id=str(uuid.uuid4()))
    store.learn_from_turn("actually my name is Bilal", scope=scope, source="test",
                          correlation_id=str(uuid.uuid4()))
    store.learn_from_turn("remember that I park in lot B7", scope=scope, source="test",
                          correlation_id=str(uuid.uuid4()))
    store.learn_from_turn("forget that I park in lot B7", scope=scope, source="test",
                          correlation_id=str(uuid.uuid4()))

    # Pre-rebuild truth.
    assert _active(scope, "fact", "user.name")[0]["value"] == {"name": "Bilal"}
    assert _status_count(scope, "user.name", "superseded") == 1

    out = rebuild.rebuild_projections()
    assert out["status"] == "rebuilt"

    # Post-rebuild: identical final state.
    active = _active(scope, "fact", "user.name")
    assert len(active) == 1 and active[0]["value"] == {"name": "Bilal"}
    assert _status_count(scope, "user.name", "superseded") == 1
    # The retracted note is still gone from active recall.
    results = retrieval.recall("where do I park", scope=scope)
    assert all("lot b7" not in r["content"].lower() for r in results)
    # And the corrected name is still recalled semantically.
    name = retrieval.recall("what should I call you", scope=scope)
    assert name and name[0]["canonical_key"] == "user.name"


# --- seeding: idempotent + represented by CLAUDE.md -------------------------

def test_seed_is_idempotent_and_matches_claude_md(db_available):
    scope = ("user", f"seed-{uuid.uuid4().hex[:8]}")
    with open(_CLAUDE_MD, encoding="utf-8") as fh:
        claude_md = fh.read()

    first = seed_locked_preferences(scope=scope)
    assert sorted(first["seeded"]) == sorted(s.canonical_key for s in SEED_PREFERENCES)
    # Re-running seeds nothing new.
    assert seed_locked_preferences(scope=scope)["seeded"] == []

    for seed in SEED_PREFERENCES:
        assert seed.claude_md_anchor in claude_md, f"anchor missing from CLAUDE.md: {seed.canonical_key}"
        rows = _active(scope, KIND_PREFERENCE, seed.canonical_key)
        assert rows and seed.claude_md_anchor in rows[0]["content"]


# --- offline embedding smoke ------------------------------------------------

def test_embedding_offline_smoke(db_available):
    ok, info = embeddings.warm()
    assert ok and "bge-small-en-v1.5" in info

    q = embeddings.embed_query("hello world")
    assert q.shape[-1] == 384
    docs = embeddings.embed_documents(["alpha", "beta"])
    assert len(docs) == 2 and all(d.shape[-1] == 384 for d in docs)
    # Deterministic for identical input.
    again = embeddings.embed_documents(["alpha"])[0]
    assert (again == docs[0]).all()
