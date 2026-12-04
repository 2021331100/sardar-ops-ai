"""Worker process (separate from the API). Owner: Sagor.

H0 version: writes a heartbeat every 5 s so /ready and the dead-man's switch have something to read.
Step 3 adds outbox polling with leases (run_pipeline, resume_pipeline, execute_action, verify) and
approval-timeout checks.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import time
from datetime import UTC, datetime

from sardar.adapters.store.migrate import connect, migrate
from sardar.app.config import settings

HEARTBEAT_SECONDS = 5.0
_running = True


def _stop(*_: object) -> None:
    global _running
    _running = False


def beat(conn, instance: str) -> None:
    conn.execute(
        "INSERT INTO heartbeats(component, instance, beat_at, info_json) VALUES ('worker', ?, ?, ?) "
        "ON CONFLICT(component) DO UPDATE SET instance=excluded.instance, beat_at=excluded.beat_at, "
        "info_json=excluded.info_json",
        (instance, datetime.now(UTC).isoformat(), json.dumps({"pid": os.getpid()})),
    )


def main() -> None:
    s = settings()
    migrate(s.db_path)
    instance = f"worker@{socket.gethostname()}:{os.getpid()}"
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    conn = connect(s.db_path)
    print(f"worker started: {instance} db={s.db_path}")
    try:
        while _running:
            beat(conn, instance)
            time.sleep(HEARTBEAT_SECONDS)
    finally:
        conn.close()
        print("worker stopped")


if __name__ == "__main__":
    main()
