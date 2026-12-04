"""The platform's three alerts (statement §14B, R13). Owner: Sagor. Standard library only.

Each alert has a condition, an observation window and a recovery condition. evaluate() is pure: it reads a
PlatformSnapshot and returns one AlertReading per alert. The app layer stores the readings; a change of
state (clear -> firing, firing -> clear) is recorded as alert_fired / alert_cleared.

1. sli_page_burn     - an open incident's latest SLI report pages (multiwindow burn over the page threshold,
                       Milon's SliReport.page). Recovers when no open incident pages any more.
2. worker_stall      - dead-man's switch: no worker heartbeat within `stall_after_seconds`, or the oldest
                       queued job is older than `queue_age_seconds`. Recovers when both are back under.
3. controller_revert - a self-healing controller reverted a platform action (action_failed or
                       saga_compensated with reason "controller_revert") within `revert_window_seconds`.
                       Recovers when no such revert is left in the window.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sardar.domain.types import Incident, Status

CONTROLLER_REVERT = "controller_revert"


@dataclass(frozen=True)
class AlertThresholds:
    stall_after_seconds: float = 15.0
    queue_age_seconds: float = 60.0
    revert_window_seconds: float = 900.0


@dataclass(frozen=True)
class AlertRule:
    name: str
    condition: str
    window: str
    recovery: str


@dataclass(frozen=True)
class AlertReading:
    rule: AlertRule
    firing: bool
    value: float | None
    evidence: dict


@dataclass
class PlatformSnapshot:
    now: datetime
    open_incidents: list[Incident]
    worker_heartbeat_age: float | None  # None: the worker never wrote a heartbeat
    oldest_job_age: float
    queue_depth: int
    reverts: list[dict] = field(default_factory=list)  # {event_id, incident_id, ts, type, payload}


def rules(t: AlertThresholds) -> list[AlertRule]:
    return [
        AlertRule(
            "sli_page_burn",
            "an open incident's SLI report pages: burn rate over the page threshold in both the long and the "
            "short window of a tier (config/slo.yaml)",
            "the tier windows of each SLI report (for example 1h long / 5m short)",
            "no open incident pages any more (burn back under the threshold, or the incident is resolved)",
        ),
        AlertRule(
            "worker_stall",
            f"no worker heartbeat for more than {t.stall_after_seconds:g} s, or the oldest queued job is older "
            f"than {t.queue_age_seconds:g} s",
            "evaluated every 10 s on the latest heartbeat and the outbox",
            f"heartbeat younger than {t.stall_after_seconds:g} s and oldest queued job younger than "
            f"{t.queue_age_seconds:g} s",
        ),
        AlertRule(
            "controller_revert",
            "a self-healing controller reverted a platform action (action_failed / saga_compensated with "
            f"reason {CONTROLLER_REVERT})",
            f"the last {t.revert_window_seconds:g} s",
            f"no controller revert in the last {t.revert_window_seconds:g} s",
        ),
    ]


def _page_burn(rule: AlertRule, snap: PlatformSnapshot) -> AlertReading:
    paging = []
    for inc in snap.open_incidents:
        if inc.status is Status.RESOLVED or inc.sli is None or not inc.sli.page:
            continue
        tiers = [
            {"tier": t.tier, "long_window": t.long_window, "short_window": t.short_window, "threshold": t.threshold,
             "long_burn": t.long_burn, "short_burn": t.short_burn}
            for t in inc.sli.tiers if t.firing
        ]
        paging.append({"incident_id": inc.id, "service": inc.service, "run_id": inc.run_id, "tiers": tiers,
                       "budget_remaining_ratio": inc.sli.budget_remaining_ratio})
    burns = [t["long_burn"] for p in paging for t in p["tiers"] if t["long_burn"] is not None]
    return AlertReading(rule, bool(paging), max(burns) if burns else (1.0 if paging else 0.0),
                        {"paging_incidents": paging})


def _worker_stall(rule: AlertRule, snap: PlatformSnapshot, t: AlertThresholds) -> AlertReading:
    age = snap.worker_heartbeat_age
    no_beat = age is None or age > t.stall_after_seconds
    queue_old = snap.oldest_job_age > t.queue_age_seconds
    reasons = []
    if age is None:
        reasons.append("no worker heartbeat recorded")
    elif no_beat:
        reasons.append(f"last worker heartbeat {age:.0f} s ago")
    if queue_old:
        reasons.append(f"oldest queued job waiting {snap.oldest_job_age:.0f} s ({snap.queue_depth} queued)")
    value = max(age if age is not None else float("inf"), snap.oldest_job_age)
    return AlertReading(rule, no_beat or queue_old, None if value == float("inf") else round(value, 1),
                        {"heartbeat_age_seconds": age, "oldest_job_age_seconds": snap.oldest_job_age,
                         "queue_depth": snap.queue_depth, "reasons": reasons})


def _controller_revert(rule: AlertRule, snap: PlatformSnapshot, t: AlertThresholds) -> AlertReading:
    hits = [
        r for r in snap.reverts
        if (r.get("payload") or {}).get("reason") == CONTROLLER_REVERT
        and (snap.now - r["ts"]).total_seconds() <= t.revert_window_seconds
    ]
    return AlertReading(rule, bool(hits), float(len(hits)),
                        {"reverts": [{k: r.get(k) for k in ("event_id", "incident_id", "ts", "type")}
                                     | {"action_id": (r.get("payload") or {}).get("action_id"),
                                        "controller": (r.get("payload") or {}).get("controller")}
                                     for r in hits]})


def evaluate(snap: PlatformSnapshot, thresholds: AlertThresholds | None = None) -> list[AlertReading]:
    t = thresholds or AlertThresholds()
    page, stall, revert = rules(t)
    return [_page_burn(page, snap), _worker_stall(stall, snap, t), _controller_revert(revert, snap, t)]


# ---------------------------------------------------------------- the platform's own SLO (R13)

@dataclass(frozen=True)
class OwnSloResult:
    name: str
    objective: str
    measured: float | None
    samples: int
    met: bool | None  # None: not enough samples to judge
    method: str


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile (p in 0..100)."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * p // 100))  # ceil(n * p / 100)
    return ordered[int(rank) - 1]


def own_slos(all_statuses: list[int], route_ms: list[float], *, availability_objective: float,
             latency_route: str, latency_p95_ms: float, window: str, min_samples: int = 20) -> list[OwnSloResult]:
    """Availability = non-5xx / all API requests; latency = p95 of `latency_route`, both over `window`."""
    good = sum(1 for s in all_statuses if s < 500)
    avail = good / len(all_statuses) if all_statuses else None
    p95 = percentile(route_ms, 95)
    return [
        OwnSloResult(
            "api_availability", f">= {availability_objective:.1%} of API requests not 5xx over {window}",
            None if avail is None else round(avail, 5), len(all_statuses),
            None if len(all_statuses) < min_samples else avail >= availability_objective,
            "server-side: every /api request through both instances, status from the response, recorded by "
            "middleware into api_requests",
        ),
        OwnSloResult(
            "incidents_latency_p95", f"p95 of GET {latency_route} <= {latency_p95_ms:g} ms over {window}",
            None if p95 is None else round(p95, 1), len(route_ms),
            None if len(route_ms) < min_samples else p95 <= latency_p95_ms,
            "server-side handler time (middleware, monotonic clock), nearest-rank p95; client-side measurement "
            "with concurrency: infra/measure_latency.py",
        ),
    ]
