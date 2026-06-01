-- JARVIS event log — lean, immutable, append-only (CLAUDE.md locked decision).
-- Runs once on first init of the jarvis-postgres data volume.

-- One store for events + structured state + semantic vectors.
CREATE EXTENSION IF NOT EXISTS vector;    -- pgvector: semantic embeddings
CREATE EXTENSION IF NOT EXISTS pgcrypto;  -- gen_random_uuid()

-- The single canonical table. Schema stays freely extensible; immutability
-- constrains already-written rows (no UPDATE/DELETE), never the structure.
CREATE TABLE IF NOT EXISTS events (
    id             UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    event_type     TEXT        NOT NULL,        -- feature.past_tense
    actor          TEXT        NOT NULL,
    payload        JSONB       NOT NULL DEFAULT '{}'::jsonb,
    occurred_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    correlation_id UUID,
    causation_id   UUID,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS events_event_type_idx     ON events (event_type);
CREATE INDEX IF NOT EXISTS events_occurred_at_idx     ON events (occurred_at);
CREATE INDEX IF NOT EXISTS events_correlation_id_idx  ON events (correlation_id);

-- Immutability enforced at the DB level: INSERT is allowed, UPDATE/DELETE/
-- TRUNCATE are rejected. Append-only is a property of the data, not a
-- convention callers must remember.
CREATE OR REPLACE FUNCTION events_reject_mutation()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'events is append-only: % is not permitted', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS events_no_update ON events;
CREATE TRIGGER events_no_update
    BEFORE UPDATE ON events
    FOR EACH ROW EXECUTE FUNCTION events_reject_mutation();

DROP TRIGGER IF EXISTS events_no_delete ON events;
CREATE TRIGGER events_no_delete
    BEFORE DELETE ON events
    FOR EACH ROW EXECUTE FUNCTION events_reject_mutation();

DROP TRIGGER IF EXISTS events_no_truncate ON events;
CREATE TRIGGER events_no_truncate
    BEFORE TRUNCATE ON events
    FOR EACH STATEMENT EXECUTE FUNCTION events_reject_mutation();
