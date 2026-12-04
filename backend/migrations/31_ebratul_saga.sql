-- Owner: Ebratul. Git-first remediation sagas (R11): one row per open_revert_pr action, the saga
-- state (steps, PR, CI checks, compensations) as JSON. Each step is also a saga_step event.

CREATE TABLE IF NOT EXISTS sagas (
    id           TEXT PRIMARY KEY,
    incident_id  TEXT NOT NULL,
    action_id    TEXT NOT NULL UNIQUE,
    status       TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    doc_json     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sagas_incident ON sagas(incident_id);
