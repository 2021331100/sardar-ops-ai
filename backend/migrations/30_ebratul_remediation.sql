-- Owner: Ebratul. Plans, actions, approvals, idempotency keys, simulated cluster, autonomy policy
-- (CONTRACTS.md §8). All timestamps are UTC ISO-8601 text. Incident state lives in Sagor's event store;
-- these tables hold what Decide/Remediate needs between requests and across both API instances.

CREATE TABLE IF NOT EXISTS plans (
    id                TEXT PRIMARY KEY,
    incident_id       TEXT NOT NULL,
    edited_from       TEXT,
    primary_action_id TEXT,
    created_by        TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    doc_json          TEXT NOT NULL,
    snapshot_json     TEXT NOT NULL,
    ladder_json       TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_plans_incident ON plans(incident_id, created_at);

CREATE TABLE IF NOT EXISTS actions (
    id           TEXT PRIMARY KEY,
    plan_id      TEXT NOT NULL REFERENCES plans(id),
    incident_id  TEXT NOT NULL,
    kind         TEXT NOT NULL,
    target       TEXT NOT NULL,
    doc_json     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_actions_plan ON actions(plan_id);

CREATE TABLE IF NOT EXISTS approvals (
    action_id     TEXT PRIMARY KEY,
    incident_id   TEXT NOT NULL,
    plan_id       TEXT NOT NULL,
    args_digest   TEXT NOT NULL,
    state         TEXT NOT NULL,             -- pending | approved | rejected | timed_out
    approver      TEXT NOT NULL DEFAULT '',
    role          TEXT NOT NULL DEFAULT '',
    rationale     TEXT NOT NULL DEFAULT '',
    requested_at  TEXT NOT NULL,
    decided_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_approvals_state ON approvals(state, requested_at);

-- One row per key: the PRIMARY KEY makes two concurrent requests produce one effect.
CREATE TABLE IF NOT EXISTS idempotency_keys (
    key             TEXT PRIMARY KEY,
    action_id       TEXT NOT NULL,
    incident_id     TEXT NOT NULL,
    state           TEXT NOT NULL,           -- claimed | done
    result_json     TEXT,
    first_event_id  TEXT,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_idem_incident ON idempotency_keys(incident_id, created_at);

CREATE TABLE IF NOT EXISTS sim_cluster_state (
    run_id      TEXT NOT NULL,
    object_ref  TEXT NOT NULL,
    field       TEXT NOT NULL,
    value       TEXT,
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (run_id, object_ref, field)
);

-- Every change to the simulated cluster; never deleted (before/after for history and undo).
CREATE TABLE IF NOT EXISTS sim_cluster_history (
    seq              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id           TEXT NOT NULL,
    object_ref       TEXT NOT NULL,
    field            TEXT NOT NULL,
    before           TEXT,
    after            TEXT,
    action_id        TEXT,
    idempotency_key  TEXT,
    at               TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS autonomy_state (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    state_json  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
