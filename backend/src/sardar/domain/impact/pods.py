"""Replica health from metric series (scenario E: one pod in CrashLoopBackOff).

A pod belongs to a service when the scenario context lists it under that service; when the
context has no pod list, a ``<service>-`` name prefix is used and the result says so.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PodHealth:
    pod: str
    ready: bool | None
    restarts: float | None
    series_ids: tuple[str, ...]

    @property
    def unhealthy(self) -> bool:
        return self.ready is False

    def describe(self) -> str:
        parts = ["not ready" if self.ready is False else "ready" if self.ready else "readiness unknown"]
        if self.restarts:
            parts.append(f"{int(self.restarts)} restarts")
        return f"{self.pod} ({', '.join(parts)})"


@dataclass(frozen=True)
class ReplicaSummary:
    service: str
    pods: tuple[PodHealth, ...]
    known_replicas: int            # from the context pod list, or the pods seen in metrics
    membership: str                # "context" | "name prefix"

    @property
    def unhealthy(self) -> tuple[PodHealth, ...]:
        return tuple(p for p in self.pods if p.unhealthy)


def replica_health(service: str, metric_samples: Iterable[Any], context: dict[str, Any],
                   ready_metric: str, restarts_metric: str) -> ReplicaSummary:
    listed = (context.get("pods") or {}).get(service)
    membership = "context" if listed else "name prefix"

    def belongs(pod: str) -> bool:
        return pod in listed if listed else pod.startswith(f"{service}-")

    ready: dict[str, tuple[float, str]] = {}
    restarts: dict[str, tuple[float, str]] = {}
    for s in metric_samples:
        pod = (s.labels or {}).get("pod")
        if not pod or s.value is None or not belongs(pod):
            continue
        if s.name == ready_metric:
            ready[pod] = (s.value, s.id)
        elif s.name == restarts_metric:
            restarts[pod] = (s.value, s.id)

    names = sorted(set(listed or []) | set(ready) | set(restarts))
    pods = tuple(
        PodHealth(
            pod=name,
            ready=None if name not in ready else ready[name][0] >= 1,
            restarts=restarts[name][0] if name in restarts else None,
            series_ids=tuple(x[1] for x in (ready.get(name), restarts.get(name)) if x),
        )
        for name in names
    )
    return ReplicaSummary(service, pods, len(names), membership)
