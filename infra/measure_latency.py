"""Client-side latency measurement for the platform's own SLO (statement §14B). Owner: Sagor.

Reports exactly what §14B asks for: the measured route, the percentile, the concurrency, the duration and
the method. Run it against nginx (both instances) or one instance:

    backend/.venv/bin/python infra/measure_latency.py --url http://localhost:8080/api/incidents \
        --concurrency 8 --seconds 30

Method: N worker threads, each with its own keep-alive HTTP client, send GET requests back to back for the
given duration; the time of each request is measured on the client with a monotonic clock (connect + server
time + transfer). Non-2xx responses and errors are counted separately and are not part of the percentiles.
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from datetime import UTC, datetime

import httpx


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * p // 100))
    return round(ordered[int(rank) - 1], 2)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", default="http://localhost:8080/api/incidents")
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--seconds", type=float, default=30)
    args = ap.parse_args()

    ok_ms: list[float] = []
    failures: dict[str, int] = {}
    lock = threading.Lock()
    deadline = time.monotonic() + args.seconds

    def run() -> None:
        with httpx.Client(timeout=10) as client:
            while time.monotonic() < deadline:
                start = time.perf_counter()
                try:
                    r = client.get(args.url, headers={"X-Role": "sre", "X-Actor": "latency-probe"})
                    ms = (time.perf_counter() - start) * 1000
                    with lock:
                        if 200 <= r.status_code < 300:
                            ok_ms.append(ms)
                        else:
                            failures[str(r.status_code)] = failures.get(str(r.status_code), 0) + 1
                except httpx.HTTPError as exc:
                    with lock:
                        failures[type(exc).__name__] = failures.get(type(exc).__name__, 0) + 1

    started = datetime.now(UTC)
    threads = [threading.Thread(target=run) for _ in range(args.concurrency)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    total = len(ok_ms) + sum(failures.values())
    print(json.dumps({
        "route": f"GET {args.url}",
        "concurrency": args.concurrency,
        "duration_seconds": args.seconds,
        "started_at": started.isoformat(),
        "method": "client-side wall time per request, monotonic clock, keep-alive client per thread, "
                  "nearest-rank percentiles over 2xx responses",
        "requests": total,
        "throughput_rps": round(total / args.seconds, 1),
        "p50_ms": percentile(ok_ms, 50),
        "p95_ms": percentile(ok_ms, 95),
        "p99_ms": percentile(ok_ms, 99),
        "failures": failures,
        "label": "measured",
    }, indent=2))


if __name__ == "__main__":
    main()
