"""JARVIS durable memory (task 1.6) — structured + semantic, one Postgres store.

Canonical memory stays the immutable ``events`` table (``memory.*`` events). The
tables here (``memory_records`` and friends) are **derived projections**: fast,
queryable, rebuildable from the canonical events at any time. A fact and its
embedding commit in the *same transaction* as the ``memory.learned`` event, so
they can never drift (PRD §3 "Durable Memory").

Layout:
- ``config``      — ``MEMORY_*`` settings.
- ``migrations``  — ordered, advisory-locked SQL migration runner.
- ``embeddings``  — local/offline fastembed (BAAI/bge-small-en-v1.5, 384-d, CPU).
- ``sensitive``   — categorical sensitive-data detector (never stores values).
- ``extraction``  — conservative per-turn fact/preference extraction (no LLM).
- ``store``       — versioned writes (learn/confirm/correct/retract) + seeding.
- ``retrieval``   — explainable hybrid recall (structured + FTS + vector, RRF+MMR).
- ``rebuild``     — replay the canonical events back into the projections.
- ``cli``         — recall/list/correct/forget/rebuild/feedback/procedure.
"""
