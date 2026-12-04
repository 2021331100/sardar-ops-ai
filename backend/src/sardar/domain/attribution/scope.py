"""What fired decides which comparison is fair (owner: Omi).

Attribution compares the service's failing share with the period before it. That is the right
test for an availability incident and the wrong one for the others, whose anomaly already says
where the failure is (``Anomaly.kind`` and ``Anomaly.detail``, from Observe):

* ``pod``: the failure is one replica. No configuration change is the cause, and neither is the
  service; the replica is named, from the anomaly and from the records that carry its name.
* ``canary``: the failing calls are tagged with a canary subset. The change that rolled the
  canary out is the cause, not the service.
* ``latency``: requests succeed, slowly. The error rate is the wrong signal; the slow routes and
  the slow spans are the evidence, and availability is said to be unaffected.
* a scoped indicator (``merchant`` and others with a group): the failure is real inside the slice
  even when the service-wide share does not move. A limit cut on one of the service's callees that
  took effect before the slice started failing is the cause by mechanism and timing.

Every value here comes from the anomaly or from the records: no scenario, id or number is typed in.
Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..correlate.labels import normalise_service

_CANARY_KEYS = ("subset", "rollout", "canary", "version_subset", "destination_subset")
_POD_KEYS = ("k8s.pod.name", "k8s_pod_name", "pod", "pod_name", "msg.pod", "msg.pod_name", "msg.k8s.pod.name")
_ERROR_LEVELS = {"ERROR", "FATAL", "CRITICAL"}


@dataclass(frozen=True)
class Scope:
    kind: str | None = None  # availability | latency | merchant | pod | canary | no_data
    service: str | None = None
    group: str | None = None  # the slice the indicator is about (a merchant, a route)
    detail: dict = field(default_factory=dict)

    @property
    def firing(self) -> bool:
        """The anomaly's own indicator crossed its threshold (it is why the incident exists)."""
        d = self.detail
        if d.get("page"):
            return True
        try:
            return float(d.get("long_burn") or d.get("short_burn") or 0) >= float(d.get("threshold") or float("inf"))
        except (TypeError, ValueError):
            return False

    @property
    def reason(self) -> str:
        return str(self.detail.get("severity_reason") or "").strip()


def scope_from(kind: str | None, detail: dict | None, signature: str | None, service: str | None) -> Scope:
    """From the anomaly when the pipeline has it; from the incident signature on a retry."""
    detail = dict(detail or {})
    if kind is None and signature:
        parts = signature.split(":")
        if len(parts) >= 3:
            kind = parts[2]
            if len(parts) >= 4 and not detail.get("group"):
                detail["group"] = ":".join(parts[3:])
    return Scope(kind=kind, service=normalise_service(service) if service else None,
                 group=detail.get("group") or None, detail=detail)


# ------------------------------------------------------------------ pod
def failing_pods(scope: Scope, spans: list[Any], logs: list[Any]) -> list[str]:
    pods = [str(p) for p in scope.detail.get("affected_pods") or [] if p]
    for sp in spans:
        if str(getattr(sp, "status_code", "")).upper() == "ERROR":
            pods += [str(sp.attributes[k]) for k in _POD_KEYS if sp.attributes.get(k)]
    for line in logs:
        if str(line.level).upper() in _ERROR_LEVELS:
            pods += [str(line.attrs[k]) for k in _POD_KEYS if line.attrs.get(k)]
    return list(dict.fromkeys(pods))


def pod_records(pods: list[str], spans: list[Any], logs: list[Any]) -> tuple[list[str], list[str], str | None]:
    """Log and span ids that name one of the pods, and the reason a log gives for it (e.g. CrashLoopBackOff)."""
    log_ids, span_ids, why = [], [], None
    for line in logs:
        named = any(str(line.attrs.get(k)) in pods for k in _POD_KEYS) or any(p in line.message for p in pods)
        if named:
            log_ids.append(line.id)
            if why is None:
                reason = line.attrs.get("reason") or line.attrs.get("msg.reason")
                text = line.attrs.get("msg.msg") or line.attrs.get("text") or line.attrs.get("msg")
                why = ": ".join(str(x) for x in (reason, text) if x) or None
    for sp in spans:
        if any(str(sp.attributes.get(k)) in pods for k in _POD_KEYS):
            span_ids.append(sp.id)
    return log_ids, span_ids, why


# ------------------------------------------------------------------ canary
def is_canary(attrs: dict) -> bool:
    return any(str(attrs.get(k) or "").lower() == "canary" for k in _CANARY_KEYS)


def canary_records(failing_span_ids: list[str], spans: list[Any], logs: list[Any]) -> tuple[bool, list[str], list[str]]:
    """(every failing call is on a canary subset, canary span ids, canary log ids)."""
    by_id = {s.id: s for s in spans}
    failing = [by_id[i] for i in failing_span_ids if i in by_id]
    tagged = [s.id for s in spans if is_canary(s.attributes) and str(s.status_code).upper() == "ERROR"]
    logs_tagged = [x.id for x in logs if is_canary(x.attrs) and str(x.level).upper() in _ERROR_LEVELS]
    all_canary = bool(failing) and all(is_canary(s.attributes) for s in failing)
    return all_canary, tagged, logs_tagged


def canary_changes(changes: list[Any], callee: str | None, window_end: datetime) -> list[Any]:
    """Changes to a canary subset of the callee that took effect by the end of the window, newest first."""
    out = []
    for ch in changes:
        text = f"{ch.object_name or ''} {ch.field or ''} {ch.path or ''}".lower()
        if "canary" not in text or not ch.field:
            continue
        target = normalise_service(str(ch.object_name or "").replace("-canary", ""))
        if callee is not None and target != callee:
            continue
        when = ch.synced_at or ch.at
        if when is not None and when > window_end:
            continue
        out.append(ch)
    return sorted(out, key=lambda c: (c.synced_at or c.at).timestamp() if (c.synced_at or c.at) else 0.0,
                  reverse=True)


# ------------------------------------------------------------------ latency
def latency_threshold_ms(scope: Scope) -> float | None:
    for key in ("sli_id", "indicator", "threshold_ms"):
        m = re.search(r"(\d+(?:\.\d+)?)\s*ms", str(scope.detail.get(key) or ""))
        if m:
            return float(m.group(1))
    return None


def _increase(values: list[float | None]) -> float:
    total, last = 0.0, None
    for v in values:
        if v is None:
            continue
        if last is not None:
            total += v - last if v >= last else v
        last = v
    return total


def _le(labels: dict) -> float | None:
    raw = str(labels.get("le", ""))
    if raw in ("+Inf", "Inf", "inf"):
        return float("inf")
    try:
        return float(raw)
    except ValueError:
        return None


def slow_routes(series: list[Any], threshold: float | None, points: int, bucket_name: str) -> list[dict]:
    """Routes whose share of requests under the threshold fell in the window, from histogram buckets."""
    groups: dict[tuple, dict[float, Any]] = {}
    for s in series:
        if s.name != bucket_name:
            continue
        le = _le(s.labels)
        if le is None:
            continue
        key = tuple(sorted((k, str(v)) for k, v in s.labels.items() if k != "le"))
        groups.setdefault(key, {})[le] = s
    out = []
    for key, buckets in groups.items():
        total = buckets.get(float("inf"))
        finite = sorted(b for b in buckets if b != float("inf"))
        if total is None or not finite:
            continue
        le = next((b for b in finite if threshold is not None and b >= threshold), finite[0] if threshold is None else None)
        if le is None:
            continue
        under, every = buckets[le].values, total.values
        if len(every) <= 2 * (points + 1):
            continue
        w_all, w_under = _increase(every[-(points + 1):]), _increase(under[-(points + 1):])
        b_all, b_under = _increase(every[:-points]), _increase(under[:-points])
        if w_all <= 0 or b_all <= 0:
            continue
        now, before = w_under / w_all, b_under / b_all
        if before - now >= 0.01:
            labels = dict(key)
            out.append({"route": labels.get("route") or labels.get("http_route") or "(all routes)",
                        "service": normalise_service(labels.get("destination_service")) or labels.get("service"),
                        "le": le, "before": before, "now": now, "metric_ids": [total.samples[-1].id]})
    return sorted(out, key=lambda r: r["now"] - r["before"])


def slow_spans(spans: list[Any], threshold: float | None) -> list[dict]:
    """SERVER spans at or over the threshold, grouped by service and route."""
    if threshold is None:
        return []
    groups: dict[tuple[str, str], dict] = {}
    for sp in spans:
        try:
            ms = float(sp.attributes.get("duration_ms"))
        except (TypeError, ValueError):
            continue
        if ms < threshold or str(sp.kind).upper() != "SERVER":
            continue
        route = str(sp.attributes.get("http.route") or sp.attributes.get("span.name") or "")
        g = groups.setdefault((normalise_service(sp.service) or sp.service, route),
                              {"ids": [], "max_ms": 0.0, "codes": set()})
        g["ids"].append(sp.id)
        g["max_ms"] = max(g["max_ms"], ms)
        code = sp.attributes.get("http.response.status_code") or sp.attributes.get("http.status_code")
        if code is not None:
            g["codes"].add(str(code))
    return [{"service": s, "route": r, **g} for (s, r), g in sorted(groups.items())]


# ------------------------------------------------------------------ scoped indicator (merchant, route)
def slice_onset(series: list[Any], group: str | None) -> datetime | None:
    """When the slice started failing: the first rise of a failing counter labelled with the group."""
    if not group:
        return None
    first: datetime | None = None
    for s in series:
        if group not in {str(v) for v in s.labels.values()}:
            continue
        outcome = str(s.labels.get("outcome") or s.labels.get("status") or "").lower()
        code = str(s.labels.get("response_code") or s.labels.get("code") or "")
        if outcome not in ("error", "failure", "failed") and not code.startswith("5"):
            continue
        last = None
        for sample in s.samples:
            v = sample.value
            if v is None:
                continue
            if last is not None and v > last:
                at = sample.window_end
                first = at if first is None or at < first else first
                break
            last = v
    return first


def callees_of(service: str | None, series: list[Any], spans: list[Any], counter: str) -> set[str]:
    """Services the failing service calls: source-reported request counters and its CLIENT spans."""
    out: set[str] = set()
    if service is None:
        return out
    for s in series:
        if s.name != counter or str(s.labels.get("reporter", "")).lower() not in ("source", "waypoint"):
            continue
        src = normalise_service(s.labels.get("source_workload") or s.labels.get("source_app"))
        if src in (service, None):
            dest = normalise_service(s.labels.get("destination_service"))
            if dest and dest != service:
                out.add(dest)
    for sp in spans:
        if str(sp.kind).upper() == "CLIENT" and normalise_service(sp.service) == service:
            dest = normalise_service(sp.attributes.get("server.address") or sp.attributes.get("peer.service"))
            if dest and dest != service:
                out.add(dest)
    return out


# ------------------------------------------------------------------ a value the upstream rejected
def rejected_values(changes: list[Any], logs: list[Any]) -> dict[str, str]:
    """change id -> log id, when the changed object's own error log names the field and the value it set.

    An invalid value can crash the upstream (its hosts are then ejected, or it returns errors); the
    upstream's log naming ``field=value`` ties the failure to the change that set that value.
    """
    out: dict[str, str] = {}
    for ch in changes:
        if not ch.field or ch.current is None or not ch.object_name:
            continue
        leaf = str(ch.field).split(".")[-1].split("[")[0]
        pattern = re.compile(rf"\b{re.escape(leaf)}\s*[=:]\s*\"?{re.escape(str(ch.current))}\b")
        target = normalise_service(ch.object_name)
        when = ch.synced_at or ch.at
        for line in logs:
            if normalise_service(line.service) != target or str(line.level).upper() not in _ERROR_LEVELS:
                continue
            if when is not None and line.ts is not None and line.ts < when:
                continue
            if pattern.search(line.message):
                out[ch.id] = line.id
                break
    return out
