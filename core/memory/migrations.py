"""Tiny ordered SQL migration runner — enough to evolve an existing volume, no
more (this is deliberately not mini-Alembic).

- Migrations are ``db/migrations/*.sql``, applied in filename order, exactly once.
- ``schema_migrations(name, checksum, applied_at)`` records what ran. An applied
  migration whose file later changes is a hard error (edit = make a new file).
- A Postgres **advisory lock** serialises concurrent runners (core + web + a CLI
  could all boot at once), so the set applies once even under a race.
- Each migration's statements are idempotent (``IF NOT EXISTS``), so a partial
  apply self-heals on the next run.

Run standalone with ``python -m core.memory.migrations`` or call
``apply_migrations()`` from the core lifespan before serving.
"""

from __future__ import annotations

import glob
import hashlib
import os
from typing import Optional

import psycopg

# A fixed key in the Postgres advisory-lock space, unique to JARVIS migrations.
_ADVISORY_LOCK_KEY = 0x4A_4D_49_47  # "JMIG"

_MIGRATIONS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "db",
    "migrations",
)


def _migration_paths() -> list[str]:
    return sorted(glob.glob(os.path.join(_MIGRATIONS_DIR, "*.sql")))


def _checksum(sql: str) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def _conninfo() -> str:
    from core.db import conninfo

    return conninfo()


def apply_migrations(conn: Optional[psycopg.Connection] = None) -> list[str]:
    """Apply any pending migrations and return the names newly applied.

    Idempotent: a second call with everything applied returns ``[]`` and makes no
    changes. Each migration commits together with its ``schema_migrations`` row.
    The session advisory lock (held across all migrations, released in ``finally``)
    serialises concurrent runners. Commits are explicit, so the runner does not
    touch the connection's autocommit mode — safe with a borrowed connection.
    """
    own = conn is None
    conn = conn or psycopg.connect(_conninfo())
    applied: list[str] = []
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    name       TEXT PRIMARY KEY,
                    checksum   TEXT NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            conn.commit()
            cur.execute("SELECT pg_advisory_lock(%s)", (_ADVISORY_LOCK_KEY,))  # session-level
            conn.commit()
            try:
                cur.execute("SELECT name, checksum FROM schema_migrations")
                done = {name: checksum for name, checksum in cur.fetchall()}
                conn.commit()
                for path in _migration_paths():
                    name = os.path.basename(path)
                    with open(path, "r", encoding="utf-8") as fh:
                        sql = fh.read()
                    checksum = _checksum(sql)
                    if name in done:
                        if done[name] != checksum:
                            raise RuntimeError(
                                f"migration {name} changed after it was applied "
                                f"(checksum mismatch) — add a new migration, never edit one"
                            )
                        continue
                    cur.execute(sql)  # multi-statement, no params -> simple protocol
                    cur.execute(
                        "INSERT INTO schema_migrations (name, checksum) VALUES (%s, %s)",
                        (name, checksum),
                    )
                    conn.commit()  # migration + its record commit together
                    applied.append(name)
            finally:
                conn.rollback()  # clear any partial/aborted txn before unlocking
                cur.execute("SELECT pg_advisory_unlock(%s)", (_ADVISORY_LOCK_KEY,))
                conn.commit()
        return applied
    finally:
        if own:
            conn.close()


def memory_schema_present(conn: Optional[psycopg.Connection] = None) -> bool:
    """Cheap check that the memory projection exists (for readiness, no model load)."""
    own = conn is None
    conn = conn or psycopg.connect(_conninfo())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.memory_records')")
            return cur.fetchone()[0] is not None
    except Exception:
        return False
    finally:
        if own:
            conn.close()


def main() -> int:
    applied = apply_migrations()
    print(f"migrations applied: {applied or '(none — already up to date)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
