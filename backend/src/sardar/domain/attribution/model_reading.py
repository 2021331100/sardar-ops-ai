"""Two readings the rules cannot make, done by the Reasoning port (statement section 7, places 1 and 3).

1. ``read_logs``: a failing log line that carries no response flag and that no text rule recognises
   (a proxy library's own JSON error, "connection termination") goes to ``classify_log``. The answer
   passes the output guardrail (schema, known mode, every cited id exists) and must cite the line it
   read. When it matches the rules' failure mode, it becomes model-produced evidence on the cause.
   When it does not, the line is kept for manual review and the verdict is left alone, because one
   log line does not outweigh the counters and spans the rules read.
2. ``check_owner``: the rules decide the owner. The model then reads the dependency graph on its own
   (``attribute`` task) and names the caller, the callee and the services that are not involved.
   If it agrees, the cause carries "model agrees". If it disagrees, no cause is named: the incident
   goes to a human (``needs_choice``) with both readings.

A rules answer (no key, or the fallback) is never counted as a second reading: it only repeats the
rules. A rejected answer changes nothing and is reported as a guardrail decision.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any, Callable  # noqa: UP035  (CONTRACTS §1 allow-list has typing, not collections.abc)

from ..correlate.join import CorrelationBundle, callee_of, dominant
from ..correlate.labels import normalise_service
from ..ports import Reasoning
from ..types import Attribution, EvidenceKind, EvidenceRef, LogLine, Span
from .classify import NONE, UNKNOWN, flag_from_log_text
from .enrich import GuardrailEvent, _ask, _produced_by
from .rank import ATTRIBUTED, NEEDS_CHOICE

FAILING_LEVELS = {"error", "fatal", "critical", "panic", "warn", "warning"}
_GRAPH_LIMIT = 40   # edges and services sent to the model
_SPAN_IDS = 10      # failing span ids offered as evidence


@dataclasses.dataclass
class Reading:
    attribution: Attribution
    events: list[GuardrailEvent]
    models: list[str]  # the models whose answers were accepted


def _with_cause_evidence(att: Attribution, ref: EvidenceRef) -> Attribution:
    cause = dataclasses.replace(att.cause, evidence=[*att.cause.evidence, ref])
    candidates = [cause if c == att.cause else c for c in att.candidates]
    return dataclasses.replace(att, cause=cause, candidates=candidates)


def unread_logs(logs: list[LogLine], skip: set[str], limit: int) -> list[LogLine]:
    """Failing lines the rules cannot read, oldest first, one per distinct text, at most ``limit``."""
    out: list[LogLine] = []
    seen: set[tuple[str, str]] = set()
    for line in sorted(logs, key=lambda x: (x.ts, x.id)):
        if len(out) >= limit:
            break
        if line.id in skip or str(line.level).lower() not in FAILING_LEVELS:
            continue
        if line.attrs.get("response_flags") is not None or flag_from_log_text(line.message) is not None:
            continue
        key = (line.service, " ".join(str(line.message).split()))
        if key in seen:
            continue
        seen.add(key)
        out.append(line)
    return out


def read_logs(
    att: Attribution,
    logs: list[LogLine],
    reasoning: Reasoning,
    exists: Callable[[str], bool],
    *,
    skip: set[str],
    limit: int,
    query: str | None = None,
) -> Reading:
    events: list[GuardrailEvent] = []
    models: list[str] = []
    unknowns: list[str] = []
    for line in unread_logs(logs, skip, limit):
        attrs = {k: v for k, v in line.attrs.items() if isinstance(v, str | int | float | bool)}
        payload = {
            "log_line": line.message,
            "service": line.service,
            "level": line.level,
            "attributes": attrs,
            "evidence_ids": [line.id],
        }
        parsed, model = _ask(reasoning, "classify_log", payload, exists, events)
        if _produced_by(model) == "rules":
            continue  # the rules already failed to read this line; their answer is no second reading
        if parsed is None:
            unknowns.append(f"the model's reading of log {line.id} was rejected by the guardrails; "
                            "the line is preserved for manual review")
            continue
        if line.id not in parsed.get("evidence", []):
            events.append({"layer": "output", "guard": "evidence_scope", "task": "classify_log", "model": model,
                           "reason": f"the reading does not cite the line it was given ({line.id})",
                           "raw": json.dumps(parsed, sort_keys=True)})
            unknowns.append(f"the model's reading of log {line.id} did not cite the line; "
                            "the line is preserved for manual review")
            continue
        if parsed.get("injection_suspected"):
            unknowns.append(f"the model reports instructions inside log {line.id}; its reading is not used")
            continue
        mode, reason = parsed["failure_mode"], parsed["reason"]
        if mode in (UNKNOWN, NONE):
            unknowns.append(f"the model could not map log {line.id} to a failure mode ({reason}); "
                            "the line is preserved for manual review")
            continue
        models.append(model)
        note = f"read by the model ({model}), not by a rule: {mode}. {reason}"
        if mode == att.failure_mode and att.cause is not None:
            att = _with_cause_evidence(att, EvidenceRef(EvidenceKind.LOG, line.id, query, note))
        elif mode == att.failure_mode:
            unknowns.append(f"log {line.id} {note} (consistent with the rules' failure mode)")
        else:
            unknowns.append(f"the model read log {line.id} as {mode} ({reason}), but the rules' failure mode is "
                            f"{att.failure_mode}: the line is kept for manual review")
    if unknowns:
        att = dataclasses.replace(att, unknowns=[*att.unknowns, *unknowns])
    return Reading(att, events, models)


# ------------------------------------------------------------------ owner
def _graph(spans: list[Span], bundle: CorrelationBundle) -> tuple[list[dict], list[str]]:
    edges: dict[tuple[str, str], dict[str, Any]] = {}
    services: set[str] = set()
    for sp in spans:
        name = normalise_service(sp.service)
        if name:
            services.add(name)
        if str(sp.kind).upper() != "CLIENT":
            continue
        callee = callee_of(sp)
        if name and callee:
            services.add(callee)
            e = edges.setdefault((name, callee), {"caller": name, "callee": callee, "calls": 0, "failing": 0})
            e["calls"] += 1
    for call in bundle.failing_calls:
        if call.caller and call.callee:
            e = edges.setdefault((call.caller, call.callee),
                                 {"caller": call.caller, "callee": call.callee, "calls": 1, "failing": 0})
            e["failing"] += 1
            services.update((call.caller, call.callee))
    ordered = sorted(edges.values(), key=lambda e: (-e["failing"], -e["calls"], e["caller"], e["callee"]))
    return ordered[:_GRAPH_LIMIT], sorted(services)[:_GRAPH_LIMIT]


def rules_owner(bundle: CorrelationBundle, callee: str | None) -> tuple[str | None, str | None]:
    callers: dict[str, int] = {}
    for call in bundle.failing_calls:
        if call.caller:
            callers[call.caller] = callers.get(call.caller, 0) + 1
    return dominant(callers), callee or bundle.dominant_callee()


def check_owner(
    att: Attribution,
    spans: list[Span],
    bundle: CorrelationBundle,
    callee: str | None,
    reasoning: Reasoning,
    exists: Callable[[str], bool],
) -> Reading:
    events: list[GuardrailEvent] = []
    if att.verdict != ATTRIBUTED or att.cause is None:
        return Reading(att, events, [])
    caller, callee = rules_owner(bundle, callee)
    edges, services = _graph(spans, bundle)
    if not edges or callee is None:
        return Reading(att, events, [])  # no graph to read a second time
    cause = att.cause
    span_ids = [c.client_span_id for c in bundle.failing_calls][:_SPAN_IDS]
    ids = list(dict.fromkeys([*span_ids, *(e.id for e in cause.evidence)]))
    payload = {
        "verdict": att.verdict,
        "change_event_id": cause.change_event_id,
        "failure_mode": att.failure_mode,
        "candidates": [{"object": c.object_ref, "field": c.field, "previous": c.previous, "current": c.current,
                        "change_event_id": c.change_event_id, "mechanism": c.mechanism} for c in att.candidates],
        "graph": edges,
        "services": services,
        "missing_evidence": att.missing_evidence,
        "unknowns": att.unknowns,
        "evidence_ids": ids,
    }
    parsed, model = _ask(reasoning, "attribute", payload, exists, events)
    if _produced_by(model) == "rules":
        return Reading(att, events, [])
    if parsed is None:
        note = ("the model's second reading of the owner was rejected by the guardrails; "
                "the rules attribution stands without it")
        return Reading(dataclasses.replace(att, unknowns=[*att.unknowns, note]), events, [])
    m_caller = normalise_service(parsed.get("caller"))
    m_callee = normalise_service(parsed.get("callee"))
    uninvolved = {normalise_service(s) for s in parsed.get("uninvolved") or []} - {None}
    if m_callee is None:
        note = "the model's second reading did not name the callee; the rules attribution stands without it"
        return Reading(dataclasses.replace(att, unknowns=[*att.unknowns, note]), events, [])
    why: list[str] = []
    if parsed["verdict"] != ATTRIBUTED:
        why.append(f"it does not support the top candidate (verdict {parsed['verdict']})")
    elif parsed.get("change_event_id") not in (None, cause.change_event_id):
        why.append(f"it names change {parsed['change_event_id']}, not {cause.change_event_id}")
    if m_callee != callee:
        why.append(f"it names {m_callee} as the callee, the rules name {callee}")
    if caller and m_caller and m_caller != caller:
        why.append(f"it names {m_caller} as the caller, the rules name {caller}")
    for name in sorted(uninvolved & {callee, caller} - {None}):
        why.append(f"it calls {name} uninvolved")
    reasoning_text = str(parsed.get("owner_reasoning") or "").strip()
    if why:
        reading = "; ".join(why)
        rules = f"{cause.object_ref} {cause.field} {cause.previous} -> {cause.current}"
        att = dataclasses.replace(
            att,
            verdict=NEEDS_CHOICE,
            cause=None,
            missing_evidence=[*att.missing_evidence,
                              f"the rules and the model's reading of the dependency graph disagree on the owner: "
                              f"{reading}"],
            unknowns=[*att.unknowns, *([f"model owner reasoning: {reasoning_text}"] if reasoning_text else [])],
            narrative=(f"The rules named {rules} (caller {caller or 'unknown'}, callee {callee}). A second reading "
                       f"of the dependency graph by the model disagrees: {reading}. No cause is named; a human "
                       "reviews both readings and the evidence, and chooses."),
        )
        return Reading(att, events, [model])
    ref = next((e for e in cause.evidence if e.kind == EvidenceKind.SPAN), None) or (
        cause.evidence[0] if cause.evidence else None)
    others = [s for s in sorted(uninvolved) if s not in (caller, callee)]
    note = (f"model agrees ({model}): caller {m_caller or caller or 'unknown'}, callee {m_callee}"
            + (f"; not involved: {', '.join(others)}" if others else "")
            + (f". {reasoning_text}" if reasoning_text else ""))
    if ref is None:
        return Reading(dataclasses.replace(att, unknowns=[*att.unknowns, note]), events, [model])
    return Reading(_with_cause_evidence(att, EvidenceRef(ref.kind, ref.id, ref.query, note)), events, [model])
