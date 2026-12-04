"""Observe output in the shape of CONTRACTS §3: SliReport, Impact and Anomaly fields.

The builders return plain dicts keyed by the contract field names, so the stage can
construct the shared dataclasses with ``SliReport(**fields)`` once ``domain/types.py``
exists, and the API can serialise them as they are. Evidence entries are dicts with the
EvidenceRef fields (kind, id, query, note); every id is a stored metric series id.

``detect`` decides whether an incident should open (Decision 1): the anomaly kind follows
the measured impact, never the scenario, and the signature is built from meaning
(run, service, kind, qualifier), never from a record id, so the same fault deduplicates.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sardar.domain.impact.assess import ImpactAssessment
from sardar.domain.slo.burn import burn_rate
from sardar.domain.slo.evaluate import SloEvaluation
from sardar.domain.slo.longrun import LongSliResult

NO_BURN = "no user-visible burn"


def evidence(series_ids: tuple[str, ...] | list[str], note: str = "",
             query: str | None = None) -> list[dict[str, Any]]:
    return [{"kind": "metric", "id": sid, "query": query, "note": note} for sid in dict.fromkeys(series_ids)]


def _tiers(ev: SloEvaluation) -> list[dict[str, Any]]:
    return [{
        "tier": t.tier, "long_window": t.long_window, "short_window": t.short_window, "threshold": t.threshold,
        "long_burn": t.long.burn, "short_burn": t.short.burn, "firing": t.firing, "assumption": t.assumption,
    } for t in ev.tiers]


def sli_report_fields(ev: SloEvaluation, run_id: str, computed_at: datetime,
                      path: str = "request") -> dict[str, Any]:
    """SliReport for one path. ``path="metric"`` reports the metric-series counts instead.

    Burn tiers and budget come from the request path (the metric path has no timestamps
    inside the window); on the metric path they are recomputed only where the counts allow.
    """
    ind = ev.indicator
    if path == "metric":
        if ev.metric is None or not ev.metric.available:
            raise ValueError("metric path unavailable for this evaluation")
        m = ev.metric
        total, bad, raw_total, raw_bad = m.total, m.bad, m.raw_total, m.raw_bad
        exclusions = [{"rule_id": r.rule_id, "explanation": r.note, "removed": r.removed,
                       "sli_without_rule": r.sli_without_rule} for r in m.rules]
        series = list(m.series_ids)
    elif path == "request":
        total, bad, raw_total, raw_bad = ind.total, ind.bad, ind.raw_total, ind.raw_bad
        exclusions = [{"rule_id": r.rule_id, "explanation": r.explanation, "removed": r.removed,
                       "sli_without_rule": r.sli_without_rule} for r in ind.rules]
        series = list(ev.metric.series_ids) if ev.metric else []
    else:
        raise ValueError(f"unknown path '{path}' (use request or metric)")
    error_rate = bad / total if total else 0.0
    objective = ev.objective.objective
    return {
        "service": ev.service, "run_id": run_id, "path": path,
        "objective": objective, "window_days": ev.objective.window_days,
        "budgeting_method": ev.objective.budgeting_method,
        "total": total, "good": total - bad, "bad": bad,
        "sli": 1 - error_rate if total else 1.0, "error_rate": error_rate,
        "raw_total": raw_total, "raw_bad": raw_bad,
        "raw_error_rate": raw_bad / raw_total if raw_total else 0.0,
        "single_window_burn": burn_rate(error_rate, objective),
        "tiers": _tiers(ev), "exclusions": exclusions,
        "budget_total": ev.budget.total, "budget_consumed": ev.budget.consumed,
        "budget_remaining_ratio": ev.budget.remaining_ratio,
        "page": ev.page, "evidence": evidence(series, "series behind the metric-path indicator"),
        "computed_at": computed_at, "config_version": ev.config_version,
    }


def impact_fields(a: ImpactAssessment) -> dict[str, Any]:
    amp = a.amplification
    return {
        "affected_services": list(a.affected_services),
        "affected_routes": [r.route for r in a.affected_routes],
        "affected_pods": list(a.affected_pods),
        "user_visible_requests": a.user_visible_requests, "user_visible_errors": a.user_visible_errors,
        "user_visible_rate": a.user_visible_rate,
        "internal_attempts": a.internal_attempts, "internal_errors": a.internal_errors,
        "internal_rate": a.internal_rate,
        "amplification": amp.attempts_per_failed_request if amp else None,
        "amplification_counters": amp.counters() if amp else {},
        "severity": a.severity.severity,                 # SEV-1 | SEV-2 | SEV-3 (None: no incident)
        "severity_reason": a.severity.reason,
        "evidence": evidence(a.evidence_series, "counters behind the impact figures"),
    }


def signature(run_id: str, service: str, kind: str, qualifier: str | None = None) -> str:
    return ":".join([run_id, service, kind] + ([qualifier] if qualifier else []))


@dataclass(frozen=True)
class Detection:
    proceed: bool
    reason: str
    anomalies: list[dict[str, Any]] = field(default_factory=list)   # Anomaly fields (sli as a dict)


_KIND_BY_SCOPE = {"service": "availability", "subset": "canary", "replica": "pod", "internal": "availability"}


def detect(ev: SloEvaluation, impact: ImpactAssessment, run_id: str, detected_at: datetime,
           upstream: str | None = None) -> Detection:
    """Anomaly for the five-minute window, or ``proceed=False`` when nothing user-visible burns."""
    sev = impact.severity
    if sev.severity is None:
        return Detection(False, f"{NO_BURN}: {sev.reason}")
    kind = _KIND_BY_SCOPE.get(sev.scope, "availability")
    qualifier = upstream if kind == "availability" else None
    detail = {
        "severity": sev.severity, "severity_reason": sev.reason, "scope": sev.scope, "page": sev.page,
        "firing_tiers": [t.tier for t in ev.firing_tiers],
        "single_window_burn": ev.single_window_burn,
        "affected_pods": list(impact.affected_pods), "warnings": list(ev.warnings),
    }
    if upstream:
        detail["upstream"] = upstream
    anomaly = {
        "run_id": run_id, "service": ev.service, "kind": kind,
        "signature": signature(run_id, ev.service, kind, qualifier),
        "detected_at": detected_at, "sli": sli_report_fields(ev, run_id, detected_at), "detail": detail,
    }
    return Detection(True, sev.reason, [anomaly])


def detect_long(results: list[LongSliResult], run_id: str, service: str, kind: str,
                detected_at: datetime) -> Detection:
    """Anomalies from the 72 h evaluator: one per paging group, plus no-data.

    ``kind`` names the indicator family (latency, merchant, availability); a grouped
    indicator qualifies the signature with its group value (e.g. the merchant id).
    """
    out: list[dict[str, Any]] = []
    for r in results:
        if r.no_data is not None:
            out.append({
                "run_id": run_id, "service": service, "kind": "no_data",
                "signature": signature(run_id, service, "no_data", r.sli_id),
                "detected_at": detected_at, "sli": None,
                "detail": {"sli_id": r.sli_id, "group": r.group, "since_point": r.no_data.since,
                           "message": r.no_data.message, "page": False},
            })
            continue
        if not r.page:
            continue
        top = r.firing_tiers[0]
        out.append({
            "run_id": run_id, "service": service, "kind": kind,
            "signature": signature(run_id, service, kind, r.group),
            "detected_at": detected_at, "sli": None,
            "detail": {"sli_id": r.sli_id, "group": r.group, "method": r.method, "objective": r.objective,
                       "tier": top.tier, "long_window": top.long_window, "short_window": top.short_window,
                       "long_burn": top.long.burn, "short_burn": top.short.burn, "threshold": top.threshold,
                       "page": True, "notes": list(r.notes)},
        })
    if not out:
        return Detection(False, f"{NO_BURN}: no {kind} indicator crosses a paging tier")
    return Detection(True, f"{len(out)} {kind} anomalies", out)
