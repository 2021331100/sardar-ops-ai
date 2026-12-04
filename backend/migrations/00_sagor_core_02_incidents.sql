-- Owner: Sagor. Dedup guard: at most one non-RESOLVED incident per anomaly signature.
-- A concurrent open() of the same signature fails here and retries as "join the open incident".
CREATE UNIQUE INDEX IF NOT EXISTS uq_incidents_open_signature
    ON incidents_view(signature) WHERE status != 'RESOLVED';
CREATE INDEX IF NOT EXISTS idx_events_correlation ON events(correlation_id, seq);
