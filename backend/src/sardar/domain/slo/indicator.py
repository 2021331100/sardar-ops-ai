"""User-visible service level indicator from request observations (request path, R1).

Observations are duck-typed: anything with ``ts``, ``service``, ``outcome`` and the fields
the exclusion rules name (``is_canary``, ``mesh_rejected``, ``attempt_number`` ...).
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sardar.domain.slo.exclusions import ExclusionRule

GOOD_OUTCOMES = frozenset({"success"})


def is_bad(obs: Any) -> bool:
    return getattr(obs, "outcome", None) not in GOOD_OUTCOMES


def _ratio(bad: int, total: int) -> float:
    return bad / total if total else 0.0


@dataclass(frozen=True)
class RuleOutcome:
    rule_id: str
    enabled: bool
    explanation: str
    matched: int            # requests the rule matches, whether or not it is enabled
    matched_bad: int
    removed: int            # requests this rule actually removed (0 when disabled)
    sli_without_rule: float  # counterfactual: indicator if only this rule were toggled


@dataclass(frozen=True)
class RouteCount:
    route: str
    total: int        # user-visible requests on this route
    bad: int

    @property
    def error_rate(self) -> float:
        return _ratio(self.bad, self.total)


@dataclass(frozen=True)
class IndicatorResult:
    service: str | None
    raw_total: int
    raw_bad: int
    total: int
    bad: int
    rules: tuple[RuleOutcome, ...]
    included: tuple[tuple[datetime, bool], ...]   # (ts, bad) of user-visible requests
    routes: tuple[RouteCount, ...] = ()           # user-visible counts per route

    @property
    def good(self) -> int:
        return self.total - self.bad

    @property
    def excluded(self) -> int:
        return self.raw_total - self.total

    @property
    def error_rate(self) -> float:
        return _ratio(self.bad, self.total)

    @property
    def sli(self) -> float:
        return 1.0 - self.error_rate

    @property
    def raw_error_rate(self) -> float:
        return _ratio(self.raw_bad, self.raw_total)


def compute_indicator(observations: Iterable[Any], rules: list[ExclusionRule],
                      service: str | None = None) -> IndicatorResult:
    rows = [o for o in observations if service is None or getattr(o, "service", None) == service]
    n_rules = len(rules)
    enabled = [r.enabled for r in rules]
    matched = [0] * n_rules
    matched_bad = [0] * n_rules
    removed = [0] * n_rules
    # Counterfactual totals per rule (flip only that rule).
    cf_total = [0] * n_rules
    cf_bad = [0] * n_rules

    raw_bad = total = bad = 0
    included: list[tuple[datetime, bool]] = []
    by_route: dict[str, list[int]] = {}
    for obs in rows:
        bad_obs = is_bad(obs)
        raw_bad += bad_obs
        hits = [r.matches(obs) for r in rules]
        active_hits = [h and e for h, e in zip(hits, enabled, strict=True)]
        n_active = sum(active_hits)
        if n_active == 0:
            total += 1
            bad += bad_obs
            included.append((obs.ts, bad_obs))
            counts = by_route.setdefault(str(getattr(obs, "route", "") or "(none)"), [0, 0])
            counts[0] += 1
            counts[1] += bad_obs
        for i in range(n_rules):
            if hits[i]:
                matched[i] += 1
                matched_bad[i] += bad_obs
            if active_hits[i]:
                removed[i] += 1
            # Would the request be counted if rule i were flipped?
            others = n_active - (1 if active_hits[i] else 0)
            flipped_hit = hits[i] and not enabled[i]
            if others == 0 and not flipped_hit:
                cf_total[i] += 1
                cf_bad[i] += bad_obs

    outcomes = tuple(
        RuleOutcome(
            rule_id=r.id,
            enabled=r.enabled,
            explanation=r.explain(removed[i] if r.enabled else matched[i])
            + ("" if r.enabled else " (rule disabled; would remove)"),
            matched=matched[i],
            matched_bad=matched_bad[i],
            removed=removed[i],
            sli_without_rule=1.0 - _ratio(cf_bad[i], cf_total[i]),
        )
        for i, r in enumerate(rules)
    )
    return IndicatorResult(
        service=service,
        raw_total=len(rows),
        raw_bad=raw_bad,
        total=total,
        bad=bad,
        rules=outcomes,
        included=tuple(included),
        routes=tuple(RouteCount(r, t, b) for r, (t, b) in sorted(by_route.items())),
    )
