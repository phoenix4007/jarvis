"""Ordered migration runner: fresh + existing-volume, idempotent, advisory-locked.

Only psycopg is needed (no pgvector/fastembed), so this runs in every image. The
*existing-volume* path is the shared Postgres (the runner already ran there); the
*fresh-volume* path is proven against a throwaway database created here.
"""

from __future__ import annotations

import uuid

import psycopg
import pytest

from core.db import conninfo, connect
from core.event_log import append_event
from core.memory import migrations


def test_existing_volume_has_memory_schema(db_available):
    # The autouse session fixture applied migrations to the shared volume.
    assert migrations.memory_schema_present() is True


def test_apply_is_idempotent_and_releases_the_lock(db_available):
    first = migrations.apply_migrations()
    assert isinstance(first, list)
    second = migrations.apply_migrations()
    assert second == []  # nothing new the second time

    # The advisory lock must have been released — a fresh session can take it.
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s)", (migrations._ADVISORY_LOCK_KEY,))
            got = cur.fetchone()[0]
            assert got is True, "advisory lock was not released by the runner"
            cur.execute("SELECT pg_advisory_unlock(%s)", (migrations._ADVISORY_LOCK_KEY,))
    finally:
        conn.close()


def test_migration_is_recorded_with_checksum(db_available):
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT checksum FROM schema_migrations WHERE name = %s", ("0002_memory.sql",)
            )
            row = cur.fetchone()
        assert row is not None and len(row[0]) == 64  # sha256 hex
    finally:
        conn.close()


def test_fresh_volume_apply_then_idempotent_then_checksum_guard(db_available):
    """Fresh DB: first apply runs the migration, re-apply is a no-op, and editing
    an applied migration's checksum is rejected."""
    admin = psycopg.connect(conninfo(), autocommit=True)
    dbname = f"jarvis_migtest_{uuid.uuid4().hex[:8]}"
    try:
        admin.execute(f'CREATE DATABASE "{dbname}"')
        fresh = psycopg.connect(conninfo(), dbname=dbname)
        try:
            applied = migrations.apply_migrations(conn=fresh)
            assert "0002_memory.sql" in applied
            assert migrations.memory_schema_present(conn=fresh) is True
            assert migrations.apply_migrations(conn=fresh) == []  # idempotent

            # Tamper with the recorded checksum -> next apply must refuse.
            fresh.execute(
                "UPDATE schema_migrations SET checksum = 'tampered' WHERE name = %s",
                ("0002_memory.sql",),
            )
            fresh.commit()
            with pytest.raises(RuntimeError, match="changed after it was applied"):
                migrations.apply_migrations(conn=fresh)
        finally:
            fresh.close()
    finally:
        admin.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')
        admin.close()


def test_memory_event_is_still_immutable(db_available):
    """The events table stays append-only for memory.* rows too."""
    event_id = append_event(
        "memory.recalled", actor="pytest", payload={"count": 0, "selected": []}
    )
    conn = connect()
    try:
        with conn.cursor() as cur, pytest.raises(psycopg.errors.RaiseException):
            cur.execute("UPDATE events SET actor = 'tamper' WHERE id = %s", (event_id,))
        conn.rollback()
        with conn.cursor() as cur, pytest.raises(psycopg.errors.RaiseException):
            cur.execute("DELETE FROM events WHERE id = %s", (event_id,))
        conn.rollback()
    finally:
        conn.close()
