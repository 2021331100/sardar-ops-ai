"""R3: blast radius, internal vs user-visible split, amplification and severity.

Built on an SloEvaluation (R1) so both use the same stored data and configuration.
Everything scenario-specific comes from the fixture context and metric series.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sardar.domain.impact.amplification import Amplification, measure_amplification
from sardar.domain.impact.graph import DependencyGraph
from sardar.domain.impact.pods import ReplicaSummary, replica_health
from sardar.domain.impact.severity import SeverityDecision, decide_severity
from sardar.domain.slo.evaluate import SloEvaluation
from sardar.domain.slo.indicator import RouteCount


@dataclass(frozen=True)
class ImpactSpec:
    subset_rules: tuple[str, ...]          # exclusions whose failures are a subset (canary)
    retry_rules: tuple[str, ...]           # exclusions that remove retried attempts
    retry_total_counter: str
    retry_counter: str
    pod_ready_metric: str
    pod_restarts_metric: str


def parse_impact_spec(raw: dict[str, Any] | None) -> ImpactSpec:
    raw = raw or {}
    counters = raw.get("retry_counters") or {}
    pods = raw.get("pods") or {}
    return ImpactSpec(
        subset_rules=tuple(raw.get("subset_rules") or ()),
        retry_rules=tuple(raw.get("retry_rules") or ()),
        retry_total_counter=str(counters.get("total", "envoy_cluster_upstream_rq_total")),
        retry_counter=str(counters.get("retry", "envoy_cluster_upstream_rq_retry")),
        pod_ready_metric=str(pods.get("ready", "kube_pod_status_ready")),
        pod_restarts_metric=str(pods.get("restarts", "kube_pod_container_status_restarts_total")),
    )


@dataclass(frozen=True)
class ImpactAssessment:
    service: str
    scope: str
    affected_services: tuple[str, ...]
    affected_routes: tuple[RouteCount, ...]
    affected_pods: tuple[str, ...]
    replicas: ReplicaSummary
    user_visible_requests: int
    user_visible_errors: int
    internal_attempts: int
    internal_errors: int
    amplification: Amplification | None
    severity: SeverityDecision
    evidence_series: tuple[str, ...]

    @property
    def user_visible_rate(self) -> float:
        return self.user_visible_errors / self.user_visible_requests if self.user_visible_requests else 0.0

    @property
    def internal_rate(self) -> float:
        return self.internal_errors / self.internal_attempts if self.internal_attempts else 0.0


def assess_impact(evaluation: SloEvaluation, metric_samples: Iterable[Any], context: dict[str, Any],
                  spec: ImpactSpec) -> ImpactAssessment:
    samples = list(metric_samples)
    ind = evaluation.indicator
    service = evaluation.service
    graph = DependencyGraph.from_edge_path(context.get("edge_path"))
    rules = {r.rule_id: r for r in ind.rules}

    retry_removed = sum(rules[r].removed for r in spec.retry_rules if r in rules)
    retry_removed_bad = sum(rules[r].matched_bad for r in spec.retry_rules if r in rules and rules[r].removed)
    attempts = ind.total + retry_removed
    failed_attempts = ind.bad + retry_removed_bad
    amp = measure_amplification(ind.total, ind.bad, attempts, failed_attempts, samples,
                                spec.retry_total_counter, spec.retry_counter)

    replicas = replica_health(service, samples, context, spec.pod_ready_metric, spec.pod_restarts_metric)
    unhealthy = [p.pod for p in replicas.unhealthy]

    subset = {r: rules[r].matched_bad for r in spec.subset_rules if r in rules and rules[r].removed}
    # failures among the removed requests: an exclusion that removes only successes (a health
    # check, say) is not an anomaly and must not open an incident
    other = {r.rule_id: r.matched_bad
             for r in ind.rules
             if r.removed and r.rule_id not in spec.subset_rules and r.rule_id not in spec.retry_rules}
    firing = [(t.tier, t.long_window, t.short_window, t.threshold, t.long.burn or 0.0)
              for t in evaluation.firing_tiers if t.action == "page"]
    decision = decide_severity(
        service=service, page=evaluation.page, firing=firing,
        single_window_burn=evaluation.single_window_burn, low_traffic=evaluation.low_traffic,
        user_visible_bad=ind.bad, user_visible_total=ind.total,
        unhealthy_pods=unhealthy, known_replicas=replicas.known_replicas,
        subset_failures=subset, other_excluded_failures=other,
        on_edge_path=graph.on_edge_path(service) or not graph.edge_services,
    )

    if decision.scope == "service":
        affected_services = tuple(reversed(graph.callers_of(service))) + (service,)
    elif decision.scope == "internal":
        affected_services = (service,)
    else:
        affected_services = ()
    evidence = list(amp.series_ids) if amp else []
    for p in replicas.unhealthy:
        evidence.extend(p.series_ids)
    if evaluation.metric is not None:
        evidence.extend(evaluation.metric.series_ids)

    return ImpactAssessment(
        service=service,
        scope=decision.scope,
        affected_services=affected_services,
        affected_routes=tuple(r for r in ind.routes if r.bad),
        affected_pods=tuple(unhealthy),
        replicas=replicas,
        user_visible_requests=ind.total,
        user_visible_errors=ind.bad,
        internal_attempts=attempts,
        internal_errors=failed_attempts,
        amplification=amp,
        severity=decision,
        evidence_series=tuple(dict.fromkeys(evidence)),
    )
