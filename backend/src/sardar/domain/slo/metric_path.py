"""The same indicator from metric series instead of request rows (R1, Appendix A.3).

The statement requires the indicator to be computable from either path. Which series
and which labels mark excluded traffic is configuration (``metric_path`` in slo.yaml):

* requests / errors - counter names at the edge
* scope             - labels every edge series carries (the service label is added)
* exclusions        - rule id -> label selector for the excluded traffic, or null when
                      the edge series cannot carry that rule (edge counters count user
                      requests, not retry attempts, so retried attempts never reach them)

Samples are duck-typed: ``id``, ``name``, ``labels`` and ``value`` (None = scrape gap).
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class MetricPathSpec:
    requests: str
    errors: str
    scope: dict[str, str]
    service_label: str
    exclusions: dict[str, dict[str, str] | None]


@dataclass(frozen=True)
class MetricRuleOutcome:
    rule_id: str
    removed: int
    removed_bad: int
    sli_without_rule: float
    series_ids: tuple[str, ...]
    note: str


@dataclass(frozen=True)
class MetricIndicator:
    service: str
    raw_total: int
    raw_bad: int
    total: int
    bad: int
    rules: tuple[MetricRuleOutcome, ...]
    series_ids: tuple[str, ...]
    gaps: tuple[str, ...] = field(default=())   # series with a null value (scrape gap)

    @property
    def available(self) -> bool:
        return bool(self.series_ids)

    @property
    def error_rate(self) -> float:
        return self.bad / self.total if self.total else 0.0

    @property
    def sli(self) -> float:
        return 1.0 - self.error_rate


def parse_metric_path(raw: dict[str, Any] | None) -> MetricPathSpec | None:
    if not raw:
        return None
    return MetricPathSpec(
        requests=str(raw["requests"]),
        errors=str(raw["errors"]),
        scope={str(k): str(v) for k, v in (raw.get("scope") or {}).items()},
        service_label=str(raw.get("service_label", "service")),
        exclusions={
            str(rule): (None if sel is None else {str(k): str(v) for k, v in sel.items()})
            for rule, sel in (raw.get("exclusions") or {}).items()
        },
    )


def _matches(labels: dict[str, Any], selector: dict[str, str]) -> bool:
    return all(str(labels.get(k)) == v for k, v in selector.items())


def _select(samples: list[Any], name: str, selector: dict[str, str]) -> list[Any]:
    return [s for s in samples if s.name == name and _matches(s.labels, selector)]


def _aggregate(series: list[Any], base: dict[str, str]) -> tuple[int, list[str]]:
    """Total over matching series without double counting a series and its breakdown.

    If a series labelled with exactly the base selector exists, it is the aggregate.
    Otherwise the matching series are disjoint breakdowns (e.g. by status) and are summed.
    """
    usable = [s for s in series if s.value is not None]
    exact = [s for s in usable if {k: str(v) for k, v in s.labels.items()} == base]
    chosen = exact or usable
    return int(sum(s.value for s in chosen)), [s.id for s in chosen]


def compute_metric_indicator(samples: Iterable[Any], service: str, spec: MetricPathSpec,
                             enabled_rules: dict[str, bool]) -> MetricIndicator:
    rows = list(samples)
    base = dict(spec.scope)
    base[spec.service_label] = service
    req_series = _select(rows, spec.requests, base)
    err_series = _select(rows, spec.errors, base)
    gaps = tuple(s.id for s in req_series + err_series if s.value is None)
    raw_total, req_ids = _aggregate(req_series, base)
    raw_bad, err_ids = _aggregate(err_series, base)

    removed: dict[str, tuple[int, int, list[str], str]] = {}
    for rule_id, selector in spec.exclusions.items():
        if selector is None:
            removed[rule_id] = (0, 0, [], "edge series count user requests, not attempts; nothing to remove here")
            continue
        sel = {**base, **selector}
        r_req = [s for s in _select(rows, spec.requests, sel) if s.value is not None]
        r_err = [s for s in _select(rows, spec.errors, sel) if s.value is not None]
        bad = int(sum(s.value for s in r_err))
        # A rejected request with no request-count breakdown (e.g. 429 at the limiter)
        # appears only as an error series; it is still one request.
        total = int(sum(s.value for s in r_req)) if r_req else bad
        label = ", ".join(f"{k} = {v}" for k, v in selector.items())
        removed[rule_id] = (total, bad, [s.id for s in r_req + r_err], f"removed {total:,} requests: {label}")

    active = {r: v for r, v in removed.items() if enabled_rules.get(r, True)}
    total = raw_total - sum(v[0] for v in active.values())
    bad = raw_bad - sum(v[1] for v in active.values())

    outcomes = []
    for rule_id, (r_total, r_bad, ids, note) in removed.items():
        on = rule_id in active
        cf_total = total + r_total if on else total - r_total
        cf_bad = bad + r_bad if on else bad - r_bad
        outcomes.append(MetricRuleOutcome(
            rule_id=rule_id,
            removed=r_total if on else 0,
            removed_bad=r_bad if on else 0,
            sli_without_rule=1.0 - (cf_bad / cf_total if cf_total else 0.0),
            series_ids=tuple(ids),
            note=note if on else f"{note} (rule disabled; not applied)",
        ))
    return MetricIndicator(
        service=service, raw_total=raw_total, raw_bad=raw_bad, total=total, bad=bad,
        rules=tuple(outcomes), series_ids=tuple(req_ids + err_ids), gaps=gaps,
    )
