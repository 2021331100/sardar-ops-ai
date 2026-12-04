"""SLO configuration as plain domain objects (R1: values live in configuration, not code).

The YAML file is read by an adapter; this module only validates an already-parsed dict,
so the domain core stays standard-library only.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from sardar.domain.slo.metric_path import MetricPathSpec, parse_metric_path

BUDGETING_METHODS = ("occurrences", "timeslices")
LONG_WINDOW_ASSUMPTIONS = ("sustained", "prior_clean")


@dataclass(frozen=True)
class ServiceSlo:
    service: str
    edge_path: bool
    measured_at: str | None
    objective: float
    window_days: int
    budgeting_method: str


@dataclass(frozen=True)
class ExclusionSpec:
    id: str
    enabled: bool
    match: dict[str, Any]


@dataclass(frozen=True)
class LadderTier:
    tier: int
    long: str
    short: str
    factor: float
    action: str


@dataclass(frozen=True)
class SloConfig:
    services: dict[str, ServiceSlo]
    exclusions: tuple[ExclusionSpec, ...]
    ladder: tuple[LadderTier, ...]
    long_window_assumption: str
    min_requests: int
    version: str
    metric_path: MetricPathSpec | None = None
    prior_clean_beyond_data_readings: tuple[str, ...] = ()

    def service(self, name: str) -> ServiceSlo | None:
        return self.services.get(name)

    def with_service(self, slo: ServiceSlo, version: str) -> SloConfig:
        services = dict(self.services)
        services[slo.service] = slo
        return replace(self, services=services, version=version)


class SloConfigError(ValueError):
    """Raised when an SLO configuration is invalid; the message names the field."""


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise SloConfigError(message)


def parse_slo_config(raw: dict[str, Any], version: str = "v1") -> SloConfig:
    _require(isinstance(raw, dict), "slo config must be a mapping")
    services: dict[str, ServiceSlo] = {}
    for name, body in (raw.get("services") or {}).items():
        _require(isinstance(body, dict), f"services.{name} must be a mapping")
        objective = float(body.get("objective", 0))
        _require(0 < objective < 1, f"services.{name}.objective must be between 0 and 1 (got {objective})")
        window_days = int(body.get("window_days", 30))
        _require(window_days > 0, f"services.{name}.window_days must be positive")
        method = str(body.get("budgeting_method", "occurrences"))
        _require(method in BUDGETING_METHODS, f"services.{name}.budgeting_method must be one of {BUDGETING_METHODS}")
        services[name] = ServiceSlo(
            service=name,
            edge_path=bool(body.get("edge_path", True)),
            measured_at=body.get("measured_at"),
            objective=objective,
            window_days=window_days,
            budgeting_method=method,
        )
    _require(bool(services), "at least one service objective is required")

    exclusions: list[ExclusionSpec] = []
    seen: set[str] = set()
    for i, item in enumerate(raw.get("exclusions") or []):
        rule_id = item.get("id")
        _require(bool(rule_id), f"exclusions[{i}].id is required")
        _require(rule_id not in seen, f"exclusions[{i}].id '{rule_id}' is duplicated")
        match = item.get("match")
        _require(isinstance(match, dict) and bool(match), f"exclusions[{i}].match must be a non-empty mapping")
        seen.add(rule_id)
        exclusions.append(ExclusionSpec(id=rule_id, enabled=bool(item.get("enabled", True)), match=dict(match)))

    ladder: list[LadderTier] = []
    for i, item in enumerate(raw.get("burn_rate_ladder") or []):
        factor = float(item.get("factor", 0))
        _require(factor > 0, f"burn_rate_ladder[{i}].factor must be positive")
        ladder.append(LadderTier(
            tier=int(item.get("tier", i + 1)),
            long=str(item["long"]),
            short=str(item["short"]),
            factor=factor,
            action=str(item.get("action", "page")),
        ))
    _require(bool(ladder), "burn_rate_ladder needs at least one tier")

    assumption = str(raw.get("long_window_assumption", "sustained"))
    _require(assumption in LONG_WINDOW_ASSUMPTIONS,
             f"long_window_assumption must be one of {LONG_WINDOW_ASSUMPTIONS}")
    min_requests = int(raw.get("min_requests", 0))
    _require(min_requests >= 0, "min_requests must not be negative")

    try:
        metric_path = parse_metric_path(raw.get("metric_path"))
    except (KeyError, AttributeError) as exc:
        raise SloConfigError(f"metric_path is incomplete: {exc}") from exc
    if metric_path:
        for rule_id in metric_path.exclusions:
            _require(rule_id in seen, f"metric_path.exclusions.{rule_id} names no exclusion rule")

    return SloConfig(
        services=services,
        exclusions=tuple(exclusions),
        ladder=tuple(sorted(ladder, key=lambda t: t.tier)),
        long_window_assumption=assumption,
        min_requests=min_requests,
        version=version,
        metric_path=metric_path,
        prior_clean_beyond_data_readings=tuple(str(r) for r in raw.get("prior_clean_beyond_data_readings") or ()),
    )
