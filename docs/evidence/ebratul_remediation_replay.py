"""Raw evidence for Ebratul's part (R4, R5, R6, R11, R12, R15): Decide, Remediate, Verify, Autonomy.

Everything goes through the production path: HTTP replay -> outbox -> worker -> all pipeline stages (the real
attribution, no stand-in) -> plan -> safety chain, then the human steps through the HTTP API exactly as the UI
sends them. Each section runs on its own throwaway database, so one section's actions do not spend another's
hourly action budget. Nothing names a record ID, a SHA or a number: incidents are found by their run, actions by
kind. Output: docs/evidence/ebratul-remediation-replay.txt

Run from the repo root:  python docs/evidence/ebratul_remediation_replay.py
(needs the backend installed: pip install -e "backend[dev]", and pset_final/ present)
"""
from __future__ import annotations

import os
import pathlib
import platform
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "src"))
sys.stdout.reconfigure(encoding="utf-8")
os.environ.pop("ANTHROPIC_API_KEY", None)  # reasoning by rules: the decisions that matter do not depend on a model
TMP = tempfile.mkdtemp()
os.environ["SARDAR_DB"] = os.path.join(TMP, "boot.db")

from fastapi.testclient import TestClient
from sardar.adapters.store.migrate import migrate
from sardar.app import config, deps
from sardar.app.main import create_app
from sardar.app.routers.plans import remediation
from sardar.app.worker import BUILTIN_HANDLERS, Worker

AGENT = {"X-Role": "agent", "X-Actor": "auto-agent"}
SRE = {"X-Role": "sre", "X-Actor": "sre-evidence"}
PLATFORM = {"X-Role": "platform", "X-Actor": "platform-evidence"}
REMEDIATION = ["A", "F", "G", "H", "M", "gitops-revert-conflict", "gitops-sync-window", "gitops-flux-slow"]

client: TestClient


def fresh_db(name: str) -> None:
    """A new empty database and an app wired to it (services are cached per database path)."""
    global client
    os.environ["SARDAR_DB"] = os.path.join(TMP, f"{name}.db")
    config.settings.cache_clear()
    migrate(config.settings().db_path)
    client = TestClient(create_app(background=False))


def drain(limit: int = 60) -> int:
    extra, _ = deps.extra_job_handlers()
    worker = Worker(deps.services(), {**BUILTIN_HANDLERS, **extra}, [], owner="evidence", lease_seconds=60)
    for n in range(limit):
        if worker.process_once() is None:
            return n
    raise SystemExit(f"queue did not drain after {limit} jobs")


def replay(scenario: str, seed: int | None = None) -> dict:
    body = {"reading": "corrected", **({"seed": seed} if seed is not None else {})}
    r = client.post(f"/api/scenarios/{scenario}/replay", json=body, headers=SRE)
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    drain()
    found = [i for i in client.get("/api/incidents").json() if i["run_id"] == run_id]
    return found[0] if found else {"id": None, "status": "no incident", "run_id": run_id}


def latest_plan(inc_id: str) -> dict | None:
    plans = client.get(f"/api/incidents/{inc_id}/plans").json()
    return plans[-1] if plans else None


def primary(plan: dict) -> dict:
    return next(a for a in plan["actions"] if a["id"] == plan["primary_action_id"])


def guards(action: dict, verdict: str) -> str:
    return ",".join(d["guard"] for d in action["gate"] if d["verdict"] == verdict) or "-"


def history(inc_id: str, kind: str) -> list[dict]:
    return [e for e in client.get(f"/api/history/{inc_id}").json() if e["type"] == kind]


def status(inc_id: str) -> str:
    return client.get(f"/api/incidents/{inc_id}").json()["status"]


def act(inc_id: str, plan: dict, action: dict, key: str, headers=SRE):
    return client.post(f"/api/incidents/{inc_id}/actions", headers=headers,
                       json={"plan_id": plan["id"], "action_id": action["id"], "idempotency_key": key})


def approve(inc_id: str, action: dict, headers=SRE) -> int:
    return client.post(f"/api/incidents/{inc_id}/approvals", headers=headers,
                       json={"action_id": action["id"], "decision": "approve", "rationale": "evidence run"}).status_code


def latest_verification(inc_id: str) -> tuple[dict, int]:
    item = client.get(f"/api/incidents/{inc_id}/verification").json()[-1]
    return item["verification"], len(item.get("windows") or [])


def verify_now(inc_id: str) -> None:
    drain()
    if status(inc_id) == "VERIFYING":
        client.post(f"/api/incidents/{inc_id}/verification", headers=AGENT)


sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], check=False, capture_output=True, text=True, cwd=ROOT).stdout.strip()
print(f"started {datetime.now(UTC).isoformat(timespec='seconds')} commit {sha} "
      f"python {platform.python_version()} {platform.system()} {platform.release()}")
fresh_db("decide")
svc = remediation().remediation
print(f"remediation mode (config/adapters.yaml ports.remediation): {svc.mode()}; "
      f"max_actions_per_hour={svc.config.max_actions_per_hour}; reasoning: rules")

# ------------------------------------------------------------------ 1. decide: every remediation scenario
print("\n## 1. Decide: plan and safety chain per scenario (live pipeline, real attribution)\n")
print("| seed | scenario | status | attribution | ladder state | primary step | refused by | held by | ms |")
print("|---|---|---|---|---|---|---|---|---|")
decided: dict[str, str] = {}
for seed in (None, 7):
    for s in REMEDIATION:
        t = time.perf_counter()
        inc = replay(s, seed)
        ms = (time.perf_counter() - t) * 1000
        if seed is None:
            decided[s] = inc["id"]
        verdict = (client.get(f"/api/incidents/{inc['id']}/attribution").json() or {}).get("verdict") if inc["id"] else "-"
        plan = latest_plan(inc["id"]) if inc["id"] else None
        if plan:
            p = primary(plan)
            state = (plan.get("ladder") or {}).get("basis", {}).get("state") or "-"
            row = f"{state} | {p['kind']} {p['target']} | {guards(p, 'refuse')} | {guards(p, 'require_approval')}"
        else:
            row = "- | no plan | - | -"
        print(f"| {seed or 'shipped'} | {s} | {inc['status']} | {verdict} | {row} | {ms:.0f} |")

# H stays in this database: the live path ends before planning
h = decided["H"]
att = client.get(f"/api/incidents/{h}/attribution").json() or {}
print(f"\nH on the live path: status={status(h)}, attribution {att.get('verdict')}: {(att.get('narrative') or '')[:180]}; "
      f"history readable: {client.get(f'/api/history/{h}').status_code}")

# ------------------------------------------------------------------ 2. A: held, approved, executed once, verified, closed
print("\n## 2. Scenario A end to end (R5, R6, R12)\n")
fresh_db("a")
inc = replay("A")["id"]
plan = latest_plan(inc)
step = primary(plan)
r = act(inc, plan, step, "evidence-a", headers=AGENT)
print(f"agent executes before approval: {r.status_code} {r.json().get('error')}: {r.json().get('message')}")
print(f"sre approves: {approve(inc, step)}")
r = act(inc, plan, step, "evidence-a")
print(f"sre executes key evidence-a: {r.status_code} outcome={r.json().get('outcome')}")
r = act(inc, plan, step, "evidence-a")
print(f"same key again: {r.status_code} outcome={r.json().get('outcome')}; "
      f"action_executed events={len(history(inc, 'action_executed'))}, "
      f"action_replayed events={len(history(inc, 'action_replayed'))}")
verify_now(inc)
v, windows = latest_verification(inc)
print(f"verification: recovered={v['recovered']} cause_removed={v['cause_removed']} "
      f"symptom_resolved={v['symptom_resolved']} hold windows={windows}")
print(f"  note: {v['note']}")
r = client.post(f"/api/incidents/{inc}/closure", headers=AGENT, json={"recovery_note": "x"})
print(f"agent closes: {r.status_code} {r.json().get('error')}")
r = client.post(f"/api/incidents/{inc}/closure", headers=SRE, json={"recovery_note": "limits restored, SLO met"})
print(f"sre closes: {r.status_code} status={r.json().get('status')}")

inc_f = replay("F")["id"]
r = client.post(f"/api/incidents/{inc_f}/closure", headers=SRE, json={"recovery_note": "looks fine"})
print(f"close F with no verification: {r.status_code} {r.json().get('error')}; "
      f"closure_refused events={len(history(inc_f, 'closure_refused'))}")

# ------------------------------------------------------------------ 3. kill switch, autonomy, action budget (R15)
print("\n## 3. Kill switch, autonomy and the action budget (R15)\n")
fresh_db("kill")
inc_f = replay("F")["id"]
plan_f = latest_plan(inc_f)
step_f = primary(plan_f)
r = client.post("/api/controls/kill-switch", headers=AGENT, json={"on": True, "reason": "agent stops itself"})
print(f"agent turns the kill switch on: {r.status_code} kill_switch={r.json().get('kill_switch')}")
r = client.post("/api/controls/kill-switch", headers=SRE, json={"on": True, "reason": "pressed again"})
toggles = [x for x in r.json()["history"] if x["type"] == "kill_switch_toggled"]
print(f"pressed again while on: {r.status_code}; toggles recorded={len(toggles)}")
print(f"sre approves F's step: {approve(inc_f, step_f)}")
r = act(inc_f, plan_f, step_f, "evidence-f-kill")
print(f"execute the approved step with the switch on: {r.status_code} {r.json().get('error')}")
r = client.post("/api/controls/kill-switch", headers=AGENT, json={"on": False, "reason": "resume"})
print(f"agent turns it off: {r.status_code} {r.json().get('error')}")
r = client.put("/api/controls/autonomy", headers=AGENT, json={"level": "L3", "reason": "model says so"})
print(f"agent raises autonomy to L3: {r.status_code} {r.json().get('error')}")
r = client.post("/api/controls/kill-switch", headers=SRE, json={"on": False, "reason": "drill over"})
print(f"sre turns it off: {r.status_code} kill_switch={r.json().get('kill_switch')}")
r = act(inc_f, plan_f, step_f, "evidence-f-after")
print(f"same approved step after the switch is off: {r.status_code} outcome={r.json().get('outcome')}")

fresh_db("budget")
limit = remediation().remediation.config.max_actions_per_hour
outcomes = []
for s in ("A", "F", "gitops-sync-window", "A", "F"):
    inc = replay(s)["id"]
    plan = latest_plan(inc)
    step = primary(plan)
    approve(inc, step)
    r = act(inc, plan, step, f"evidence-budget-{len(outcomes)}")
    outcomes.append(f"{s}:{r.json().get('outcome') or r.json().get('error')}")
print(f"approved steps executed one after another (limit {limit} per hour, platform-wide): {', '.join(outcomes)}")

# ------------------------------------------------------------------ 4. Git path (R11)
print("\n## 4. Git remediation saga (R11): the operator picks the revert PR\n")
print("| scenario | status before | PR step | merge before approval | after approval | same key | CI checks | "
      "saga steps | live = Git |")
print("|---|---|---|---|---|---|---|---|---|")
for s in ("G", "gitops-revert-conflict", "gitops-flux-slow", "gitops-sync-window"):
    fresh_db(f"git-{s}")
    inc = replay(s)["id"]
    before = status(inc)
    plan = latest_plan(inc)
    pr = next((a for a in plan["actions"] if a["kind"] == "open_revert_pr"), None) if plan else None
    if pr is None:
        print(f"| {s} | {before} | not offered | - | - | - | - | - | - |")
        continue
    if before == "ESCALATED":
        client.post(f"/api/incidents/{inc}/resume", headers=SRE, json={"reason": "fix it in Git"})
    opened = act(inc, plan, pr, "evidence-pr").json()
    early = act(inc, plan, pr, "evidence-merge-early").json().get("error") or "-"
    approve(inc, pr, headers=PLATFORM)
    merged = act(inc, plan, pr, "evidence-merge").json()
    again = act(inc, plan, pr, "evidence-merge").json().get("outcome")
    verify_now(inc)
    sagas = client.get(f"/api/incidents/{inc}/sagas").json()
    if not sagas:
        print(f"| {s} | {before} | {opened.get('outcome') or opened.get('error')} | - | - | - | - | - | - |")
        continue
    saga = sagas[-1]
    checks = ",".join(f"{c['name']}={'ok' if c['ok'] else 'FAIL'}" for c in saga.get("checks", []))
    steps = " ".join(f"{x['name']}:{x['status']}" for x in saga["steps"])
    sync = next((x for x in saga["steps"] if x["name"] == "sync"), {}).get("detail") or {}
    same = (sync.get("live") == sync.get("git")) if sync.get("git") is not None else "-"
    print(f"| {s} | {before} | {opened.get('outcome')} | {early} | {merged.get('outcome')} | {again} | {checks} | "
          f"{steps} | {same} |")

# ------------------------------------------------------------------ 5. metastable M (R12)
print("\n## 5. Metastable M: cause removed, symptom persists (R12)\n")
fresh_db("m")
inc = replay("M")["id"]
plan = latest_plan(inc)
step = primary(plan)
print(f"ladder state={plan['ladder']['basis']['state']}; steps={[a['kind'] for a in plan['actions']]}; "
      f"primary={step['kind']} blast={step['blast_radius']}; held by {guards(step, 'require_approval')}")
print(f"sre approves: {approve(inc, step)}; execute: {act(inc, plan, step, 'evidence-m').json().get('outcome')}")
verify_now(inc)
v, windows = latest_verification(inc)
print(f"verification: recovered={v['recovered']} cause_removed={v['cause_removed']} "
      f"symptom_resolved={v['symptom_resolved']} hold windows={windows}; "
      f"plans proposed={len(history(inc, 'plan_proposed'))}")

print(f"\nfinished {datetime.now(UTC).isoformat(timespec='seconds')}")
