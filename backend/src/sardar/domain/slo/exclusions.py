"""Exclusion rules as composable specifications (R1).

A rule is built from configuration only. Adding a new rule means adding a config entry;
no code in this module changes. Match keys are an observation field name, optionally
with an operator suffix: ``attempt_number_gt: 1``, ``route_in: [...]``, ``is_canary: true``.
"""
from __future__ import annotations

import operator
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sardar.domain.slo.config import ExclusionSpec

_OPS: dict[str, tuple[Callable[[Any, Any], bool], str]] = {
    "gt": (operator.gt, ">"),
    "ge": (operator.ge, ">="),
    "lt": (operator.lt, "<"),
    "le": (operator.le, "<="),
    "ne": (operator.ne, "!="),
    "in": (lambda a, b: a in b, "in"),
}


@dataclass(frozen=True)
class _Predicate:
    field: str
    op: Callable[[Any, Any], bool]
    symbol: str
    value: Any

    def test(self, obs: Any) -> bool:
        actual = getattr(obs, self.field, None)
        if actual is None:
            return False
        try:
            return bool(self.op(actual, self.value))
        except TypeError:
            return False

    def describe(self) -> str:
        value = str(self.value).lower() if isinstance(self.value, bool) else self.value
        return f"{self.field} {self.symbol} {value}"


def _parse_key(key: str, value: Any) -> _Predicate:
    field, _, suffix = key.rpartition("_")
    if field and suffix in _OPS:
        fn, symbol = _OPS[suffix]
        return _Predicate(field, fn, symbol, value)
    return _Predicate(key, operator.eq, "=", value)


class ExclusionRule:
    """One exclusion: every predicate must hold (AND)."""

    def __init__(self, spec: ExclusionSpec) -> None:
        self.id = spec.id
        self.enabled = spec.enabled
        self._predicates = tuple(_parse_key(k, v) for k, v in spec.match.items())

    def matches(self, obs: Any) -> bool:
        return all(p.test(obs) for p in self._predicates)

    def describe(self) -> str:
        return " and ".join(p.describe() for p in self._predicates)

    def explain(self, count: int) -> str:
        return f"removed {count:,} requests: {self.describe()}"


def build_rules(specs: tuple[ExclusionSpec, ...] | list[ExclusionSpec]) -> list[ExclusionRule]:
    return [ExclusionRule(s) for s in specs]
