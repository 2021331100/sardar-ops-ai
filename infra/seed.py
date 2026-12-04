"""Seed demo data: replay every scenario through the running API. Owner: Sagor.

Each replay stores the run and queues `run_pipeline`; the worker then runs the eight stages and opens an
incident only where Observe finds an anomaly. Nothing is hard-coded per scenario: the list comes from
GET /api/scenarios, and --seed regenerates the fixtures with another seed first (judges' check).

    backend/.venv/bin/python infra/seed.py [--api http://localhost:8080/api] [--seed 7] [--only A,B,C]
"""

from __future__ import annotations

import argparse
import sys

import httpx


def main() -> None:
    ap = argparse.ArgumentParser(description="Replay every scenario through the API")
    ap.add_argument("--api", default="http://localhost:8080/api")
    ap.add_argument("--seed", type=int, default=None, help="regenerate fixtures with this seed first")
    ap.add_argument("--only", default="", help="comma-separated scenario ids (default: all)")
    args = ap.parse_args()

    headers = {"X-Role": "sre", "X-Actor": "seed-script"}
    with httpx.Client(base_url=args.api, headers=headers, timeout=120) as client:
        try:
            scenarios = client.get("/scenarios").raise_for_status().json()
        except httpx.HTTPError as exc:
            sys.exit(f"API not reachable at {args.api} ({exc}). Start it first: make up")
        wanted = {s.strip() for s in args.only.split(",") if s.strip()}
        body = {"seed": args.seed} if args.seed is not None else None
        failed = 0
        for s in scenarios:
            if wanted and s["id"] not in wanted:
                continue
            r = client.post(f"/scenarios/{s['id']}/replay", json=body)
            if r.status_code == 201:
                print(f"{s['id']:>2}  {s['title'][:48]:<48}  run {r.json()['id']}")
            else:
                failed += 1
                print(f"{s['id']:>2}  {s['title'][:48]:<48}  FAILED {r.status_code}: {r.text[:200]}")
    print("queued; the worker processes the runs (watch /incidents and /platform)")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
