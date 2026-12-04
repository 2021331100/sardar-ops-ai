"""Failure-mode classification: every 5xx/429 by ``response_flags x reporter``.

Rules, not the model, make this decision. The LLM is only asked about log lines
these rules cannot read (``classify_log`` task); its answer still passes the
output guardrail before it is used.

Reading used (statement section 17, errata #2, #7, #8):
  * UO  at the caller's sidecar (reporter=source) is a client-side pool / pending
    overflow. ``upstream_rq_pending_overflow`` counts the 503s; ``upstream_cx_overflow``
    is the earlier queueing signal.
  * UH  is the caller's outlier detection: no healthy host left (503).
  * UT / 504 is a deadline exceeded.
  * URX is retry / attempt exhaustion.
  * RL / 429 is the local rate limiter (x-envoy-ratelimited).
  * UC  is upstream connection termination.
  * A 5xx with no flag (``-``) is the upstream's own error; it is a genuine upstream
    failure only when the destination reporter also saw the 5xx.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

POOL_OVERFLOW = "pool_overflow"
HOST_EJECTION = "host_ejection"
DEADLINE = "deadline"
RETRY_EXHAUSTED = "retry_exhausted"
RATE_LIMITED = "rate_limited"
UPSTREAM_RESET = "upstream_reset"
UPSTREAM_ERROR = "upstream_error"
NONE = "none"
UNKNOWN = "unknown"

# flag -> (mode, explanation, distinguishing metrics). Order = precedence when a
# record carries several flags: the limit we configured beats the generic symptom.
_FLAG_RULES: list[tuple[str, str, str, tuple[str, ...]]] = [
    ("RL", RATE_LIMITED, "local rate limiter shed the request (x-envoy-ratelimited)",
     ("envoy_http_local_rate_limited",)),
    ("UO", POOL_OVERFLOW, "caller sidecar refused: connection pool / pending queue overflow",
     ("envoy_cluster_upstream_rq_pending_overflow", "envoy_cluster_upstream_cx_overflow",
      "envoy_cluster_upstream_rq_active_overflow")),
    ("UH", HOST_EJECTION, "no healthy upstream host: outlier detection ejected hosts",
     ("envoy_cluster_outlier_detection_ejections_active",)),
    ("UT", DEADLINE, "upstream request timeout: the route deadline was exceeded", ()),
    ("URX", RETRY_EXHAUSTED, "retry / attempt limit reached", ("envoy_cluster_upstream_rq_retry_overflow",)),
    ("UC", UPSTREAM_RESET, "upstream connection termination", ()),
]

_SOURCE_REPORTERS = {"source", "client", "waypoint"}


@dataclass(frozen=True)
class FailureClass:
    mode: str
    flag: str | None
    reporter: str | None
    explanation: str
    distinguishing_metrics: tuple[str, ...] = ()

    @property
    def is_mesh_limit(self) -> bool:
        """True when the failure comes from a limit configured in the mesh."""
        return self.mode in {POOL_OVERFLOW, HOST_EJECTION, DEADLINE, RETRY_EXHAUSTED, RATE_LIMITED}


def _flags(raw: str | None) -> list[str]:
    if raw is None:
        return []
    return [f.strip().upper() for f in re.split(r"[,\s]+", str(raw)) if f.strip() and f.strip() != "-"]


def _status(raw: int | str | None) -> int | None:
    if raw is None or raw == "":
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def classify(status: int | str | None, response_flags: str | None, reporter: str | None = None) -> FailureClass:
    """Classify one response by its status, Envoy response flags and reporter."""
    code = _status(status)
    flags = _flags(response_flags)
    rep = (reporter or "").strip().lower() or None

    for flag, mode, why, metrics in _FLAG_RULES:
        if flag in flags:
            return FailureClass(mode, flag, rep, why, metrics)

    if code == 429:
        return FailureClass(RATE_LIMITED, None, rep, "429 without RL flag: treated as rate limiting",
                            ("envoy_http_local_rate_limited",))
    if code == 504:
        return FailureClass(DEADLINE, None, rep, "504 gateway timeout: deadline exceeded", ())
    if code is not None and 500 <= code <= 599:
        return FailureClass(UPSTREAM_ERROR, None, rep,
                            f"{code} with no response flag: the upstream returned the error itself", ())
    if code is not None and code < 400:
        return FailureClass(NONE, None, rep, "not a failure", ())
    return FailureClass(UNKNOWN, flags[0] if flags else None, rep, "no rule matches this response", ())


# Text of Envoy's default access-log / proxy-library messages -> flag. Only wording with one meaning is
# here. "connection termination" is not: it can be the mesh's circuit breaker closing the connection or the
# upstream crashing (statement section 7), so it is left to the model reader (``model_reading.read_logs``).
# The structured UC response flag is still mapped by the flag table above.
_TEXT_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"reset reason:\s*overflow|pending.*overflow|upstream_cx_overflow", re.IGNORECASE), "UO"),
    (re.compile(r"no healthy upstream", re.IGNORECASE), "UH"),
    (re.compile(r"upstream request timeout|deadline exceeded", re.IGNORECASE), "UT"),
    (re.compile(r"local_rate_limited|x-envoy-ratelimited|rate limited", re.IGNORECASE), "RL"),
    (re.compile(r"retry.*(overflow|exhausted)|max retries", re.IGNORECASE), "URX"),
]


def expected_metrics(mode: str | None) -> tuple[str, ...]:
    """Distinguishing metrics a failure mode should leave behind (empty when none is known)."""
    for _flag, rule_mode, _why, metrics in _FLAG_RULES:
        if rule_mode == mode:
            return metrics
    return ()


def flag_from_log_text(text: str | None) -> str | None:
    """Infer a response flag from an unstructured proxy log message.

    Returns ``None`` when no rule recognises the text; the caller then asks the
    Reasoning port (``classify_log``) and records the result as model-produced.
    """
    if not text:
        return None
    for pattern, flag in _TEXT_RULES:
        if pattern.search(text):
            return flag
    return None


@dataclass
class ModeTally:
    """Counts of failures by mode, split by reporter."""

    by_mode: dict[str, int] = field(default_factory=dict)
    by_mode_reporter: dict[tuple[str, str], int] = field(default_factory=dict)
    # (mode, reporter) -> position of its first failure in the window, when the data is ordered
    onset: dict[tuple[str, str], int] = field(default_factory=dict)

    def add(self, fc: FailureClass, count: int = 1, at: int | None = None) -> None:
        if fc.mode in (NONE,):
            return
        self.by_mode[fc.mode] = self.by_mode.get(fc.mode, 0) + count
        key = (fc.mode, fc.reporter or "unknown")
        self.by_mode_reporter[key] = self.by_mode_reporter.get(key, 0) + count
        if at is not None:
            self.onset[key] = min(at, self.onset.get(key, at))

    def _first(self, mode: str, reporters: set[str] | None = None) -> int | None:
        times = [t for (m, r), t in self.onset.items() if m == mode and (reporters is None or r in reporters)]
        return min(times) if times else None

    def limit_came_first(self) -> bool:
        """The caller's sidecar refused (UO at a source reporter) before the upstream returned 503s itself.

        The application errors that follow are the aftermath of the limit (retries keep the upstream
        overloaded after the limit is gone), not an independent upstream failure.
        """
        if not self.genuine_upstream_error():
            return False
        overflow = self._first(POOL_OVERFLOW, _SOURCE_REPORTERS)
        upstream = self._first(UPSTREAM_ERROR)
        return overflow is not None and upstream is not None and overflow < upstream

    def dominant(self) -> str | None:
        if not self.by_mode:
            return None
        if self.limit_came_first():
            return POOL_OVERFLOW
        return max(self.by_mode.items(), key=lambda kv: (kv[1], kv[0]))[0]

    def genuine_upstream_error(self) -> bool:
        """5xx without flags seen at *both* a source-side and the destination reporter."""
        reps = {r for (m, r) in self.by_mode_reporter if m == UPSTREAM_ERROR}
        return "destination" in reps and bool(reps & _SOURCE_REPORTERS)

    def discriminator(self) -> str | None:
        """Plain-language discriminator between a mesh limit and an application failure."""
        overflow_src = sum(v for (m, r), v in self.by_mode_reporter.items()
                           if m == POOL_OVERFLOW and r in _SOURCE_REPORTERS)
        if overflow_src and self.limit_came_first():
            return ("UO at reporter=source (mesh limit) came first; application 503 at both reporters followed it "
                    "(the upstream stayed overloaded after the limit)")
        if overflow_src and self.genuine_upstream_error():
            return "UO at reporter=source (mesh limit) and application 503 at both reporters (upstream error) are both present"
        if overflow_src:
            return "UO at reporter=source: the caller's sidecar refused the request; the upstream never saw it"
        if self.genuine_upstream_error():
            return "503 with no flag at both reporters: the upstream itself returned the error"
        return None
