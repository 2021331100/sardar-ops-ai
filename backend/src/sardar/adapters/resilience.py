"""Resilience helpers for every outbound adapter (statement §19). Owner: Sagor.

CircuitBreaker, Bulkhead and RetryBudget. Milon and Omi wrap their adapters with these; breaker state is
reported on /api/platform/status. All are thread-safe and take an injectable time source for tests.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


class BreakerOpen(Exception):
    """Raised instead of calling the wrapped function while the breaker is open."""


class CircuitBreaker:
    CLOSED, OPEN, HALF_OPEN = "closed", "open", "half_open"

    def __init__(self, name: str, failure_threshold: int = 3, reset_seconds: float = 30.0,
                 now: Callable[[], float] = time.monotonic) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.reset_seconds = reset_seconds
        self._now = now
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None

    @property
    def state(self) -> str:
        with self._lock:
            return self._state_locked()

    def _state_locked(self) -> str:
        if self._opened_at is None:
            return self.CLOSED
        if self._now() - self._opened_at >= self.reset_seconds:
            return self.HALF_OPEN
        return self.OPEN

    def call(self, fn: Callable[..., T], *args, **kwargs) -> T:
        with self._lock:
            if self._state_locked() == self.OPEN:
                raise BreakerOpen(f"circuit breaker '{self.name}' is open")
        try:
            result = fn(*args, **kwargs)
        except Exception:
            self.record_failure()
            raise
        self.record_success()
        return result

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.failure_threshold or self._state_locked() == self.HALF_OPEN:
                self._opened_at = self._now()

    def snapshot(self) -> dict:
        with self._lock:
            return {"name": self.name, "state": self._state_locked(), "failures": self._failures}


class BulkheadFull(Exception):
    """Raised when a bulkhead has no free slot."""


class Bulkhead:
    def __init__(self, name: str, max_concurrent: int = 4) -> None:
        self.name = name
        self.max_concurrent = max_concurrent
        self._sem = threading.BoundedSemaphore(max_concurrent)

    def call(self, fn: Callable[..., T], *args, **kwargs) -> T:
        if not self._sem.acquire(blocking=False):
            raise BulkheadFull(f"bulkhead '{self.name}' is full ({self.max_concurrent} in flight)")
        try:
            return fn(*args, **kwargs)
        finally:
            self._sem.release()


class RetryBudget:
    """Allow retries only while retries <= ratio * requests (plus a small floor), so retries cannot amplify load."""

    def __init__(self, ratio: float = 0.2, min_retries: int = 3) -> None:
        self.ratio = ratio
        self.min_retries = min_retries
        self._lock = threading.Lock()
        self._requests = 0
        self._retries = 0

    def record_request(self) -> None:
        with self._lock:
            self._requests += 1

    def try_retry(self) -> bool:
        with self._lock:
            if self._retries < max(self.min_retries, self.ratio * self._requests):
                self._retries += 1
                return True
            return False


# ---------------------------------------------------------------- shared registry (step 4)
# Adapters ask for a breaker by name so every instance of an adapter shares one breaker per process, and
# /api/platform/status can list them all. Names: "reasoning.llm", "metrics.prometheus", "logs.loki" ...

_breakers: dict[str, CircuitBreaker] = {}
_registry_lock = threading.Lock()


def breaker(name: str, failure_threshold: int = 3, reset_seconds: float = 30.0) -> CircuitBreaker:
    with _registry_lock:
        if name not in _breakers:
            _breakers[name] = CircuitBreaker(name, failure_threshold, reset_seconds)
        return _breakers[name]


def breaker_snapshots() -> list[dict]:
    with _registry_lock:
        items = list(_breakers.values())
    return [b.snapshot() for b in sorted(items, key=lambda b: b.name)]


def reset_registry() -> None:
    """Tests only."""
    with _registry_lock:
        _breakers.clear()
