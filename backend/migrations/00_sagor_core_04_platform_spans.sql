-- Owner: Sagor. The platform's own spans moved from `spans` to `platform_spans` (03 now creates it),
-- because `spans` is Omi's evidence table (CONTRACTS.md section 8). For databases where the old 03 already ran,
-- create the new table here; 20_omi_02 replaces the colliding `spans` table with Omi's schema.
CREATE TABLE IF NOT EXISTS platform_spans (
    ts          TEXT NOT NULL,
    trace_id    TEXT NOT NULL,
    span_id     TEXT NOT NULL,
    parent_id   TEXT,
    name        TEXT NOT NULL,
    ms          REAL NOT NULL,
    status      TEXT NOT NULL,
    process     TEXT NOT NULL,
    attrs_json  TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_platform_spans_ts ON platform_spans(ts);
CREATE INDEX IF NOT EXISTS idx_platform_spans_trace ON platform_spans(trace_id);
