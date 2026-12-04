"""Post-remediation telemetry for the simulated mesh (CONTRACTS §11, owner: Milon).

A fixture holds only the incident window. Verify needs the *next* window, so this adapter
generates it from the live cluster state that Ebratul's simulated cluster reports. Which
behaviour appears is decided by facts, never by the scenario letter:

* faulty fields     - the fields changed by the latest commit before the window
                      (fixture ``config_revisions``)
* recovered         - every faulty field is back off its bad value
* down              - the live value is one the fixture records as already tried and broken
                      (``context.remediation_attempt.applied_value``)
* flapping          - the fix was applied out of band and a self-heal controller owns the
                      object (no active deny sync window): healthy until the controller
                      reverts it, then the fault again (``revert_within_seconds`` or
                      ``interval_seconds``)
* storm             - the cause is gone but retries keep the upstream overloaded: the scenario
                      declares a retry policy and the incident rate reached
                      ``storm_min_error_rate``; it persists until a load-shedding step is active
* unchanged         - none of the above: the fault continues

Output rows carry the RequestObservation fields of CONTRACTS §3. Generation is
deterministic for (run, window index), so a replay produces the same telemetry.
"""
from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sardar.adapters.ingest.fixture_loader import LoadedScenario, to_utc


@dataclass(frozen=True)
class SimSettings:
    baseline_error_rate: float = 0.0007       # statement: steady state 18 / 25,758 = 0.07%
    storm_min_error_rate: float = 0.05
    down_error_rate: float = 1.0


def parse_sim_settings(raw: dict[str, Any] | None) -> SimSettings:
    raw = raw or {}
    return SimSettings(
        baseline_error_rate=float(raw.get("baseline_error_rate", 0.0007)),
        storm_min_error_rate=float(raw.get("storm_min_error_rate", 0.05)),
        down_error_rate=float(raw.get("down_error_rate", 1.0)),
    )


@dataclass(frozen=True)
class ClusterSnapshot:
    """What the simulated cluster reports (Ebratul: Remediation.current / controller_state)."""
    values: dict[tuple[str, str], str | None]          # (object_ref, field) -> live value
    now: datetime                                      # start of the window to generate
    applied_at: datetime | None = None                 # when the platform last changed a faulty field
    applied_out_of_band: bool = True                   # applied to the cluster, not committed to Git
    controller: dict[str, Any] | None = None           # controller_state(object_ref)
    load_shed: bool = False                            # a held load-shedding step is active
    window_index: int = 1                              # 1 = first window after the incident window


@dataclass(frozen=True)
class FaultyField:
    object_ref: str
    field: str
    bad_value: str
    good_value: str | None
    change_id: str


@dataclass(frozen=True)
class SimWindow:
    mode: str                     # recovered | down | flapping | storm | unchanged
    reason: str
    start: datetime
    end: datetime
    error_rate_before: float
    error_rate_after: float
    revert_at: datetime | None
    observations: list[dict[str, Any]] = field(default_factory=list)


def faulty_fields(scenario: LoadedScenario) -> list[FaultyField]:
    revs = [r for r in scenario.config_revisions if r.get("committed_at")]
    before = [r for r in revs if to_utc(r["committed_at"]) <= scenario.window_end]
    if not before:
        return []
    latest = max(to_utc(r["committed_at"]) for r in before)
    return [
        FaultyField(
            object_ref=f"{r['object_kind']}/{r['object_name']}",
            field=str(r["field"]),
            bad_value=str(r["current_value"]),
            good_value=None if r.get("previous_value") is None else str(r["previous_value"]),
            change_id=str(r.get("commit_sha") or r.get("id")),
        )
        for r in before if to_utc(r["committed_at"]) == latest
    ]


def _user_visible(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if not r["is_canary"] and not r["mesh_rejected"] and r["attempt_number"] == 1]


def _rate(rows: list[dict[str, Any]]) -> float:
    return sum(r["outcome"] != "success" for r in rows) / len(rows) if rows else 0.0


def _decide(scenario: LoadedScenario, state: ClusterSnapshot, settings: SimSettings,
            incident_rate: float) -> tuple[str, str, datetime | None]:
    faults = faulty_fields(scenario)
    if not faults:
        return "unchanged", "no configuration change found before the window; nothing to restore", None
    live = {(f.object_ref, f.field): state.values.get((f.object_ref, f.field)) for f in faults}
    # a key the cluster does not hold at all (the ref is spelled differently, say) is unknown, not
    # fixed: its value reads as None, which never equals bad_value. A key held with the value None
    # is a field that was removed, which is a real live value.
    unknown = [f for f in faults if (f.object_ref, f.field) not in state.values]
    if unknown:
        names = ", ".join(f"{f.object_ref} {f.field}" for f in unknown)
        return "unchanged", f"gap: the cluster has no live value for {names}; cannot confirm the cause was removed", None
    still_bad = [f for f in faults if live[(f.object_ref, f.field)] == f.bad_value]
    if still_bad:
        names = ", ".join(f"{f.object_ref} {f.field} = {f.bad_value}" for f in still_bad)
        return "unchanged", f"cause still present: {names}", None

    attempt = scenario.context.get("remediation_attempt") or {}
    tried = attempt.get("applied_value")
    for f in faults:
        if tried is not None and attempt.get("target") == f.object_ref and live[(f.object_ref, f.field)] == str(tried):
            return "down", (f"{f.object_ref} {f.field} = {tried} was already tried at {attempt.get('at')} "
                            f"and recorded as broken: {attempt.get('note', 'no note')}"), None

    ctl = state.controller or {}
    if state.applied_out_of_band and ctl.get("self_heal") and not ctl.get("sync_window_active"):
        after = ctl.get("revert_within_seconds") or ctl.get("interval_seconds")
        if after and state.applied_at is not None:
            revert_at = state.applied_at + timedelta(seconds=float(after))
            return "flapping", (f"fix applied out of band; {ctl.get('name', 'the controller')} self-heals "
                                f"the object and reverts it {after}s after the change"), revert_at

    policy = scenario.context.get("retry_policy") or {}
    storm_possible = int(policy.get("attempts", 1) or 1) > 1 and incident_rate >= settings.storm_min_error_rate
    if storm_possible and not state.load_shed:
        return "storm", (f"cause removed, symptom persists: retries ({policy.get('attempts')} attempts on "
                         f"{policy.get('retry_on', 'errors')}) keep the upstream overloaded; "
                         "no load-shedding step is active"), None
    return "recovered", "every faulty field is off its bad value; no controller or retry storm in the way", None


def simulate_window(scenario: LoadedScenario, run_id: str, state: ClusterSnapshot,
                    settings: SimSettings = SimSettings()) -> SimWindow:
    length = scenario.window_end - scenario.window_start
    start, end = state.now, state.now + length
    visible = _user_visible(scenario.requests)
    incident_rate = _rate(visible)
    mode, reason, revert_at = _decide(scenario, state, settings, incident_rate)
    healthy = settings.baseline_error_rate
    rate_for = {
        "recovered": lambda ts: healthy,
        "down": lambda ts: settings.down_error_rate,
        "unchanged": lambda ts: incident_rate,
        "storm": lambda ts: incident_rate,
        "flapping": lambda ts: healthy if revert_at is None or ts < revert_at else incident_rate,
    }[mode]

    rng = random.Random(f"{run_id}:{state.window_index}")
    seconds = int(length.total_seconds())
    total = len(scenario.requests) or 1
    routes = Counter(r["route"] for r in visible) or Counter({"/": 1})
    route_names, route_weights = list(routes), list(routes.values())
    # Keep the share of canary and shed traffic as it was; those are excluded by rules anyway.
    excluded_share = {
        "canary": sum(r["is_canary"] for r in scenario.requests) / total,
        "shed": sum(r["mesh_rejected"] for r in scenario.requests) / total,
    }
    n = int(scenario.requests_per_second * seconds) or len(visible)
    policy = scenario.context.get("retry_policy") or {}
    retries = max(0, int(policy.get("attempts", 1) or 1)) if mode == "storm" else 0
    service = visible[0]["service"] if visible else "unknown"

    rows: list[dict[str, Any]] = []

    def add(ts: datetime, route: str, outcome: str, attempt: int, canary: bool, shed: bool) -> None:
        rows.append({
            "id": f"SIM-{run_id}-{state.window_index}-{len(rows) + 1:06d}",
            "run_id": run_id, "ts": ts, "route": route, "service": service, "outcome": outcome,
            "attempt_number": attempt, "is_canary": canary, "mesh_rejected": shed,
            "latency_ms": rng.randint(20, 80) if outcome == "success" else rng.randint(1, 10),
        })

    for i in range(n):
        ts = start + timedelta(seconds=i * seconds / n)
        route = rng.choices(route_names, route_weights)[0]
        roll = rng.random()
        if roll < excluded_share["canary"]:
            add(ts, route, "error", 1, True, False)
            continue
        if roll < excluded_share["canary"] + excluded_share["shed"]:
            add(ts, route, "error", 1, False, True)
            continue
        failed = rng.random() < rate_for(ts)
        add(ts, route, "error" if failed else "success", 1, False, False)
        if failed:
            for attempt in range(2, retries + 1):
                add(ts, route, "error", attempt, False, False)

    return SimWindow(mode=mode, reason=reason, start=start, end=end,
                     error_rate_before=incident_rate, error_rate_after=_rate(_user_visible(rows)),
                     revert_at=revert_at, observations=rows)


class SimTelemetry:
    """Adapter Ebratul's verify calls: ``next_window(run, cluster_state)`` (CONTRACTS §11)."""

    def __init__(self, load_scenario, settings: SimSettings = SimSettings()) -> None:
        self._load = load_scenario          # (scenario, reading) -> LoadedScenario
        self._settings = settings
        self.last: SimWindow | None = None

    def next_window(self, run: Any, cluster_state: ClusterSnapshot) -> list[dict[str, Any]]:
        scenario = self._load(run.scenario, run.reading)
        self.last = simulate_window(scenario, run.id, cluster_state, self._settings)
        return self.last.observations
