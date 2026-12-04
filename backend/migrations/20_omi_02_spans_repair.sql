-- Owner: Omi. Repair for databases migrated before the table-name fix: the old 00_sagor_core_03 created
-- `spans` with the platform-telemetry columns first, so 20_omi_01's CREATE TABLE IF NOT EXISTS was skipped
-- and evidence queries failed ("no such column: id"). Replace it with the evidence schema.
-- On a fresh database this drops the empty table 20_omi_01 just made and recreates it identically.
-- Evidence rows are re-created by replaying a scenario.
DROP TABLE IF EXISTS spans;
CREATE TABLE spans (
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
