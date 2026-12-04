"""Raw evidence for Milon's part (R1, R3, R8): replay every fixture through the real
replay -> store -> Collect + Observe -> pipeline runner path on a throwaway database and
print one row per run. Output: docs/evidence/milon-observe-replay.txt

Run from the repo root:  python docs/evidence/milon_observe_replay.py
(needs the backend installed: pip install -e "backend[dev]", and pset_final/ present)
"""
import pathlib

sys_path_src = str(pathlib.Path(__file__).resolve().parents[2] / "backend" / "src")
import os
import platform
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, sys_path_src)
from datetime import UTC, datetime

sys.stdout.reconfigure(encoding="utf-8")
tmp = tempfile.mkdtemp()
os.environ["SARDAR_DB"] = os.path.join(tmp, "evidence.db")
from sardar.adapters.ingest.observe_store import ObserveStore
from sardar.adapters.ingest.replay import ReplayService, build_observe_stages
from sardar.adapters.store.migrate import migrate
from sardar.app import config, deps
from sardar.domain.pipeline import Pipeline
from sardar.domain.types import PipelineContext

config.settings.cache_clear(); migrate(config.settings().db_path)
store = deps.store(); obs = ObserveStore(config.settings().db_path); cmd = deps.incident_command()
rs = ReplayService(obs, store)
sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], check=False, capture_output=True, text=True).stdout.strip()
print(f"started {datetime.now(UTC).isoformat(timespec='seconds')} commit {sha} python {platform.python_version()} {platform.system()} {platform.release()}")
print("| reading | seed | scenario | run | excluded (canary/shed/retry) | user-visible bad / total | burn 5m | firing tiers | kind | severity | ms |")
print("|---|---|---|---|---|---|---|---|---|---|---|")
for seed in (None, 7):
    readings = ("corrected", "part1") if seed is None else ("corrected",)
    for reading in readings:
        for s in "ABCDEFGH":
            t = time.perf_counter()
            run_id = rs.replay(s, seed=seed, reading=reading, actor="evidence", role="sre")["id"]
            run = obs.scenario_run(obs.get_run(run_id))
            ctx = PipelineContext(run=run, incident=None, anomaly=None)
            out = Pipeline(build_observe_stages(obs), cmd).run(ctx)
            ms = (time.perf_counter() - t) * 1000
            sli = ctx.sli
            ex = {e.rule_id: e.removed for e in sli.exclusions} if sli else {}
            tiers = ",".join(str(x.tier) for x in sli.tiers if x.firing) if sli else ""
            inc = store.get_incident(ctx.incident.id) if ctx.incident else None
            print(f"| {reading} | {seed if seed is not None else '-'} | {s} | {run_id} | "
                  f"{ex.get('canary-route',0)}/{ex.get('mesh-local-rate-limit',0)}/{ex.get('retried-attempt',0)} | "
                  f"{sli.bad:,} / {sli.total:,} | {sli.single_window_burn:.1f}x | {tiers or 'none'} | "
                  f"{ctx.anomaly.kind if ctx.anomaly else out.reason} | {inc.severity.value if inc else '-'} | {ms:.0f} |")
print()
print("| file | run | incident | signature | severity | reason | related |")
print("|---|---|---|---|---|---|---|")
for info in rs.scenarios()[0]:
    if info.part == "I":
        continue
    run_id = rs.replay(info.id, seed=None, reading="corrected", actor="evidence", role="sre")["id"]
    run = obs.scenario_run(obs.get_run(run_id))
    ctx = PipelineContext(run=run, incident=None, anomaly=None)
    out = Pipeline(build_observe_stages(obs), cmd).run(ctx)
    inc = store.get_incident(ctx.incident.id) if ctx.incident else None
    rel = ", ".join(f"{r['kind']} {r['severity']}" for r in (ctx.anomaly.detail.get("related", []) if ctx.anomaly else []))
    print(f"| {info.id} | {run_id} | {inc.id if inc else '-'} | {inc.signature.split(':',1)[1] if inc else '-'} | "
          f"{inc.severity.value if inc else '-'} | {(inc.severity_reason if inc else out.reason)[:120]} | {rel or '-'} |")
print(f"finished {datetime.now(UTC).isoformat(timespec='seconds')}")
