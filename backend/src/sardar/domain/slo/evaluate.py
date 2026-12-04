"""One call that turns stored observations + configuration into an SLO evaluation.

Recompute after a config change = call this again with the new config on the same
stored observations; nothing is re-ingested.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sardar.domain.slo.budget import ErrorBudget, error_budget
from sardar.domain.slo.burn import TierEvaluation, burn_rate, evaluate_ladder
from sardar.domain.slo.config import ServiceSlo, SloConfig
from sardar.domain.slo.exclusions import build_rules
from sardar.domain.slo.indicator import IndicatorResult, compute_indicator


@dataclass(frozen=True)
class SloEvaluation:
    service: str
    objective: ServiceSlo
    indicator: IndicatorResult
    single_window_burn: float
    tiers: tuple[TierEvaluation, ...]
    budget: ErrorBudget
    low_traffic: bool
    config_version: str
    long_window_assumption: str

    @property
    def firing_tiers(self) -> tuple[TierEvaluation, ...]:
        return tuple(t for t in self.tiers if t.firing)

    @property
    def page(self) -> bool:
        return not self.low_traffic and any(t.action == "page" for t in self.firing_tiers)


class UnknownService(LookupError):
    pass


def evaluate_requests(observations: Iterable[Any], service: str, config: SloConfig,
                      data_start: datetime, data_end: datetime,
                      requests_per_second: float) -> SloEvaluation:
    slo = config.service(service)
    if slo is None:
        raise UnknownService(f"no objective configured for service '{service}'")
    indicator = compute_indicator(observations, build_rules(config.exclusions), service=service)
    tiers = evaluate_ladder(indicator.included, data_start, data_end, config.ladder,
                            slo.objective, config.long_window_assumption)
    budget = error_budget(slo.objective, slo.window_days, requests_per_second, indicator.bad)
    return SloEvaluation(
        service=service,
        objective=slo,
        indicator=indicator,
        single_window_burn=burn_rate(indicator.error_rate, slo.objective),
        tiers=tuple(tiers),
        budget=budget,
        low_traffic=indicator.total < config.min_requests,
        config_version=config.version,
        long_window_assumption=config.long_window_assumption,
    )
