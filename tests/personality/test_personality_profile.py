"""Startup identity profile load — name + address from the active projection.

DB-backed but embedding-free: it inserts active memory_records directly (no
fastembed) and reads them back through load_identity. Each test uses a unique
scope so the active-key uniqueness never collides across runs.
"""

from __future__ import annotations

import uuid

from psycopg.types.json import Jsonb

from core import db
from features.personality.profile import load_identity


def _scope():
    return ("user", f"persona-{uuid.uuid4().hex[:8]}")


def _insert_record(scope, kind, key, value, content, *, status="active"):
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO memory_records
                    (kind, scope_type, scope_id, canonical_key, value, content,
                     source_event_id, status)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING id
                """,
                (kind, scope[0], scope[1], key, Jsonb(value), content, uuid.uuid4(), status),
            )
            rec_id = cur.fetchone()[0]
        conn.commit()
        return str(rec_id)
    finally:
        conn.close()


def test_loads_name_and_address(db_available):
    scope = _scope()
    name_id = _insert_record(
        scope, "fact", "user.name", {"name": "Sir"}, "The user's name is Sir."
    )
    addr_id = _insert_record(
        scope, "preference", "preference.address", {"address": "Sir"},
        "Address the user as Sir.",
    )

    profile = load_identity(scope)
    assert profile.name == "Sir"
    assert profile.address == "Sir"
    assert profile.has_identity is True
    assert profile.name_record_id == name_id
    assert profile.address_record_id == addr_id


def test_missing_identity_is_valid(db_available):
    profile = load_identity(_scope())  # empty scope
    assert profile.name is None
    assert profile.has_identity is False
    assert profile.name_record_id is None
    # Address falls back to the configured default.
    assert profile.address == "Sir"
    assert profile.address_record_id is None


def test_default_address_override(db_available):
    profile = load_identity(_scope(), default_address="Boss")
    assert profile.name is None
    assert profile.address == "Boss"


def test_address_record_overrides_default(db_available):
    scope = _scope()
    _insert_record(
        scope, "preference", "preference.address", {"address": "Captain"},
        "Address the user as Captain.",
    )
    profile = load_identity(scope, default_address="Boss")
    assert profile.address == "Captain"


def test_superseded_name_is_not_loaded(db_available):
    scope = _scope()
    _insert_record(
        scope, "fact", "user.name", {"name": "Old"}, "The user's name is Old.",
        status="superseded",
    )
    profile = load_identity(scope)
    assert profile.name is None  # only active records count
