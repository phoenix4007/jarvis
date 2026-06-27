-- JARVIS memory projections (task 1.6). Applied by core.memory.migrations at
-- startup (advisory-locked, ordered), so it lands on an EXISTING jarvis-postgres
-- volume too — the docker-entrypoint init scripts only run on a fresh volume.
--
-- These are DERIVED tables: the canonical store stays the immutable `events`
-- table (`memory.*` events). Everything here is rebuildable from those events.
-- Every statement is idempotent (IF NOT EXISTS), so a partial apply self-heals.

CREATE EXTENSION IF NOT EXISTS vector;     -- 384-d embeddings live in-row
CREATE EXTENSION IF NOT EXISTS pgcrypto;   -- gen_random_uuid()

-- One row per distinct piece of remembered knowledge. At most one ACTIVE row per
-- (scope, kind, canonical_key); supersession/retraction flip `status` and stamp
-- `valid_until` rather than deleting (the canonical events are never deleted).
CREATE TABLE IF NOT EXISTS memory_records (
    id                UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    kind              TEXT        NOT NULL,   -- fact|preference|goal|summary|procedure
    scope_type        TEXT        NOT NULL,   -- e.g. user, global, project, session
    scope_id          TEXT        NOT NULL,   -- e.g. 'primary'
    canonical_key     TEXT        NOT NULL,   -- e.g. 'user.name'
    subject           TEXT,                   -- e.g. 'user'
    predicate         TEXT,                   -- e.g. 'name'
    value             JSONB       NOT NULL DEFAULT '{}'::jsonb,
    content           TEXT        NOT NULL,   -- normalized NL form (embedded + FTS)
    confidence        DOUBLE PRECISION NOT NULL DEFAULT 0.6,
    importance        DOUBLE PRECISION NOT NULL DEFAULT 0.5,
    status            TEXT        NOT NULL DEFAULT 'active',  -- active|superseded|retracted
    valid_from        TIMESTAMPTZ NOT NULL DEFAULT now(),
    valid_until       TIMESTAMPTZ,
    source_event_id   UUID        NOT NULL,   -- the memory.* event that wrote this
    supersedes_id     UUID,                   -- prior memory_records.id replaced
    source_episode_id UUID,                   -- optional link to memory_episodes
    embedding         vector(384),
    embedding_model   TEXT,
    -- Generated FTS column kept in sync with content automatically.
    fts               tsvector GENERATED ALWAYS AS (to_tsvector('english', coalesce(content, ''))) STORED,
    recall_count      INTEGER     NOT NULL DEFAULT 0,
    last_recalled_at  TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- THE key invariant: one active record per (scope, kind, canonical_key) — note
-- `kind` is part of the key, so fact:user.name and preference:user.name coexist.
CREATE UNIQUE INDEX IF NOT EXISTS memory_records_active_key_uidx
    ON memory_records (scope_type, scope_id, kind, canonical_key)
    WHERE status = 'active';

-- Structured active lookup (exact-key / scope filters).
CREATE INDEX IF NOT EXISTS memory_records_active_lookup_idx
    ON memory_records (scope_type, scope_id, kind, canonical_key)
    WHERE status = 'active';

-- Keyword FTS.
CREATE INDEX IF NOT EXISTS memory_records_fts_idx
    ON memory_records USING GIN (fts);

-- Provenance back to the canonical event.
CREATE INDEX IF NOT EXISTS memory_records_source_event_idx
    ON memory_records (source_event_id);

-- Cosine vector search (HNSW builds fine on an empty/small table; NULLs skipped).
CREATE INDEX IF NOT EXISTS memory_records_embedding_idx
    ON memory_records USING hnsw (embedding vector_cosine_ops);

-- Typed relationships between records (one-hop graph). Does NOT gate recall —
-- supersession is also recorded here as a convenience link.
CREATE TABLE IF NOT EXISTS memory_links (
    id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    from_id    UUID        NOT NULL,
    to_id      UUID        NOT NULL,
    link_type  TEXT        NOT NULL,   -- supersedes|supports|contradicts|summarizes|related_to
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS memory_links_from_idx ON memory_links (from_id);
CREATE INDEX IF NOT EXISTS memory_links_to_idx   ON memory_links (to_id);

-- Explicit feedback signals on a record (confirmation counts as positive).
CREATE TABLE IF NOT EXISTS memory_feedback (
    id                UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    memory_id         UUID        NOT NULL,
    feedback_event_id UUID        NOT NULL,
    kind              TEXT        NOT NULL,   -- confirmed|helpful|harmful
    weight            DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS memory_feedback_memory_idx ON memory_feedback (memory_id);

-- Manually-judged episodes (foundation for procedure memory). Detailed steps
-- live in the event log; quality/outcome are supplied by a human, never an LLM.
CREATE TABLE IF NOT EXISTS memory_episodes (
    id                UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    correlation_id    UUID,
    parent_episode_id UUID,
    workflow_type     TEXT,
    scope_type        TEXT,
    scope_id          TEXT,
    agent_role        TEXT,
    objective         TEXT,
    outcome           TEXT,                   -- manually supplied
    quality           DOUBLE PRECISION,       -- manually supplied
    metadata          JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS memory_episodes_correlation_idx ON memory_episodes (correlation_id);
