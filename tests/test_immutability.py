"""DB-level append-only enforcement: UPDATE and DELETE are rejected."""

from __future__ import annotations

import uuid

import psycopg
import pytest

from core.db import connect
from core.event_log import append_event


def _insert_one() -> uuid.UUID:
    return append_event("system.immutable_probe", actor="pytest")


def test_update_is_rejected(db_available):
    event_id = _insert_one()
    conn = connect()
    try:
        with conn.cursor() as cur, pytest.raises(psycopg.errors.RaiseException):
            cur.execute(
                "UPDATE events SET actor = 'tamper' WHERE id = %s", (event_id,)
            )
        conn.rollback()
    finally:
        conn.close()


def test_delete_is_rejected(db_available):
    event_id = _insert_one()
    conn = connect()
    try:
        with conn.cursor() as cur, pytest.raises(psycopg.errors.RaiseException):
            cur.execute("DELETE FROM events WHERE id = %s", (event_id,))
        conn.rollback()
    finally:
        conn.close()


def test_truncate_is_rejected(db_available):
    conn = connect()
    try:
        with conn.cursor() as cur, pytest.raises(psycopg.errors.RaiseException):
            cur.execute("TRUNCATE events")
        conn.rollback()
    finally:
        conn.close()
