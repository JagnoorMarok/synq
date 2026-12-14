CREATE TABLE IF NOT EXISTS events (
    id BIGSERIAL PRIMARY KEY,
    company_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    operation TEXT NOT NULL CHECK (operation IN ('upsert', 'withdraw')),
    supplier TEXT,
    visibility TEXT CHECK (visibility IN ('operations', 'finance')),
    excerpt TEXT,
    payload_hash TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('applied', 'stale', 'duplicate_revision')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (company_id, event_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_events_canonical_rev
    ON events (company_id, document_id, revision)
    WHERE status IN ('applied', 'stale');

CREATE TABLE IF NOT EXISTS documents (
    company_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    latest_revision INTEGER NOT NULL,
    is_withdrawn BOOLEAN NOT NULL,
    supplier TEXT,
    visibility TEXT,
    excerpt TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, document_id)
);
