"""SLO API (CONTRACTS §9). Owner: Milon.

GET /services, GET /slo, GET /slo/config, PUT /slo/config, GET /slo/{service}/report?run_id,
GET /slo/export?format=openslo|prometheus, GET /incidents/{id}/impact.

Every number is computed from stored observations with the active configuration; a config
change saves a new version and recomputes open incidents from the same stored data, never
by re-ingesting.
"""
from __future__ import annotations

import copy
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from sardar.adapters.ingest.observe_store import ObserveStore
from sardar.adapters.ingest.replay import active_slo_config, observe_config
from sardar.adapters.metrics.factory import SelectedObserveSource, metrics_status
from sardar.app.config import settings
from sardar.app.deps import incident_command, store
from sardar.domain.codec import to_jsonable
from sardar.domain.errors import DegradedReadOnly, ForbiddenRole, NotFound, ValidationFailed
from sardar.domain.events import DomainEvent, EventType
from sardar.domain.slo.config import SloConfigError
from sardar.domain.slo.counters import scan_counters
from sardar.domain.slo.export import openslo, prometheus_rules
from sardar.domain.slo.longrun import LongEvaluator, LongSliResult
from sardar.domain.slo.stage import Observation, ObserveConfig, observe_window, parse_observe_config
from sardar.domain.types import Severity, Status

router = APIRouter(tags=["slo"])

Role = Annotated[str, Header(alias="X-Role")]
Actor = Annotated[str, Header(alias="X-Actor")]
CONFIG_ROLES = {"sre", "platform", "service_owner"}
CHART_POINTS = 144


@lru_cache(maxsize=8)
def _observe_for(path: str) -> ObserveStore:
    return ObserveStore(path)


def observe_store() -> ObserveStore:
    return _observe_for(str(settings().db_path))


def metrics_source() -> SelectedObserveSource:
    """What evaluations read: facts and requests from the store, series from ports.metrics."""
    return SelectedObserveSource(observe_store())


def require_writable() -> None:
    if not store().healthy():
        raise DegradedReadOnly("Store unavailable: writes are disabled", detail="reads still work; retry later")


def require_role(role: str, allowed: set[str], action: str) -> None:
    if role not in allowed:
        raise ForbiddenRole(f"Role {role!r} may not {action}", detail=f"requires one of: {', '.join(sorted(allowed))}")


# ---------------------------------------------------------------- helpers

def run_or_404(run_id: str) -> dict[str, Any]:
    doc = observe_store().get_run(run_id)
    if doc is None:
        raise NotFound(f"Run {run_id} not found", detail="replay a scenario first: POST /api/scenarios/{id}/replay")
    return doc


def latest_run(part: str | None = None) -> dict[str, Any] | None:
    for doc in observe_store().list_runs():
        if part is None or (doc["part"] == "I") == (part == "I"):
            return doc
    return None


def evaluate_run(run_doc: dict[str, Any], cfg: ObserveConfig,
                 source: SelectedObserveSource | None = None) -> list[Observation]:
    obs = source or metrics_source()
    run = ObserveStore.scenario_run(run_doc)
    facts = obs.run_facts(run.id) or {}
    return observe_window(obs, run.id, run.window_start, run.window_end, run.sim_now, cfg, facts,
                          reading=run.reading)


def _tiers_view(o: Observation) -> list[dict[str, Any]]:
    return [{"tier": t.tier, "long_window": t.long_window, "short_window": t.short_window,
             "threshold": t.threshold, "action": t.action, "firing": t.firing,
             "long_burn": t.long.burn, "short_burn": t.short.burn,
             "long_coverage": t.long.coverage, "short_coverage": t.short.coverage, "assumption": t.assumption}
            for t in o.evaluation.tiers]


def observation_doc(o: Observation) -> dict[str, Any]:
    ev = o.evaluation
    return {
        "service": ev.service,
        "sli": to_jsonable(o.sli),
        "metric_sli": to_jsonable(o.metric_sli) if o.metric_sli else None,
        "paths_agree": ev.paths_agree,
        "warnings": list(ev.warnings),
        "low_traffic": ev.low_traffic,
        "long_window_assumption": ev.long_window_assumption,
        "tiers": _tiers_view(o),
        "exclusions": [{"rule_id": r.rule_id, "enabled": r.enabled, "explanation": r.explanation,
                        "matched": r.matched, "removed": r.removed, "sli_without_rule": r.sli_without_rule}
                       for r in ev.indicator.rules],
        "routes": [{"route": r.route, "total": r.total, "bad": r.bad, "error_rate": r.error_rate}
                   for r in ev.indicator.routes],
        "budget": to_jsonable(ev.budget) | {"consumed_ratio": ev.budget.consumed_ratio},
        "impact": to_jsonable(o.impact) if o.impact else None,
        "anomaly": {"kind": o.anomaly.kind, "signature": o.anomaly.signature} if o.anomaly else None,
        "reason": o.reason,
    }


def _long_result_doc(r: LongSliResult) -> dict[str, Any]:
    return {
        "sli_id": r.sli_id, "group": r.group, "method": r.method, "objective": r.objective,
        "page": r.page, "no_data": to_jsonable(r.no_data) if r.no_data else None,
        "tiers": [{"tier": t.tier, "long_window": t.long_window, "short_window": t.short_window,
                   "threshold": t.threshold, "action": t.action, "firing": t.firing, "low_traffic": t.low_traffic,
                   "long_burn": t.long.burn, "short_burn": t.short.burn} for t in r.tiers],
        "views": {k: {"method": v.method, "good": v.good, "total": v.total, "sli": v.sli,
                      "allowed_bad": v.allowed_bad, "consumed_ratio": v.consumed_ratio} for k, v in r.views.items()},
        "notes": list(r.notes),
    }


def long_window_doc(run_id: str, cfg: ObserveConfig,
                    source: SelectedObserveSource | None = None) -> dict[str, Any] | None:
    data = (source or metrics_source()).counters(run_id)
    if data is None:
        return None
    timeline, series = data
    health = scan_counters(series)
    out: dict[str, Any] = {
        "start": timeline.start, "step_seconds": timeline.step_seconds, "points": timeline.points,
        "resets": sorted({timeline.time_of(i).isoformat() for h in health for i in h.resets}),
        "gaps": sorted({(timeline.time_of(a).isoformat(), timeline.time_of(b).isoformat())
                        for h in health for a, b in h.gaps}),
        "indicators": [],
    }
    stride = max(1, timeline.points // CHART_POINTS)
    for spec in cfg.long_slis:
        ev = LongEvaluator(series, timeline, spec, cfg.slo.ladder)
        results = ev.at()
        chart = []
        if not spec.group_by:
            for i in range(stride - 1, timeline.points, stride):
                r = ev.at(i)[0]
                fast = r.tiers[0] if r.tiers else None
                chart.append({"at": timeline.time_of(i), "sli": r.views[r.method].sli if r.views else None,
                              "long_burn": fast.long.burn if fast else None,
                              "short_burn": fast.short.burn if fast else None,
                              "threshold": fast.threshold if fast else None,
                              "long_window": fast.long_window if fast else None,
                              "short_window": fast.short_window if fast else None,
                              "no_data": r.no_data is not None,
                              "page": r.page})
        out["indicators"].append({
            "id": spec.id, "kind": spec.kind, "group_by": spec.group_by, "budgeting_method": spec.budgeting_method,
            "scope": spec.scope, "assumption": spec.assumption or None,
            "objective": spec.objective, "first_page": None if spec.group_by else ev.first_page(),
            "alerts": [{"kind": k, "fired_at": timeline.time_of(f), "cleared_at": timeline.time_of(c) if c else None}
                       for k, f, c in ([] if spec.group_by else ev.alert_timeline())],
            "results": [_long_result_doc(r) for r in results],
            "chart": chart,
        })
    return out


# ---------------------------------------------------------------- routes

@router.get("/services")
def list_services() -> list[dict]:
    cfg = observe_config(observe_store())
    return [{"service": s.service, "objective": s.objective, "window_days": s.window_days,
             "budgeting_method": s.budgeting_method, "edge_path": s.edge_path, "measured_at": s.measured_at}
            for s in cfg.slo.services.values()]


@router.get("/slo")
def slo_overview(run_id: str | None = None) -> dict:
    """Service table for one run (default: the newest five-minute run)."""
    cfg = observe_config(observe_store())
    doc = run_or_404(run_id) if run_id else latest_run("I")
    rows = []
    if doc is not None:
        for o in evaluate_run(doc, cfg):
            ev = o.evaluation
            seconds = max(1.0, (ev.indicator.included[-1][0] - ev.indicator.included[0][0]).total_seconds()) \
                if ev.indicator.included else 1.0
            rows.append({
                "service": ev.service, "objective": o.sli.objective, "sli": o.sli.sli, "error_rate": o.sli.error_rate,
                "request_rate": ev.indicator.raw_total / seconds, "total": o.sli.total, "bad": o.sli.bad,
                "budget_remaining_ratio": o.sli.budget_remaining_ratio, "single_window_burn": o.sli.single_window_burn,
                "page": o.sli.page, "tiers": _tiers_view(o),
                "severity": o.impact.severity.value if o.impact else None,
            })
    return {"run": doc and {k: doc[k] for k in ("id", "scenario", "title", "reading", "seed", "part")},
            "config_version": cfg.slo.version, "services": rows}


@router.get("/slo/config")
def get_config() -> dict:
    obs = observe_store()
    version, raw = active_slo_config(obs)
    return {"version": version, "config": raw, "history": obs.config_history()}


class ServicePatch(BaseModel):
    objective: float | None = Field(default=None, gt=0, lt=1)
    window_days: int | None = Field(default=None, ge=1, le=365)
    budgeting_method: Literal["occurrences", "timeslices"] | None = None


class SloConfigPatch(BaseModel):
    reason: str = Field(min_length=1, description="Why; recorded in history")
    services: dict[str, ServicePatch] = Field(default_factory=dict)
    exclusions: dict[str, bool] = Field(default_factory=dict, description="rule id -> enabled")
    long_window_assumption: Literal["sustained", "prior_clean"] | None = None


def _apply_patch(raw: dict[str, Any], body: SloConfigPatch) -> dict[str, Any]:
    new = copy.deepcopy(raw)
    services = new.setdefault("services", {})
    for name, patch in body.services.items():
        if name not in services:
            raise NotFound(f"Service {name} has no SLO", detail=f"configured services: {sorted(services)}")
        for key, value in patch.model_dump(exclude_none=True).items():
            services[name][key] = value
    rules = {r.get("id"): r for r in new.get("exclusions") or []}
    for rule_id, enabled in body.exclusions.items():
        if rule_id not in rules:
            raise NotFound(f"Exclusion {rule_id} not found", detail=f"configured exclusions: {sorted(rules)}")
        rules[rule_id]["enabled"] = bool(enabled)
    if body.long_window_assumption:
        new["long_window_assumption"] = body.long_window_assumption
    return new


def _summary(o: Observation) -> dict[str, Any]:
    return {"sli": o.sli.sli, "single_window_burn": o.sli.single_window_burn, "page": o.sli.page,
            "firing_tiers": [t.tier for t in o.evaluation.firing_tiers],
            "budget_remaining_ratio": o.sli.budget_remaining_ratio,
            "severity": o.impact.severity.value if o.impact else None}


@router.put("/slo/config")
def put_config(body: SloConfigPatch, x_role: Role, x_actor: Actor) -> dict:
    require_role(x_role, CONFIG_ROLES, "change the SLO configuration")
    require_writable()
    obs = observe_store()
    old_version, raw = active_slo_config(obs)
    new_raw = _apply_patch(raw, body)
    try:
        old_cfg = parse_observe_config(raw, old_version)
        parse_observe_config(new_raw, "candidate")
    except SloConfigError as exc:
        raise ValidationFailed("SLO configuration is invalid", detail=str(exc)) from exc
    version = obs.save_config(new_raw, x_actor, x_role, body.reason)
    new_cfg = parse_observe_config(new_raw, version)
    s = store()
    s.append([DomainEvent(
        id=s.next_id("event"), seq=None, entity_id=f"slo:{version}", entity_type="slo",
        type=EventType.SLO_CONFIG_CHANGED, actor=x_actor, role=x_role, ts=datetime.now(UTC),
        payload={"from_version": old_version, "to_version": version, "reason": body.reason,
                 "patch": body.model_dump(exclude_none=True)},
        correlation_id=None)])

    recomputed = []
    cmd = incident_command()
    for inc in s.list_incidents():
        if inc.status is Status.RESOLVED or ":" not in inc.signature:
            continue
        doc = obs.get_run(inc.run_id)
        if doc is None or doc["part"] != "I":
            continue
        before = {o.evaluation.service: o for o in evaluate_run(doc, old_cfg)}
        for o in evaluate_run(doc, new_cfg):
            if o.evaluation.service != inc.service:
                continue
            cmd.record(inc.id, EventType.INDICATOR_COMPUTED, x_actor, x_role,
                       {"sli": to_jsonable(o.sli), "config_version": version,
                        "metric_sli": to_jsonable(o.metric_sli) if o.metric_sli else None,
                        "paths_agree": o.evaluation.paths_agree, "warnings": list(o.evaluation.warnings),
                        "reason": f"recomputed after SLO config {version}: {body.reason}"})
            if o.impact is not None:
                new_sev, why = o.impact.severity.value, o.impact.severity_reason
            else:
                # the new config leaves no measured impact: SEV-3 (anomaly, no user-visible impact),
                # so a stale SEV-1 stops driving paging and approvals; the incident stays for review
                new_sev = Severity.SEV_3.value
                why = f"no user-visible burn under SLO config {version}: {o.reason}"
            lowered_to_none = o.impact is None and inc.severity not in (Severity.SEV_1, Severity.SEV_2)
            if new_sev != inc.severity.value and not lowered_to_none:   # SEV-3 / UNATTRIBUTED stay as set
                payload = {"from": inc.severity.value, "to": new_sev, "reason": why}
                if o.impact is not None:
                    payload["impact"] = to_jsonable(o.impact)
                cmd.record(inc.id, EventType.SEVERITY_CHANGED, x_actor, x_role, payload)
            old = before.get(o.evaluation.service)
            recomputed.append({"incident_id": inc.id, "service": inc.service, "run_id": inc.run_id,
                               "before": _summary(old) if old else None, "after": _summary(o)})
    return {"version": version, "previous_version": old_version, "recomputed": recomputed}


@router.get("/slo/export", response_class=PlainTextResponse)
def export(format: Literal["openslo", "prometheus"] = Query("openslo")) -> PlainTextResponse:
    cfg = observe_config(observe_store())
    service = next((s.service for s in cfg.slo.services.values() if s.edge_path), None) or "service"
    specs = list(cfg.long_slis)
    text = openslo(specs, service) if format == "openslo" else prometheus_rules(specs, cfg.slo.ladder, service)
    return PlainTextResponse(text, media_type="application/yaml")


@router.get("/slo/{service}/report")
def service_report(service: str, run_id: str | None = None) -> dict:
    cfg = observe_config(observe_store())
    if cfg.slo.service(service) is None:
        raise NotFound(f"Service {service} has no SLO", detail=f"configured services: {sorted(cfg.slo.services)}")
    doc = run_or_404(run_id) if run_id else latest_run()
    if doc is None:
        raise NotFound("No run to report on", detail="replay a scenario first: POST /api/scenarios/{id}/replay")
    source = metrics_source()
    window = next((observation_doc(o) for o in evaluate_run(doc, cfg, source)
                   if o.evaluation.service == service), None)
    long_window = long_window_doc(doc["id"], cfg, source)
    health = metrics_status()
    served_by = source.answered_by()
    if health and health["state"] != "ok" and served_by == "prometheus":
        # Prometheus answered from what it already holds; samples after the outage began are missing
        served_by = f"prometheus ({health['state']})"
    return {"service": service, "run_id": doc["id"], "scenario": doc["scenario"], "part": doc["part"],
            "config_version": cfg.slo.version, "window": window, "long_window": long_window,
            "metrics_port": source.choice(), "metrics_served_by": served_by, "metrics_status": health}


@router.get("/incidents/{incident_id}/impact")
def incident_impact(incident_id: str) -> dict:
    inc = incident_command().get(incident_id)
    return {"incident_id": inc.id, "service": inc.service, "severity": inc.severity.value,
            "severity_reason": inc.severity_reason, "impact": to_jsonable(inc.impact) if inc.impact else None,
            "sli": to_jsonable(inc.sli) if inc.sli else None, "budget_consumed": inc.budget_consumed}
