"""Circuit breaker, bulkhead, retry budget. Owner: Sagor."""

from __future__ import annotations

import pytest

from sardar.adapters.resilience import BreakerOpen, CircuitBreaker, RetryBudget


def test_breaker_opens_after_threshold_then_half_opens():
    t = [0.0]
    cb = CircuitBreaker("llm", failure_threshold=2, reset_seconds=10, now=lambda: t[0])

    def boom():
        raise RuntimeError("down")

    for _ in range(2):
        with pytest.raises(RuntimeError):
            cb.call(boom)
    assert cb.state == "open"
    with pytest.raises(BreakerOpen):
        cb.call(lambda: 1)
    t[0] = 11
    assert cb.state == "half_open"
    assert cb.call(lambda: 42) == 42
    assert cb.state == "closed"


def test_retry_budget_caps_retries():
    rb = RetryBudget(ratio=0.1, min_retries=1)
    for _ in range(10):
        rb.record_request()
    assert rb.try_retry() is True
    assert rb.try_retry() is False
