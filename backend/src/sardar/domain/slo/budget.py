"""Error budget (R1): the failure allowance an objective implies over its window.

Budget is charged on user-visible bad requests only, never on internal attempts (scenario D).
"""
from __future__ import annotations

from dataclasses import dataclass

SECONDS_PER_DAY = 86_400


@dataclass(frozen=True)
class ErrorBudget:
    objective: float
    window_days: int
    expected_requests: float    # requests the window is expected to serve
    total: float                # allowed bad requests = (1 - objective) * expected_requests
    consumed: float             # user-visible bad requests charged
    remaining_ratio: float      # 1.0 = untouched, 0.0 = exhausted (never negative)

    @property
    def consumed_ratio(self) -> float:
        return self.consumed / self.total if self.total else 0.0


def error_budget(objective: float, window_days: int, requests_per_second: float, consumed_bad: float) -> ErrorBudget:
    expected = requests_per_second * SECONDS_PER_DAY * window_days
    total = (1.0 - objective) * expected
    if total:
        remaining = max(0.0, 1.0 - consumed_bad / total)
    else:
        # no expected traffic (a Part II run, or a fixture without requests_per_second): nothing was
        # allowed, so nothing charged leaves the budget untouched and any charge exhausts it
        remaining = 0.0 if consumed_bad else 1.0
    return ErrorBudget(
        objective=objective,
        window_days=window_days,
        expected_requests=expected,
        total=total,
        consumed=float(consumed_bad),
        remaining_ratio=remaining,
    )
