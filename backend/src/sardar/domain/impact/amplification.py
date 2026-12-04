"""Retry amplification from observed counters (R3, §13 D, errata #4).

Two readings exist and both are reported, each with its label:

* Part I     - internal error rate = failed attempts / user requests (12%);
               amplification = internal rate / user-visible rate (12% / 4% = 3)
* Section 17 - failed attempt rate = failed attempts / all attempts (11.1%);
               attempts per failed request = failed attempts / user-visible failures (3);
               load amplification = upstream_rq_total / (total - retry) (32,400 / 30,000 = 1.08)
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Amplification:
    user_requests: int
    user_failures: int
    attempts: int
    failed_attempts: int
    upstream_total: float | None
    upstream_retry: float | None
    series_ids: tuple[str, ...]

    @property
    def failed_attempt_rate(self) -> float:
        return self.failed_attempts / self.attempts if self.attempts else 0.0

    @property
    def internal_error_rate_part1(self) -> float:
        return self.failed_attempts / self.user_requests if self.user_requests else 0.0

    @property
    def attempts_per_failed_request(self) -> float | None:
        return self.failed_attempts / self.user_failures if self.user_failures else None

    @property
    def load_amplification(self) -> float | None:
        if self.upstream_total is None or self.upstream_retry is None:
            return None
        first_attempts = self.upstream_total - self.upstream_retry
        return self.upstream_total / first_attempts if first_attempts > 0 else None

    def counters(self) -> dict[str, float]:
        out: dict[str, float] = {
            "user_requests": self.user_requests,
            "user_failures": self.user_failures,
            "attempts": self.attempts,
            "failed_attempts": self.failed_attempts,
        }
        if self.upstream_total is not None:
            out["upstream_rq_total"] = self.upstream_total
        if self.upstream_retry is not None:
            out["upstream_rq_retry"] = self.upstream_retry
        return out


def _sum(samples: list[Any], name: str) -> tuple[float | None, list[str]]:
    hits = [s for s in samples if s.name == name and s.value is not None]
    if not hits:
        return None, []
    return float(sum(s.value for s in hits)), [s.id for s in hits]


def measure_amplification(user_requests: int, user_failures: int, attempts: int, failed_attempts: int,
                          metric_samples: Iterable[Any], total_counter: str, retry_counter: str,
                          ) -> Amplification | None:
    """None when there is nothing to amplify: no retried attempts and no retry counters."""
    rows = list(metric_samples)
    total, total_ids = _sum(rows, total_counter)
    retry, retry_ids = _sum(rows, retry_counter)
    if attempts == user_requests and not retry:
        return None
    return Amplification(
        user_requests=user_requests, user_failures=user_failures,
        attempts=attempts, failed_attempts=failed_attempts,
        upstream_total=total, upstream_retry=retry,
        series_ids=tuple(total_ids + retry_ids),
    )
