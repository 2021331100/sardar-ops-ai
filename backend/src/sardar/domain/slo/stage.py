"""Collect and Observe stages (Decision 1: is the SLO really burning?). Owner: Milon.

Collect checks that the run's telemetry is in the store. Observe measures it: the
five-minute window gets the R1 indicator, burn ladder, budget and R3 impact; a 72 h run
gets the R8 long-window evaluators. An anomaly opens an incident through Sagor's
IncidentCommand (same signature joins the open one), followed by ``indicator_computed``
and ``severity_changed`` on that incident. Nothing abnormal ends the chain with
``proceed=False, reason="no user-visible burn ..."`` and no incident.

Standard library only: data comes in through ``ObserveSource`` (an adapter implements it).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from sardar.domain.codec import from_dict, to_jsonable
from sardar.domain.events import EventType
from sardar.domain.impact.assess import ImpactSpec, assess_impact, parse_impact_spec
from sardar.domain.ports import IncidentCommand
from sardar.domain.slo.config import SloConfig, parse_slo_config
from sardar.domain.slo.counters import CounterSeries, Timeline
from sardar.domain.slo.evaluate import SloEvaluation, evaluate_requests
from sardar.domain.slo.longrun import LongEvaluator, LongSliSpec, parse_long_slis
from sardar.domain.slo.report import NO_BURN, detect, detect_long, impact_fields, sli_report_fields
from sardar.domain.types import Anomaly, Impact, PipelineContext, Severity, SliReport, StageResult

AGENT = "auto-agent"


class ObserveSource(Protocol):
    def run_facts(self, run_id: str) -> dict[str, Any] | None: ...       # part, context, requests_per_second
    def requests(self, run_id: str, start: datetime, end: datetime, service: str | None = None) -> list: ...
    def all_samples(self, run_id: str) -> list: ...
    def counters(self, run_id: str) -> tuple[Timeline, list[CounterSeries]] | None: ...


@dataclass(frozen=True)
class ObserveConfig:
    slo: SloConfig
    impact: ImpactSpec
    long_slis: tuple[LongSliSpec, ...]


def parse_observe_config(raw: dict[str, Any], version: str) -> ObserveConfig:
    return ObserveConfig(slo=parse_slo_config(raw, version), impact=parse_impact_spec(raw.get("impact")),
                         long_slis=tuple(parse_long_slis(raw.get("long_window"))))


@dataclass(frozen=True)
class Observation:
    """What Observe measured for one service in the five-minute window."""
    evaluation: SloEvaluation
    sli: SliReport
    metric_sli: SliReport | None
    impact: Impact | None             # None: nothing abnormal, no severity
    anomaly: Anomaly | None
    reason: str


def observe_window(source: ObserveSource, run_id: str, start: datetime, end: datetime, at: datetime,
                   cfg: ObserveConfig, facts: dict[str, Any]) -> list[Observation]:
    samples = source.all_samples(run_id)
    context = facts.get("context") or {}
    out = []
    for slo in cfg.slo.services.values():
        obs = source.requests(run_id, start, end, slo.service)
        if not obs:
            continue
        ev = evaluate_requests(obs, slo.service, cfg.slo, start, end, float(facts.get("requests_per_second") or 0),
                               metric_samples=samples)
        assessment = assess_impact(ev, samples, context, cfg.impact)
        found = detect(ev, assessment, run_id, at)
        metric = None
        if ev.metric is not None and ev.metric.available:
            metric = from_dict(SliReport, sli_report_fields(ev, run_id, at, "metric"))
        out.append(Observation(
            evaluation=ev, sli=from_dict(SliReport, sli_report_fields(ev, run_id, at)), metric_sli=metric,
            impact=from_dict(Impact, impact_fields(assessment)) if assessment.severity.severity else None,
            anomaly=from_dict(Anomaly, found.anomalies[0]) if found.anomalies else None,
            reason=found.reason,
        ))
    return out


_LONG_PRIORITY = {"availability": 0, "latency": 1, "merchant": 2, "no_data": 3}


def _long_severity(a: dict[str, Any]) -> tuple[str, str]:
    d = a["detail"]
    if a["kind"] == "no_data":
        return Severity.SEV_3.value, f"{d['message']}; the indicator is not treated as healthy"
    what = f"{d['sli_id']} burn {d['short_burn']:.1f}x over {d['short_window']}, {d['long_burn']:.1f}x over " \
           f"{d['long_window']}: tier {d['tier']} threshold {d['threshold']:g}x crossed"
    if d.get("scope") == "internal":
        note = f" (assumption: {d['assumption']})" if d.get("assumption") else ""
        where = f"internal dependency {d['group']}" if d.get("group") else "internal dependency"
        return Severity.SEV_2.value, f"{where}: {what}; the user-visible indicator is a separate check{note}"
    if d.get("group"):
        return Severity.SEV_2.value, f"{what} for {d['group']} only; the aggregate is a separate indicator"
    return Severity.SEV_1.value, what


def observe_long(source: ObserveSource, run_id: str, at: datetime, cfg: ObserveConfig) -> list[dict[str, Any]]:
    data = source.counters(run_id)
    if data is None:
        return []
    timeline, series = data
    edge = next((s.service for s in cfg.slo.services.values() if s.edge_path), None) or "unknown"
    found: list[dict[str, Any]] = []
    for spec in cfg.long_slis:
        kind = "latency" if spec.kind == "latency" else "merchant" if spec.group_by == "merchant" else "availability"
        service = spec.match.get("destination_service", edge)
        results = LongEvaluator(series, timeline, spec, cfg.slo.ladder).at()
        for a in detect_long(results, run_id, service, kind, at).anomalies:
            a["detail"].update({"scope": spec.scope, "assumption": spec.assumption})
            found.append(a)
    return sorted(found, key=lambda a: (_LONG_PRIORITY.get(a["kind"], 9), a["signature"]))


class _NoTelemetry:
    """Source used when the run catalog offers none: every run reads as not ingested."""

    def run_facts(self, run_id: str) -> None:
        return None

    def requests(self, run_id: str, start: datetime, end: datetime, service: str | None = None) -> list:
        return []

    def all_samples(self, run_id: str) -> list:
        return []

    def counters(self, run_id: str) -> None:
        return None


def _no_config() -> ObserveConfig:
    raise ValueError("no SLO configuration source: the run catalog does not provide observe_config")


def _source_of(services: Any) -> ObserveSource:
    return getattr(services.run_catalog, "observe_source", None) or _NoTelemetry()


class CollectStage:
    name = "collect"

    def __init__(self, source: ObserveSource) -> None:
        self.source = source

    @classmethod
    def from_services(cls, services: Any) -> CollectStage:
        """Built by the pipeline runner (CONTRACTS: Pipeline runner); the run catalog supplies the source."""
        return cls(_source_of(services))

    def run(self, ctx: PipelineContext) -> StageResult:
        facts = self.source.run_facts(ctx.run.id)
        if facts is None:
            return StageResult(False, f"no telemetry ingested for run {ctx.run.id}", [])
        has_requests = bool(self.source.requests(ctx.run.id, ctx.run.window_start, ctx.run.window_end))
        if not has_requests and self.source.counters(ctx.run.id) is None:
            return StageResult(False, f"run {ctx.run.id} has neither request observations nor counters", [])
        return StageResult(True, "telemetry present", [])


class ObserveStage:
    name = "observe"

    def __init__(self, source: ObserveSource, config: Callable[[], ObserveConfig],
                 incidents: IncidentCommand | None = None, actor: str = AGENT) -> None:
        self.source = source
        self.config = config
        self.incidents = incidents
        self.actor = actor

    @classmethod
    def from_services(cls, services: Any) -> ObserveStage:
        config = getattr(services.run_catalog, "observe_config", None) or _no_config
        return cls(_source_of(services), config, services.command)

    def _open(self, anomaly: Anomaly, indicator: dict[str, Any] | None,
              severity: tuple[str, str], impact: Impact | None):
        if self.incidents is None:
            return None
        inc = self.incidents.open(anomaly, self.actor)
        if indicator is not None:
            self.incidents.record(inc.id, EventType.INDICATOR_COMPUTED, self.actor, "agent", indicator)
        to, reason = severity
        payload: dict[str, Any] = {"from": inc.severity.value, "to": to, "reason": reason}
        if impact is not None:
            payload["impact"] = to_jsonable(impact)
        self.incidents.record(inc.id, EventType.SEVERITY_CHANGED, self.actor, "agent", payload)
        return self.incidents.get(inc.id)

    def run(self, ctx: PipelineContext) -> StageResult:
        run = ctx.run
        cfg = self.config()
        facts = self.source.run_facts(run.id) or {}
        window = observe_window(self.source, run.id, run.window_start, run.window_end, run.sim_now, cfg, facts)
        anomalous = [o for o in window if o.anomaly is not None]
        if anomalous:
            sev_rank = {Severity.SEV_1: 0, Severity.SEV_2: 1, Severity.SEV_3: 2}
            top = min(anomalous, key=lambda o: sev_rank.get(o.impact.severity, 3))
            ctx.anomaly, ctx.sli, ctx.impact = top.anomaly, top.sli, top.impact
            for o in anomalous:
                indicator = {"sli": to_jsonable(o.sli), "config_version": o.sli.config_version,
                             "metric_sli": to_jsonable(o.metric_sli) if o.metric_sli else None,
                             "paths_agree": o.evaluation.paths_agree, "warnings": list(o.evaluation.warnings)}
                inc = self._open(o.anomaly, indicator, (o.impact.severity.value, o.impact.severity_reason), o.impact)
                if o is top and inc is not None:
                    ctx.incident = inc
            return StageResult(True, top.reason, [])

        long_found = observe_long(self.source, run.id, run.sim_now, cfg)
        if long_found:
            for n, raw in enumerate(long_found):
                anomaly = from_dict(Anomaly, raw)
                inc = self._open(anomaly, None, _long_severity(raw), None)
                if n == 0:
                    ctx.anomaly = anomaly
                    if inc is not None:
                        ctx.incident = inc
            kinds = ", ".join(sorted({a["kind"] for a in long_found}))
            return StageResult(True, f"{len(long_found)} long-window anomalies ({kinds})", [])

        reasons = "; ".join(o.reason for o in window) or "no indicator crossed a paging tier"
        if not reasons.startswith(NO_BURN):
            reasons = f"{NO_BURN}: {reasons}"
        return StageResult(False, reasons, [])
