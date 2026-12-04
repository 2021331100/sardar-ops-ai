-- Owner: Milon. Replay runs, ingested telemetry and SLO config versions (CONTRACTS.md §8).
-- All timestamps are UTC ISO-8601 text. A replay never deletes an earlier run (R6).

CREATE TABLE IF NOT EXISTS scenario_runs (
    id                  TEXT PRIMARY KEY,
    scenario            TEXT NOT NULL,
    title               TEXT NOT NULL DEFAULT '',
    part                TEXT NOT NULL,              -- I | II | variant
    source_file         TEXT NOT NULL,
    seed                INTEGER,
    reading             TEXT NOT NULL,
    window_start        TEXT NOT NULL,
    window_end          TEXT NOT NULL,
    sim_now             TEXT NOT NULL,
    requests_per_second REAL NOT NULL DEFAULT 0,
    context_json        TEXT NOT NULL DEFAULT '{}',
    counts_json         TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL,
    created_by          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_scenario_runs_scenario ON scenario_runs(scenario, created_at);

CREATE TABLE IF NOT EXISTS request_observations (
    run_id         TEXT NOT NULL,
    id             TEXT NOT NULL,
    ts             TEXT NOT NULL,
    route          TEXT NOT NULL,
    service        TEXT NOT NULL,
    outcome        TEXT NOT NULL,
    attempt_number INTEGER NOT NULL,
    is_canary      INTEGER NOT NULL,
    mesh_rejected  INTEGER NOT NULL,
    latency_ms     INTEGER NOT NULL,
    request_key    TEXT,
    PRIMARY KEY (run_id, id)
);
CREATE INDEX IF NOT EXISTS idx_request_observations_run_ts ON request_observations(run_id, ts);

CREATE TABLE IF NOT EXISTS metric_samples (
    run_id       TEXT NOT NULL,
    id           TEXT NOT NULL,
    name         TEXT NOT NULL,
    labels_json  TEXT NOT NULL,
    window_start TEXT NOT NULL,
    window_end   TEXT NOT NULL,
    value        REAL,                              -- NULL = scrape gap, never zero
    PRIMARY KEY (run_id, id)
);
CREATE INDEX IF NOT EXISTS idx_metric_samples_run_name ON metric_samples(run_id, name);

-- 72 h counters: one row per series, values as a JSON array (NULL entries = scrape gaps).
CREATE TABLE IF NOT EXISTS counters_72h (
    run_id       TEXT NOT NULL,
    series_no    INTEGER NOT NULL,
    name         TEXT NOT NULL,
    labels_json  TEXT NOT NULL,
    kind         TEXT NOT NULL,
    start        TEXT NOT NULL,
    step_seconds INTEGER NOT NULL,
    points       INTEGER NOT NULL,
    values_json  TEXT NOT NULL,
    PRIMARY KEY (run_id, series_no)
);
CREATE INDEX IF NOT EXISTS idx_counters_72h_run_name ON counters_72h(run_id, name);

CREATE TABLE IF NOT EXISTS slo_config_versions (
    version     TEXT PRIMARY KEY,
    seq         INTEGER NOT NULL UNIQUE,
    created_at  TEXT NOT NULL,
    actor       TEXT NOT NULL,
    role        TEXT NOT NULL,
    reason      TEXT NOT NULL,
    config_json TEXT NOT NULL
);
