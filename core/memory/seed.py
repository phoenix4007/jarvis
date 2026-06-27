"""Seed Fahad's locked preferences into memory, idempotently.

These mirror the "Fahad's preferences" block in CLAUDE.md — which stays the
canonical source for the build agents. Seeding only *reflects* those into the
runtime memory store so JARVIS respects them at conversation time too. Runtime
memory never edits CLAUDE.md; promotion the other way is a future, explicit step.

Idempotent: a preference already active for its (scope, kind, key) is left
untouched, so re-running on every boot is a no-op (no duplicate ``memory.seeded``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from pgvector.psycopg import register_vector

from core import db
from core.memory import embeddings
from core.memory.config import KIND_PREFERENCE, get_memory_settings
from core.memory.extraction import Upsert
from core.memory.store import _find_active, apply_upsert


@dataclass(frozen=True)
class SeedPreference:
    canonical_key: str
    content: str
    # A verbatim fragment that also appears in CLAUDE.md — lets a test prove the
    # seed stays represented by the contract file.
    claude_md_anchor: str


# Lifted from CLAUDE.md "Fahad's preferences (remembered — respect always)".
SEED_PREFERENCES: tuple[SeedPreference, ...] = (
    SeedPreference(
        canonical_key="preference.code_reuse",
        content=(
            "Reusing open-source code: extract ONLY the specific useful part, adapt it "
            "into our structure, attribute the source in a comment. NEVER clone or vendor "
            "whole repos. Keep the repo clean."
        ),
        claude_md_anchor="extract ONLY the specific useful part",
    ),
    SeedPreference(
        canonical_key="preference.repo_cleanliness",
        content="No mess. Consistent structure and naming beat clever shortcuts.",
        claude_md_anchor="Consistent structure and naming beat clever shortcuts",
    ),
    SeedPreference(
        canonical_key="preference.communication",
        content="Direct, concise communication. No filler, no over-explaining.",
        claude_md_anchor="Direct, concise communication. No filler, no over-explaining",
    ),
)


def seed_locked_preferences(scope: Optional[tuple[str, str]] = None) -> dict:
    """Seed any missing locked preferences. Returns which keys were newly seeded."""
    settings = get_memory_settings()
    scope = scope or (settings.scope_type, settings.scope_id)

    pending = []
    conn = db.connect()
    try:
        for seed in SEED_PREFERENCES:
            if _find_active(conn, scope, KIND_PREFERENCE, seed.canonical_key) is None:
                pending.append(seed)
    finally:
        conn.close()

    if not pending:
        return {"status": "ok", "seeded": []}

    vectors = embeddings.embed_documents([s.content for s in pending])
    seeded: list[str] = []
    conn = db.connect()
    try:
        conn.autocommit = True  # apply_upsert commits per conn.transaction()
        register_vector(conn)
        for seed, vec in zip(pending, vectors):
            up = Upsert(
                kind=KIND_PREFERENCE,
                canonical_key=seed.canonical_key,
                subject="user",
                predicate="preference",
                value={"text": seed.content},
                content=seed.content,
                confidence=1.0,
                importance=0.9,
            )
            apply_upsert(
                conn, up, vec, scope=scope, source="claude_md",
                correlation_id=None, causation_id=None,
                embedding_model=settings.embedding_model,
                learned_event="memory.seeded",
            )
            seeded.append(seed.canonical_key)
    finally:
        conn.close()
    return {"status": "ok", "seeded": seeded}
