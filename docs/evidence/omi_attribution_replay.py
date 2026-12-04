"""Raw evidence for Omi's part (R2, R9, R10, R14, R15 agent, R16): Correlate, Attribute, Learn, guardrails.

Everything goes through the production path: HTTP replay -> outbox -> worker -> every pipeline stage (Observe raises
the anomaly, Correlate joins the records, Attribute ranks the changes) -> the attribution and evidence APIs, the same
calls the UI makes. Each fixture set runs on its own throwaway database. Nothing names a record ID, a SHA or a
number: incidents are found by their run, and every cited evidence id is opened through the API.
Output: docs/evidence/omi-attribution-replay.txt

Run from the repo root:  python docs/evidence/omi_attribution_replay.py
(needs the backend installed: pip install -e "backend[dev]", and pset_final/ present)
"""
from __future__ import annotations

import os
import pathlib
import platform
import subprocess
import sys
import tempfile
from datetime import UTC, datetime

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "src"))
sys.stdout.reconfigure(encoding="utf-8")
os.environ.pop("ANTHROPIC_API_KEY", None)  # no key: the rules decide, and the model's absence must show
TMP = tempfile.mkdtemp()
os.environ["SARDAR_DB"] = os.path.join(TMP, "boot.db")

from fastapi.testclient import TestClient
from sardar.adapters.store.migrate import migrate
from sardar.app import config, deps
from sardar.app.main import create_app
from sardar.app.worker import BUILTIN_HANDLERS, Worker

SRE = {"X-Role": "sre", "X-Actor": "sre-evidence"}
SCENARIOS = ["A", "B", "E", "H", "I", "J", "K", "L", "M", "N", "P", "Q",
             "http2", "ambient-waypoint", "stats-missing", "outlier-partial", "outlier-full",
             "authorship-ambiguity", "latency-queueing"]
SETS = [None, 7]
OUT: list[str] = []
client: TestClient


def say(line: str = "") -> None:
    print(line)
    OUT.append(line)


def fresh_db(name: str) -> None:
    global client
    os.environ["SARDAR_DB"] = os.path.join(TMP, f"{name}.db")
    config.settings.cache_clear()
    deps._stores.clear()
    migrate(config.settings().db_path)
    client = TestClient(create_app(background=False))


def drain(limit: int = 60) -> None:
    extra, _ = deps.extra_job_handlers()
    worker = Worker(deps.services(), {**BUILTIN_HANDLERS, **extra}, [], owner="evidence", lease_seconds=60)
    for _ in range(limit):
        if worker.process_once() is None:
            return
    raise SystemExit(f"queue did not drain after {limit} jobs")


def replay(scenario: str, seed: int | None) -> list[dict]:
    body = {"reading": "corrected", **({"seed": seed} if seed is not None else {})}
    r = client.post(f"/api/scenarios/{scenario}/replay", json=body, headers=SRE)
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    drain()
    return [i for i in client.get("/api/incidents").json() if i["run_id"] == run_id]


def opened(att: dict, run_id: str) -> tuple[int, int]:
    refs = [e for c in att["candidates"] for e in c["evidence"]] + [e for r in att["ruled_out"] for e in r["evidence"]]
    refs = [e for e in refs if e["kind"] in ("log", "span", "change")]
    ok = sum(client.get(f"/api/evidence/{e['kind']}/{e['id']}", params={"run_id": run_id}).status_code == 200
             for e in refs)
    return ok, len(refs)


def short(text: str, n: int = 150) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 3] + "..."


def section_attribution() -> None:
    say("## 1. Attribution on the production path (R2, R9, R10)")
    say("replay -> worker -> Observe -> Correlate -> Attribute; reasoning by rules (no key); every cited log, span")
    say("and change id opened through GET /api/evidence/{kind}/{id}")
    for seed in SETS:
        fresh_db(f"attr-{seed}")
        say()
        say(f"### fixture set: {'organizer (shipped)' if seed is None else f'regenerated, seed {seed}'}")
        say("scenario | anomaly | status | verdict | mode | cause | ruled out | evidence opened | first reason")
        for sc in SCENARIOS:
            try:
                found = replay(sc, seed)
            except Exception as exc:  # noqa: BLE001  (recorded, never hidden)
                say(f"{sc} | replay failed: {short(exc, 120)}")
                continue
            if not found:
                say(f"{sc} | no incident (Observe found no anomaly)")
                continue
            for inc in found:
                att = client.get(f"/api/incidents/{inc['id']}/attribution").json()
                c = att.get("cause") or {}
                cause = (f"{c['object_ref']} {c['field']} {c['previous']}->{c['current']} ({c['source']})"
                         if c else "-")
                ok, total = opened(att, inc["run_id"])
                reason = (att["missing_evidence"] or att["unknowns"] or [att["narrative"]])[0]
                kind = inc["signature"].split(":", 2)[-1]
                say(f"{sc} | {kind} | {inc['status']} | {att['verdict']} | {att.get('failure_mode') or '-'} | "
                    f"{cause} | {len(att['ruled_out'])} | {ok}/{total} | {short(reason)}")


def section_calibration() -> None:
    say()
    say("## 2. Calibration (R14): labelled fixtures through the attribute stage, Observe first")
    fresh_db("calibration")
    for seed in SETS:
        params = {"seed": seed} if seed is not None else {}
        r = client.post("/api/learn/calibration", headers=SRE, params=params)
        assert r.status_code == 200, r.text
        j = r.json()
        metrics = ", ".join(f"{k} {v['value']} ({v['numerator']}/{v['denominator']})" for k, v in j.items()
                            if isinstance(v, dict) and "value" in v)
        say(f"{j['label']}: {metrics}; skipped {j.get('skipped') or 'none'}")


def section_learning() -> None:
    say()
    say("## 3. A correction changes the next decision (R14)")
    fresh_db("learning")
    first = replay("A", None)[0]
    att = client.get(f"/api/incidents/{first['id']}/attribution").json()
    obj = att["cause"]["object_ref"]
    r = client.post(f"/api/incidents/{first['id']}/attribution", headers=SRE,
                    json={"action": "confirm", "rationale": "evidence run: this object is not the cause here",
                          "rule": {"kind": "exclude_object", "object_ref": obj}})
    say(f"first incident: {att['verdict']}, cause {obj}; review with an exclude_object rule -> HTTP {r.status_code}")
    second = replay("A", None)[0]
    after = client.get(f"/api/incidents/{second['id']}/attribution").json()
    applied = [e for e in client.get(f"/api/history/{second['id']}").json() if e["type"] == "learning_applied"]
    say(f"second incident: {after['verdict']}, cause {(after.get('cause') or {}).get('object_ref', '-')}; "
        f"learning_applied {[e['payload'].get('correction_id') for e in applied]}")
    corr = client.get("/api/learn/corrections").json()
    say(f"/api/learn/corrections: {[(c['id'], [a['incident_id'] for a in c['applied']]) for c in corr]}")


def section_tests() -> None:
    say()
    say("## 4. Guardrails, the bounded agent and the review fixes (R15, R16): automated checks")
    files = ["tests/acceptance/test_R.py", "tests/acceptance/test_Q.py", "tests/acceptance/test_P.py",
             "tests/attribution/test_attribution_review_fixes.py", "tests/attribution/test_anomaly_scope.py",
             "tests/attribution/test_model_reading.py",
             "tests/attribution/test_claude_sdk_wire.py", "tests/attribution/test_live_adapters.py"]
    for f in files:
        p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f],
                           check=False, cwd=ROOT / "backend", capture_output=True, text=True)
        last = [x for x in p.stdout.strip().splitlines() if x.strip()][-1] if p.stdout.strip() else p.stderr[-200:]
        say(f"{f}: {short(last, 120)}")


def section_live() -> None:
    say()
    say("## 5. Live Loki and Tempo unreachable: the breaker serves the evidence store and says so")
    from sardar.adapters.logs.evidence import EvidenceRepo
    from sardar.adapters.logs.loki import LokiLogQuery
    from sardar.adapters.traces.tempo import TempoTraceQuery

    fresh_db("live")
    found = replay("A", None)[0]
    run = found["run_id"]
    repo = EvidenceRepo(config.settings().db_path)
    start, end = datetime(2026, 1, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)
    loki = LokiLogQuery("http://127.0.0.1:9", fallback=repo.logs, timeout=0.5)
    tempo = TempoTraceQuery("http://127.0.0.1:9", fallback=repo.traces, timeout=0.5)
    logs, spans = loki.search(run, start, end), tempo.search(run, start, end)
    say(f"logs: {len(logs)} served; {short(loki.describe_query(run_id=run), 200)}")
    say(f"spans: {len(spans)} served; {short(tempo.describe_query(run_id=run), 200)}")


def main() -> None:
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], check=False, cwd=ROOT,
                            capture_output=True, text=True)
    say("# Omi evidence: Correlate, Attribute, Learn, guardrails")
    say(f"generated {datetime.now(UTC).isoformat(timespec='seconds')} at commit {commit.stdout.strip()}; "
        f"{platform.system()} {platform.release()}; Python {platform.python_version()}")
    say()
    section_attribution()
    section_calibration()
    section_learning()
    section_tests()
    section_live()
    (ROOT / "docs" / "evidence" / "omi-attribution-replay.txt").write_text("\n".join(OUT) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
