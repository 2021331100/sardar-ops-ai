-- Owner: Omi. Evidence records (logs, spans, change events), agent trajectories,
-- operator corrections and calibration runs (CONTRACTS.md §8). Timestamps are UTC ISO-8601 text.

CREATE TABLE IF NOT EXISTS log_lines (
    run_id     TEXT NOT NULL,
    id         TEXT NOT NULL,
    ts         TEXT,
    service    TEXT,
    level      TEXT,
    message    TEXT NOT NULL,
    trace_id   TEXT,
    attrs_json TEXT NOT NULL,
    PRIMARY KEY (run_id, id)
);
CREATE INDEX IF NOT EXISTS idx_log_lines_trace ON log_lines(run_id, trace_id);

CREATE TABLE IF NOT EXISTS spans (
    run_id          TEXT NOT NULL,
    id              TEXT NOT NULL,
    trace_id        TEXT,
    span_id         TEXT NOT NULL,
    parent_span_id  TEXT,
    service         TEXT,
    kind            TEXT NOT NULL,
    status_code     TEXT NOT NULL,
    attributes_json TEXT NOT NULL,
    PRIMARY KEY (run_id, id)
);
CREATE INDEX IF NOT EXISTS idx_spans_trace ON spans(run_id, trace_id);

CREATE TABLE IF NOT EXISTS change_events (
    run_id    TEXT NOT NULL,
    id        TEXT NOT NULL,
    source    TEXT NOT NULL,
    at        TEXT,
    path      TEXT,
    sha       TEXT,
    doc_json  TEXT NOT NULL,
    PRIMARY KEY (run_id, id)
);
CREATE INDEX IF NOT EXISTS idx_change_events_path ON change_events(path, at);

CREATE TABLE IF NOT EXISTS run_sources (
    run_id       TEXT PRIMARY KEY,
    sources_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trajectories (
    incident_id TEXT NOT NULL,
    step        INTEGER NOT NULL,
    doc_json    TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (incident_id, step)
);

CREATE TABLE IF NOT EXISTS corrections (
    id          TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    kind        TEXT NOT NULL,
    actor       TEXT NOT NULL,
    role        TEXT NOT NULL,
    before_json TEXT,
    after_json  TEXT,
    rationale   TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_corrections_incident ON corrections(incident_id);

CREATE TABLE IF NOT EXISTS calibration_runs (
    id           TEXT PRIMARY KEY,
    seed         INTEGER,
    started_at   TEXT NOT NULL,
    results_json TEXT NOT NULL
);
