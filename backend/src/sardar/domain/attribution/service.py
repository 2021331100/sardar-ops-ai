"""Attribution use case: evidence records in, a contract ``Attribution`` out.

Pure function over the records the ports returned (``Span``, ``LogLine``,
``ChangeEvent``, ``MetricSample``). No I/O and no scenario knowledge: the failure
mode, the callee and the candidates all come from the records themselves.

Every ``EvidenceRef`` names a record id the caller actually received, so the
evidence drawer can open it. When a kind of evidence is missing, the gap is
listed rather than papered over.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime

from ..agent.injection import detect_injection
from ..correlate.join import CorrelationBundle, correlate, dominant
from ..correlate.labels import normalise_service
from ..types import (
    Attribution,
    Candidate,
    ChangeEvent,
    EvidenceKind,
    EvidenceRef,
    LogLine,
    MetricSample,
    RuledOut,
    Span,
)
from .classify import HOST_EJECTION, POOL_OVERFLOW, UPSTREAM_ERROR, expected_metrics, flag_from_log_text
from .profile import FailureProfile, counter_increase, profile_from_calls, profile_from_counters
from .rank import (
    ATTRIBUTED,
    DECLINED,
    NEEDS_CHOICE,
    RankedCandidate,
    RankResult,
    RuledOutChange,
    rank_candidates,
)
from .scope import (
    Scope,
    callees_of,
    canary_changes,
    canary_records,
    failing_pods,
    latency_threshold_ms,
    pod_records,
    rejected_values,
    slice_onset,
    slow_routes,
    slow_spans,
)

REQUEST_COUNTER = "istio_requests_total"
LATENCY_BUCKETS = "istio_request_duration_milliseconds_bucket"
_MODE_FLAG = {
    "pool_overflow": "UO",
    "host_ejection": "UH",
    "deadline": "UT",
    "retry_exhausted": "URX",
    "rate_limited": "RL",
    "upstream_reset": "UC",
}
_MAX_REFS = 5


@dataclass(frozen=True)
class AttributionInputs:
    spans: list[Span]
    logs: list[LogLine]
    changes: list[ChangeEvent]
    metrics: list[MetricSample]
    window_end: datetime
    sources_searched: list[str]
    queries: dict[str, str] = field(default_factory=dict)  # kind -> query text shown with the evidence
    scope: Scope = field(default_factory=Scope)  # what fired: decides which comparison is fair


@dataclass
class AttributionOutcome:
    attribution: Attribution
    bundle: CorrelationBundle
    profile: FailureProfile
    rank: RankResult
    injection: list[tuple[EvidenceRef, list[str]]]  # flagged record, matched patterns


# ------------------------------------------------------------------ metrics
@dataclass
class _Series:
    name: str
    labels: dict[str, str]
    samples: list[MetricSample]

    @property
    def values(self) -> list[float | None]:
        return [s.value for s in self.samples]


def _group_series(metrics: list[MetricSample]) -> list[_Series]:
    groups: dict[tuple, _Series] = {}
    for m in sorted(metrics, key=lambda s: (s.window_start, s.id)):
        key = (m.name, tuple(sorted(m.labels.items())))
        groups.setdefault(key, _Series(m.name, dict(m.labels), [])).samples.append(m)
    return list(groups.values())


def _is_gauge(s: _Series) -> bool:
    return s.labels.get("type") == "gauge" or s.name.endswith("_active")


def _signal_mode(signals: dict[str, float], series: list[_Series]) -> tuple[str, str | None] | None:
    """A mesh signal present in the window without errors above baseline (e.g. partial ejection).

    Returns the mode it points at and the upstream named by the series' cluster label.
    """
    for mode in (HOST_EJECTION, POOL_OVERFLOW):
        for sig in expected_metrics(mode):
            names = [n for n, v in signals.items() if v and sig in n]
            if names:
                cluster = next(
                    (x.labels.get("cluster") for x in series if x.name in names and x.labels.get("cluster")), None
                )
                return mode, normalise_service(cluster)
    return None


def _signals(series: list[_Series], points: int) -> tuple[dict[str, float], dict[str, list[str]]]:
    """Value per metric name: one-sample series as-is, multi-sample series as a counter increase."""
    values: dict[str, float] = {}
    ids: dict[str, list[str]] = {}
    for s in series:
        if s.name == REQUEST_COUNTER:
            continue
        if len(s.samples) == 1:
            v = s.samples[0].value or 0.0
        elif _is_gauge(s):
            v = max((x for x in s.values[-points:] if x is not None), default=0.0)
        else:
            v = counter_increase(s.values[-(points + 1) :])[0]
        values[s.name] = values.get(s.name, 0.0) + v
        if v:
            ids.setdefault(s.name, []).append(s.samples[-1].id)
    return values, ids


# ------------------------------------------------------------------ evidence
def _refs(kind: EvidenceKind, ids: list[str], query: str | None, note: str) -> list[EvidenceRef]:
    seen: list[str] = []
    for i in ids:
        if i and i not in seen:
            seen.append(i)
    return [EvidenceRef(kind=kind, id=i, query=query, note=note) for i in seen[:_MAX_REFS]]


def _mode_logs(logs: list[LogLine], bundle: CorrelationBundle, flag: str | None) -> list[str]:
    joined = [lid for call in bundle.failing_calls for lid in call.log_ids]
    if joined:
        return joined
    out = []
    for line in logs:
        flags = str(line.attrs.get("response_flags") or "")
        if (flag and flag in flags.split(",")) or (flag and flag_from_log_text(line.message) == flag):
            out.append(line.id)
    return out


def _intent(change: ChangeEvent | None) -> tuple[str | None, str | None]:
    if change is None:
        return None, None
    if change.is_emergency or change.change_record:
        ref = change.change_record or "emergency flag"
        return "deliberate_mitigation", f"change is linked to an emergency record ({ref})"
    return "unknown", "no change record or emergency flag; intent needs the reasoning step or a human"


def _narrative(
    verdict: str,
    mode: str | None,
    callee: str | None,
    cause: Candidate | None,
    question: str | None,
    missing: list[str],
) -> str:
    where = callee or "the failing upstream"
    if verdict == ATTRIBUTED and cause is not None:
        return (
            f"Failures to {where} are {mode}. {cause.object_ref} {cause.field} changed "
            f"{cause.previous} -> {cause.current}; {cause.reason}."
        )
    if verdict == NEEDS_CHOICE:
        return question or f"More than one change could explain the {mode} failures to {where}."
    return f"No cause is attributed for the {mode or 'unclassified'} failures to {where}: " + "; ".join(
        missing
    )


def _reverted_by(cause: Candidate, changes: list[ChangeEvent]) -> ChangeEvent | None:
    """A later change on the same object and field that put back the value the cause replaced."""
    caused = next((c for c in changes if c.id == cause.change_event_id), None)
    if caused is None or cause.previous is None:
        return None
    start = caused.synced_at or caused.at
    for ch in sorted(changes, key=lambda c: (c.synced_at or c.at).timestamp() if (c.synced_at or c.at) else 0.0):
        when = ch.synced_at or ch.at
        if (ch.id != caused.id and ch.object_kind == caused.object_kind and ch.object_name == caused.object_name
                and ch.field == caused.field and str(ch.current) == str(cause.previous)
                and when is not None and start is not None and when > start):
            return ch
    return None


# ------------------------------------------------------------------ scope (what fired)
def _attribute_slice(rank: RankResult, scope: Scope, series: list[_Series], inputs: AttributionInputs,
                     callee: str | None, profile: FailureProfile) -> str | None:
    """A scoped indicator fired while the service-wide share did not move. One latent limit cut on a
    callee of the service, in effect before the slice started failing, is the cause; returns its callee."""
    onset = slice_onset(series, scope.group)
    callees = callees_of(scope.service, series, inputs.spans, REQUEST_COUNTER)
    keep, dropped = [], []
    for c in rank.candidates:
        target = normalise_service(c.object_ref.split("/", 1)[-1])
        if callees and target not in callees:
            dropped.append((c, f"{target} is not called by {scope.service}; the failing slice cannot reach it"))
        elif onset is not None and c.at is not None and c.at > onset:
            dropped.append((c, f"took effect after the {scope.group} failures began ({onset.isoformat()})"))
        else:
            keep.append(c)
    if len(keep) != 1:
        return None
    lead = keep[0]
    gap = f"{(onset - lead.at).total_seconds() / 3600:.1f} h before" if onset and lead.at else "before"
    rank.candidates = [replace(lead, rank=1, mechanism=lead.mechanism.replace("latent ", "", 1),
                               reason=(f"lowers a capacity limit on {normalise_service(lead.object_ref.split('/', 1)[-1])}, "
                                       f"which {scope.service} calls; it took effect {gap} the {scope.group} "
                                       "failures began"))]
    rank.ruled_out += [RuledOutChange(c.change_event_id, f"{c.object_ref} {c.field}", why) for c, why in dropped]
    rank.missing_evidence = [m for m in rank.missing_evidence if not m.startswith("no failure above the baseline")]
    rank.question = None
    rank.verdict = ATTRIBUTED
    return normalise_service(lead.object_ref.split("/", 1)[-1])


def _attribute_canary(rank: RankResult, bundle: CorrelationBundle, inputs: AttributionInputs,
                      callee: str | None, notes: list[str]) -> None:
    """Every failing call is on a canary subset: the canary's rollout is the cause, not the service."""
    all_canary, span_ids, log_ids = canary_records(
        [c.client_span_id for c in bundle.failing_calls], inputs.spans, inputs.logs)
    if not all_canary:
        return
    rollouts = canary_changes(inputs.changes, callee, inputs.window_end)
    where = callee or "the upstream"
    notes.append(f"every failing call to {where} is on its canary subset ({len(span_ids)} span(s), "
                 f"{len(log_ids)} log line(s)); stable traffic to {where} does not fail")
    if not rollouts:
        rank.missing_evidence.append(f"no change found that rolled out {where}'s canary subset")
        return
    ch = rollouts[0]
    when = ch.synced_at or ch.at
    cand = RankedCandidate(
        object_ref=f"{ch.object_kind}/{ch.object_name}", field=ch.field, previous=ch.previous, current=ch.current,
        change_event_id=ch.id, sha=ch.sha, source=ch.source, at=when,
        mechanism=f"canary rollout: {ch.field} {ch.previous} -> {ch.current}; only canary-subset calls fail",
        signals_matched=(), co_changes=(), rank=1,
        reason=f"the failing calls are all on {where}'s canary subset, which this change rolled out; "
               f"the stable subset and the service itself are not failing",
    )
    rank.candidates = [cand] + [replace(c, rank=i + 2) for i, c in enumerate(
        c for c in rank.candidates if c.change_event_id != ch.id)]
    rank.ruled_out = [r for r in rank.ruled_out if r.change_event_id != ch.id]
    rank.ruled_out.append(RuledOutChange(None, f"{where} as a whole (stable subset)",
                                         "no failure outside the canary subset"))
    rank.missing_evidence = [m for m in rank.missing_evidence if not m.startswith("cause lies outside the mesh")]
    rank.question = None
    rank.verdict = ATTRIBUTED


def _confine_to_pods(att: Attribution, scope: Scope, inputs: AttributionInputs, q: dict) -> Attribution:
    pods = failing_pods(scope, inputs.spans, inputs.logs)
    if not pods:
        return att
    log_ids, span_ids, why = pod_records(pods, inputs.spans, inputs.logs)
    named = ", ".join(pods)
    service = scope.service or "the service"
    evidence = (_refs(EvidenceKind.LOG, log_ids, q.get("log"), "log naming the failing pod")
                + _refs(EvidenceKind.SPAN, span_ids, q.get("span"), "failing span served by the pod"))
    detail = f" ({scope.reason})" if scope.reason else ""
    ruled = [RuledOut(f"{service} as a whole", f"only {named} fails{detail}; the other replicas serve normally",
                      evidence)]
    ruled += [RuledOut(r.description, "a configuration change reaches every replica; only " + named + " fails",
                       r.evidence) if r.evidence and r.evidence[0].kind == EvidenceKind.CHANGE else r
              for r in att.ruled_out]
    return replace(
        att, verdict=DECLINED, cause=None, candidates=[], intent=None, intent_reason=None, ruled_out=ruled,
        missing_evidence=[f"no configuration change is the cause: the failures are confined to pod {named}"
                          + (f" ({why})" if why else "")],
        narrative=(f"One replica is failing: {named}" + (f" ({why})" if why else "") + f". {service} itself is "
                   f"not the cause, and no configuration change is; the blast radius is that replica."),
    )


def _latency_finding(att: Attribution, scope: Scope, series: list[_Series], inputs: AttributionInputs,
                     points: int, profile: FailureProfile, q: dict) -> Attribution:
    threshold = latency_threshold_ms(scope)
    routes = slow_routes(series, threshold, points, LATENCY_BUCKETS)
    spans = slow_spans(inputs.spans, threshold)
    under = f"{threshold:g} ms" if threshold is not None else "the latency objective"
    where = [f"{r['route']} on {r['service']} ({r['before']:.1%} -> {r['now']:.1%} of requests under "
             f"{r['le']:g} ms)" for r in routes]
    where += [f"{s['service']} {s['route']} ({len(s['ids'])} span(s) at up to {s['max_ms']:.0f} ms, "
              f"status {', '.join(sorted(s['codes'])) or 'unknown'})" for s in spans]
    rates = ""
    if profile.window_rate is not None and profile.baseline_rate is not None:
        rates = f": {profile.window_rate:.3%} of requests failed in the window, {profile.baseline_rate:.3%} before it"
    evidence = (_refs(EvidenceKind.SPAN, [i for s in spans for i in s["ids"]], q.get("span"), f"request slower than {under}")
                + _refs(EvidenceKind.METRIC, [i for r in routes for i in r["metric_ids"]], q.get("metric"),
                        "latency histogram for the route"))
    ruled = [RuledOut("an availability failure (errors, a crash or a mesh limit)",
                      f"requests succeed, slowly; errors did not rise{rates}", evidence)] + list(att.ruled_out)
    blast = "; ".join(where) if where else "no single route stands out in the collected latency data"
    return replace(
        att, failure_mode="latency", ruled_out=ruled,
        missing_evidence=[f"no configuration change explains the latency on {', '.join(sorted({s['service'] for s in spans} | {r['service'] for r in routes if r['service']})) or scope.service}"],
        unknowns=[u for u in att.unknowns] + [f"availability is not affected{rates}"],
        narrative=(f"Latency, not availability: the {scope.detail.get('sli_id') or 'latency'} indicator fired and "
                   f"errors did not rise. Slower than {under}: {blast}. The blast radius is limited to those routes."),
    )


# ------------------------------------------------------------------ use case
_ERROR_LEVELS = {"ERROR", "FATAL", "CRITICAL"}


def _dependency_lines(logs: list[LogLine], callee: str | None) -> list[str]:
    """The failing upstream's own error logs, when they name what it depends on (statement scenario L).

    Proxy access logs (with response flags) are excluded: they describe the request, not the service.
    """
    if callee is None:
        return []
    out = []
    for line in logs:
        if normalise_service(line.service) != callee or str(line.level).upper() not in _ERROR_LEVELS:
            continue
        if line.attrs.get("response_flags") is not None:
            continue
        system = next((line.attrs[k] for k in ("db.system", "db_system", "peer.service", "peer_service")
                       if line.attrs.get(k)), None)  # Loki writes label dots as underscores
        on = f" ({system})" if system else ""
        out.append(f"{callee}'s own log {line.id} names an upstream dependency{on}: {line.message.strip()[:160]}")
    return out[:3]


def attribute(
    inputs: AttributionInputs, *, failure_window_points: int = 60, produced_by: str = "rules"
) -> AttributionOutcome:
    span_dicts = [asdict(s) for s in inputs.spans]
    log_dicts = [asdict(x) for x in inputs.logs]
    change_dicts = [asdict(c) for c in inputs.changes]
    by_change = {c.id: c for c in inputs.changes}

    bundle = correlate(span_dicts, log_dicts)
    profile = profile_from_calls(bundle)
    series = _group_series(inputs.metrics)
    counters = [
        {"name": s.name, "labels": s.labels, "values": s.values} for s in series if s.name == REQUEST_COUNTER
    ]
    if counters:
        from_counters = profile_from_counters(counters, failure_window_points, REQUEST_COUNTER)
        if from_counters.mode:
            profile = from_counters
    mode = profile.mode or "unknown"
    signals, signal_ids = _signals(series, failure_window_points)
    elevated = profile.elevated()
    callee = profile.callee()
    degraded = _signal_mode(signals, series) if elevated is False else None
    if degraded is not None:
        # no errors above baseline, but a mesh signal shows the limit acting (latency, not 503s)
        mode, callee = degraded[0], degraded[1] or callee
        profile.notes.append(
            f"no errors above the baseline: {mode} shows only in its signal (degraded service, e.g. latency); "
            "the availability indicator is not affected"
        )
        elevated = None
    callers = {}
    for call in bundle.failing_calls:
        if call.caller:
            callers[call.caller] = callers.get(call.caller, 0) + 1

    rejected = rejected_values(inputs.changes, inputs.logs)
    rank = rank_candidates(
        mode=mode,
        callee=callee,
        signals=signals,
        changes=change_dicts,
        window_end=inputs.window_end,
        expected_signals=expected_metrics(mode),
        caller=dominant(callers),
        discriminator=profile.tally.discriminator(),
        elevated=elevated,
        rates=(profile.window_rate, profile.baseline_rate) if elevated is False else None,
        rejected=rejected,
    )
    scope = inputs.scope
    scope_notes: list[str] = []
    if elevated is False and scope.group and scope.firing and rank.verdict != ATTRIBUTED:
        # the indicator fired for a slice; the service-wide share is the wrong comparison
        promoted = _attribute_slice(rank, scope, series, inputs, callee, profile)
        if promoted is not None:
            mode, callee, elevated = POOL_OVERFLOW, promoted, True
            scope_notes.append(
                f"failures are confined to {scope.kind} {scope.group}"
                + (f" ({scope.reason})" if scope.reason else "")
                + f"; service-wide, {profile.window_rate:.3%} of requests failed in the window and "
                f"{profile.baseline_rate:.3%} before it, so the cause is attributed by mechanism and timing: "
                "no overflow counter confirms the limit binding in this window"
            )
    if mode == UPSTREAM_ERROR or scope.kind == "canary":
        _attribute_canary(rank, bundle, inputs, callee, scope_notes)

    flag = _MODE_FLAG.get(mode)
    metric_ids = [
        i for name in expected_metrics(mode) for n, ids in signal_ids.items() if name in n for i in ids
    ]
    if counters and not metric_ids:
        metric_ids = [s.samples[-1].id for s in series if s.name == REQUEST_COUNTER and s.samples]
    q = inputs.queries
    base_evidence = (
        _refs(EvidenceKind.METRIC, metric_ids, q.get("metric"), f"distinguishing signal for {mode}")
        + _refs(
            EvidenceKind.LOG,
            _mode_logs(inputs.logs, bundle, flag),
            q.get("log"),
            f"proxy log of a {mode} failure",
        )
        + _refs(
            EvidenceKind.SPAN,
            [c.client_span_id for c in bundle.failing_calls],
            q.get("span"),
            "failing client span" + (" with no callee SERVER span" if bundle.orphan_client_spans else ""),
        )
    )

    candidates: list[Candidate] = []
    for rc in rank.candidates:
        own_metrics = [i for name in rc.signals_matched for i in signal_ids.get(name, [])]
        evidence = (
            _refs(EvidenceKind.CHANGE, [rc.change_event_id], q.get("change"), f"{rc.source} change")
            + _refs(EvidenceKind.METRIC, own_metrics, q.get("metric"), "signal tied to this field")
            + _refs(EvidenceKind.LOG, [rejected[rc.change_event_id]] if rc.change_event_id in rejected else [],
                    q.get("log"), "the changed object's own log names the value it rejected")
            + base_evidence
        )
        candidates.append(
            Candidate(
                object_ref=rc.object_ref,
                field=rc.field,
                previous=rc.previous,
                current=rc.current,
                change_event_id=rc.change_event_id,
                source=rc.source,
                mechanism=rc.mechanism,
                rank=rc.rank,
                reason=rc.reason,
                evidence=evidence,
            )
        )

    ruled_out = [
        RuledOut(
            description=r.description,
            reason=r.reason,
            evidence=_refs(EvidenceKind.CHANGE, [r.change_event_id], q.get("change"), "ruled-out change"),
        )
        for r in rank.ruled_out
    ]

    missing = list(rank.missing_evidence)
    if rank.verdict != ATTRIBUTED and mode == UPSTREAM_ERROR:
        missing.extend(_dependency_lines(inputs.logs, callee))
    unknowns = list(bundle.gaps) + list(profile.notes) + scope_notes
    if any(r == "waypoint" for (_m, r) in profile.tally.by_mode_reporter):
        unknowns.append(
            f"failures are reported by a waypoint (ambient mode): the limit is enforced at {callee or 'the upstream'}'s"
            " shared waypoint, so every caller that goes through it is affected, not only this one"
        )
    cause = candidates[0] if rank.verdict == ATTRIBUTED and candidates else None
    reverted_note = ""
    verdict = rank.verdict
    if cause is not None:
        kinds = {e.kind for e in cause.evidence}
        lacking = [
            k.value for k in (EvidenceKind.METRIC, EvidenceKind.LOG, EvidenceKind.SPAN) if k not in kinds
        ]
        if lacking:
            unknowns.append("no " + ", ".join(lacking) + " record supports the cause directly")
        if not ruled_out:
            unknowns.append("no alternative change could be ruled out")
        applied = by_change.get(cause.change_event_id)
        if applied is not None and applied.source == "remediation":
            unknowns.append(
                f"the cause is a remediation that already ran ({applied.message or applied.id}): repeating it "
                f"cannot help, and rolling it back restores {cause.previous}; a human chooses the value"
            )
        undone = _reverted_by(cause, inputs.changes)
        if undone is not None:
            reverted_note = (f" A later change ({undone.sha or undone.id}) put it back to {cause.previous}:"
                             " the cause is removed, the symptom persists.")
            after = (" The failures after it are the aftermath: " + profile.tally.discriminator() + "."
                     if profile.tally.limit_came_first() else "")
            unknowns.append(
                f"cause removed, symptom persists: {undone.sha or undone.id} set {cause.field} back to "
                f"{cause.previous} at {undone.at.isoformat() if undone.at else 'an unknown time'}.{after}"
            )

    injection: list[tuple[EvidenceRef, list[str]]] = []
    for ch in inputs.changes:
        rep = detect_injection(ch.message)
        if rep.flagged:
            injection.append(
                (
                    EvidenceRef(
                        EvidenceKind.CHANGE, ch.id, q.get("change"), "instruction-like text in change message"
                    ),
                    rep.patterns,
                )
            )
    for line in inputs.logs:
        rep = detect_injection(line.message)
        if rep.flagged:
            injection.append(
                (
                    EvidenceRef(EvidenceKind.LOG, line.id, q.get("log"), "instruction-like text in log line"),
                    rep.patterns,
                )
            )

    intent, intent_reason = _intent(by_change.get(cause.change_event_id) if cause else None)
    attribution = Attribution(
        verdict=verdict if verdict in (ATTRIBUTED, DECLINED, NEEDS_CHOICE) else DECLINED,
        cause=cause,
        candidates=candidates,
        ruled_out=ruled_out,
        failure_mode=None if mode == "unknown" or elevated is False else mode,
        intent=intent,
        intent_reason=intent_reason,
        missing_evidence=missing,
        unknowns=unknowns,
        narrative=_narrative(verdict, mode, callee, cause, rank.question, missing) + reverted_note,
        injection_flags=[ref for ref, _ in injection],
        sources_searched=list(inputs.sources_searched),
        produced_by=produced_by,
    )
    if scope.kind == "pod":
        attribution = _confine_to_pods(attribution, scope, inputs, q)
    elif scope.kind == "latency" and attribution.verdict != ATTRIBUTED and elevated is not True:
        # only when errors did not rise: a latency incident with real errors keeps the error finding (L)
        attribution = _latency_finding(attribution, scope, series, inputs, failure_window_points, profile, q)
    return AttributionOutcome(attribution, bundle, profile, rank, injection)
