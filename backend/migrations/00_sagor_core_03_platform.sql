-- Owner: Sagor. The platform's own telemetry (R13, statement §14B).
-- api_requests: one row per API request, written in batches by each instance; both instances share it,
-- so request rate, availability and p95 are platform-wide. Rows older than the retention are pruned.
CREATE TABLE IF NOT EXISTS api_requests (
    ts        TEXT NOT NULL,
    instance  TEXT NOT NULL,
    method    TEXT NOT NULL,
    route     TEXT NOT NULL,
    status    INTEGER NOT NULL,
    ms        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_api_requests_ts ON api_requests(ts);
CREATE INDEX IF NOT EXISTS idx_api_requests_route_ts ON api_requests(route, ts);

-- alerts gets the evidence of its last evaluation (what was measured, which incident/action).
ALTER TABLE alerts ADD COLUMN evaluated_at TEXT;
ALTER TABLE alerts ADD COLUMN evidence_json TEXT NOT NULL DEFAULT '{}';

CREATE INDEX IF NOT EXISTS idx_events_type_ts ON events(type, ts);

-- platform_spans: finished OpenTelemetry spans of every process (API instances and worker), pruned like api_requests.
-- The OTLP exporter is used too when a collector is configured; this table is what /platform shows.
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
