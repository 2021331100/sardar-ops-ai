"""Fail-closed drill (statement §14C). Owner: Sagor.

Holds the SQLite write lock so the platform cannot record anything. While it runs:
/api/ready -> 200 with read_only true, reads work, every write endpoint answers 503 DEGRADED_READ_ONLY.
Ctrl+C releases the lock and writes work again.

Run: make chaos-db-lock   (optional HOLD=30 seconds)
"""

import sqlite3
import sys
import time

db = sys.argv[1] if len(sys.argv) > 1 else "data/sardar.db"
seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 0
conn = sqlite3.connect(db, isolation_level=None)
conn.execute("BEGIN IMMEDIATE")
print(f"holding the write lock on {db}" + (f" for {seconds:g} s" if seconds else " (Ctrl+C to release)"), flush=True)
try:
    time.sleep(seconds) if seconds else time.sleep(10**9)
except KeyboardInterrupt:
    pass
finally:
    conn.execute("ROLLBACK")
    conn.close()
    print("lock released", flush=True)
