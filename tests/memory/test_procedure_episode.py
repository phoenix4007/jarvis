"""Manual episode + procedure foundation: storage only, no chain-of-thought.

No automatic distillation/judging — a human supplies the outcome/quality and
creates the procedure. Procedures link back to their episode but store only a
reusable instruction, never reasoning/steps.
"""

from __future__ import annotations

import uuid

import pytest

pytest.importorskip("fastembed")
pytest.importorskip("pgvector")

from core import db  # noqa: E402
from core.event_log import query_events  # noqa: E402
from core.memory import store  # noqa: E402
from core.memory.config import KIND_PROCEDURE  # noqa: E402


def test_episode_stores_manual_outcome_only(db_available):
    scope = ("user", f"ep-{uuid.uuid4().hex[:8]}")
    episode_id = store.record_episode(
        objective="set up a FastAPI project", workflow_type="project_setup",
        outcome="success", quality=0.9, agent_role="claude_code", scope=scope,
    )
    conn = db.connect()
    try:
        from psycopg.rows import dict_row

        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM memory_episodes WHERE id=%s", (episode_id,))
            row = cur.fetchone()
    finally:
        conn.close()
    assert row["objective"] == "set up a FastAPI project"
    assert row["outcome"] == "success" and float(row["quality"]) == 0.9
    # The episode table carries no free-text "steps"/"reasoning" column — detailed
    # steps stay in the event log, never chain-of-thought here.
    assert "steps" not in row and "reasoning" not in row


def test_procedure_links_episode_without_chain_of_thought(db_available):
    scope = ("user", f"pr-{uuid.uuid4().hex[:8]}")
    episode_id = store.record_episode(objective="deploy the web app", outcome="success",
                                      quality=0.8, scope=scope)
    cid = str(uuid.uuid4())
    out = store.learn_procedure(
        "deploy web app", "Build the image, run compose up -d, then verify /ready.",
        scope=scope, source_episode_id=episode_id, correlation_id=cid,
    )
    assert out["status"] == "learned" and out["canonical_key"].startswith("procedure.")

    # The projection links back to the episode.
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT kind, source_episode_id FROM memory_records WHERE id=%s",
                (out["record_id"],),
            )
            kind, ep = cur.fetchone()
    finally:
        conn.close()
    assert kind == KIND_PROCEDURE and str(ep) == episode_id

    # The canonical event carries only the reusable instruction + provenance.
    events = query_events(event_type="memory.procedure_learned", correlation_id=cid)
    assert events
    payload = events[0]["payload"]
    assert payload["content"] == "Build the image, run compose up -d, then verify /ready."
    assert "steps" not in payload and "reasoning" not in payload and "thoughts" not in payload
