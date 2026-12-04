-- Owner: Sagor. Event store (append-only), outbox, projections and platform tables (CONTRACTS.md §8).
-- All timestamps are UTC ISO-8601 text.

CREATE TABLE IF NOT EXISTS events (
    seq            INTEGER PRIMARY KEY AUTOINCREMENT,
    id             TEXT NOT NULL UNIQUE,
    entity_id      TEXT NOT NULL,
    entity_type    TEXT NOT NULL,
    type           TEXT NOT NULL,
    actor          TEXT NOT NULL,
    role           TEXT NOT NULL,
    ts             TEXT NOT NULL,
    payload_json   TEXT NOT NULL,
    correlation_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_entity ON events(entity_id, seq);
CREATE INDEX IF NOT EXISTS idx_events_type ON events(type);

-- append-only: the database itself refuses UPDATE and DELETE on events
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;

CREATE TABLE IF NOT EXISTS outbox (
    id             TEXT PRIMARY KEY,
    event_id       TEXT,
    topic          TEXT NOT NULL,
    payload_json   TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    lease_owner    TEXT,
    lease_until    TEXT,
    dispatched_at  TEXT,
    attempts       INTEGER NOT NULL DEFAULT 0,
    last_error     TEXT
);
CREATE INDEX IF NOT EXISTS idx_outbox_pending ON outbox(dispatched_at, created_at);

CREATE TABLE IF NOT EXISTS incidents_view (
    id              TEXT PRIMARY KEY,
    run_id          TEXT NOT NULL,
    service         TEXT NOT NULL,
    summary         TEXT NOT NULL,
    signature       TEXT NOT NULL,
    status          TEXT NOT NULL,
    severity        TEXT NOT NULL,
    severity_reason TEXT NOT NULL DEFAULT '',
    autonomy        TEXT NOT NULL,
    budget_consumed REAL,
    opened_at       TEXT NOT NULL,
    closed_at       TEXT,
    recurrence_of   TEXT,
    version         INTEGER NOT NULL,
    doc_json        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_incidents_signature ON incidents_view(signature, status);

CREATE TABLE IF NOT EXISTS counters (
    name  TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS heartbeats (
    component  TEXT PRIMARY KEY,
    instance   TEXT NOT NULL,
    beat_at    TEXT NOT NULL,
    info_json  TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS alerts (
    name          TEXT PRIMARY KEY,
    condition     TEXT NOT NULL,
    window        TEXT NOT NULL,
    recovery      TEXT NOT NULL,
    state         TEXT NOT NULL DEFAULT 'clear',
    value         REAL,
    last_fired_at TEXT,
    last_cleared_at TEXT
);
