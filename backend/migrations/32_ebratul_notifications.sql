-- Owner: Ebratul. In-app notifications (Observer over the event history) and the relay's cursor.
-- One notice per event (event_id UNIQUE), so a relay that runs twice never notifies twice.

CREATE TABLE IF NOT EXISTS notifications (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id     TEXT NOT NULL UNIQUE,
    seq          INTEGER,
    incident_id  TEXT,
    type         TEXT NOT NULL,
    level        TEXT NOT NULL,
    title        TEXT NOT NULL,
    body         TEXT NOT NULL,
    actor        TEXT NOT NULL,
    at           TEXT NOT NULL,
    link         TEXT,
    read_at      TEXT,
    read_by      TEXT
);
CREATE INDEX IF NOT EXISTS idx_notifications_unread ON notifications(read_at, id);

CREATE TABLE IF NOT EXISTS notification_cursor (
    name      TEXT PRIMARY KEY,
    last_seq  INTEGER NOT NULL
);
