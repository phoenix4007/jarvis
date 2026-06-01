"""Core readiness probe.

Proves jarvis-core is *ready to serve*, not merely alive: Postgres reachable
with the ``vector`` extension present, an event can be appended, and Redis
answers. The append capability is exercised inside a transaction that is rolled
back, so the probe is side-effect free and never pollutes the event log.

Run as ``python -m core.readiness`` — exits 0 when ready, 1 otherwise. Used as
the jarvis-core Docker healthcheck.
"""

from __future__ import annotations

import sys
from dataclasses import asdict, dataclass

import redis

from core.config import get_settings
from core.db import connect


@dataclass
class Readiness:
    postgres: bool
    vector_extension: bool
    can_append_event: bool
    redis: bool

    @property
    def ready(self) -> bool:
        return all(asdict(self).values())


def _check_postgres() -> tuple[bool, bool, bool]:
    """Return (reachable, vector_present, can_append) — append is rolled back."""
    try:
        conn = connect()
    except Exception:
        return False, False, False
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
            vector_present = cur.fetchone() is not None
            cur.execute(
                """
                INSERT INTO events (event_type, actor, payload)
                VALUES ('core.readiness_probed', 'jarvis-core', '{}'::jsonb)
                RETURNING id
                """
            )
            can_append = cur.fetchone() is not None
        conn.rollback()  # side-effect free probe
        return True, vector_present, can_append
    except Exception:
        return False, False, False
    finally:
        conn.close()


def _check_redis() -> bool:
    settings = get_settings()
    try:
        client = redis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            socket_connect_timeout=3,
        )
        return bool(client.ping())
    except Exception:
        return False


def readiness_report() -> Readiness:
    pg_ok, vector_ok, append_ok = _check_postgres()
    return Readiness(
        postgres=pg_ok,
        vector_extension=vector_ok,
        can_append_event=append_ok,
        redis=_check_redis(),
    )


def main() -> int:
    report = readiness_report()
    print(asdict(report), "ready=" + str(report.ready))
    return 0 if report.ready else 1


if __name__ == "__main__":
    sys.exit(main())
