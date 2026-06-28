"""Startup identity profile — the always-on, identity-only slice of memory.

Loads exactly two active records for the primary scope: the ``fact/user.name``
and the ``preference/preference.address`` preference. Everything else stays
query-relevant recall (task 1.6); identity is the only memory pinned at boot.

It reads the projection directly (two tiny indexed lookups, no embeddings, no
FTS), so a correction or retraction on a prior turn is reflected the next time
the profile is loaded. Missing identity is valid — a fresh JARVIS simply has no
name yet, and the address falls back to the configured default (``Sir``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from core import db
from core.memory.config import KIND_FACT, KIND_PREFERENCE, get_memory_settings

from .config import DEFAULT_ADDRESS

# Canonical keys for the two identity records.
NAME_KEY = "user.name"
ADDRESS_KEY = "preference.address"

Scope = tuple[str, str]


@dataclass(frozen=True)
class IdentityProfile:
    """The user's name (if known) and the form of address to use."""

    name: Optional[str]
    address: str
    name_record_id: Optional[str]
    address_record_id: Optional[str]

    @property
    def has_identity(self) -> bool:
        return bool(self.name)


def _active_record(conn, scope: Scope, kind: str, key: str) -> Optional[dict]:
    """The single active record for (scope, kind, canonical_key), or None."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, value
            FROM memory_records
            WHERE scope_type=%s AND scope_id=%s AND kind=%s AND canonical_key=%s
              AND status='active'
            LIMIT 1
            """,
            (scope[0], scope[1], kind, key),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return {"id": row[0], "value": row[1] or {}}


def load_identity(
    scope: Optional[Scope] = None, *, default_address: str = DEFAULT_ADDRESS
) -> IdentityProfile:
    """Load the active name + address records for ``scope``.

    Raises only on a real store failure (the caller decides whether that gates
    anything); a simple absence of either record is returned as ``None``/default,
    never an error.
    """
    settings = get_memory_settings()
    scope = scope or (settings.scope_type, settings.scope_id)
    default = (default_address or "").strip() or DEFAULT_ADDRESS

    conn = db.connect()
    try:
        name_row = _active_record(conn, scope, KIND_FACT, NAME_KEY)
        address_row = _active_record(conn, scope, KIND_PREFERENCE, ADDRESS_KEY)
    finally:
        conn.close()

    name = None
    name_record_id = None
    if name_row is not None:
        name = (name_row["value"] or {}).get("name") or None
        name_record_id = str(name_row["id"])

    address = default
    address_record_id = None
    if address_row is not None:
        address = (address_row["value"] or {}).get("address") or default
        address_record_id = str(address_row["id"])

    return IdentityProfile(
        name=name,
        address=address,
        name_record_id=name_record_id,
        address_record_id=address_record_id,
    )
