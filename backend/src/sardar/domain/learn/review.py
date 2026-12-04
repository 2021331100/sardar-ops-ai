"""Post-incident review (owner: Omi): history and trajectory rendered as markdown.

Built from the recorded events only, so it says what happened, not what should have.
This is the fallback template; the narrative paragraph comes from the attribution
(rules or model, as labelled).
"""

from __future__ import annotations

from ..codec import iso
from ..events import DomainEvent, EventType
from ..types import Incident


def _line(e: DomainEvent) -> str:
    p = e.payload
    detail = {
        "status_changed": lambda: f"{p.get('from')} -> {p.get('to')}: {p.get('reason', '')}",
        EventType.CAUSE_ATTRIBUTED: lambda: "cause attributed",
        EventType.CAUSE_DECLINED: lambda: (
            "attribution declined: " + "; ".join(p.get("missing_evidence", [])[:2])
        ),
        EventType.CAUSE_CONFIRMED: lambda: f"confirmed by {e.actor}: {p.get('rationale', '')}",
        EventType.CAUSE_CORRECTED: lambda: (
            f"{p.get('action', 'corrected')} by {e.actor}: {p.get('rationale', '')}"
        ),
        EventType.GUARDRAIL_TRIGGERED: lambda: (
            f"guardrail {p.get('layer')}.{p.get('guard')}: {p.get('reason')}"
        ),
        EventType.INJECTION_FLAGGED: lambda: f"injection flagged in {(p.get('evidence') or {}).get('id')}",
        EventType.LEARNING_APPLIED: lambda: f"learned rule {p.get('correction_id')}: {p.get('decision')}",
        EventType.AGENT_STEP: lambda: (
            f"agent step {p.get('step')} ({p.get('tool') or p.get('stage')}): "
            f"{p.get('reasoning_summary', '')}"
        ),
    }.get(e.type)
    text = detail() if detail else e.type.replace("_", " ")
    return f"- `{iso(e.ts)}` **{e.type}** ({e.actor}, {e.role}): {text}"


def render_review(incident: Incident, history: list[DomainEvent]) -> str:
    att = incident.attribution
    lines = [
        f"# Post-incident review: {incident.id}",
        "",
        f"- Service: {incident.service}",
        f"- Status: {incident.status.value}",
        f"- Severity: {incident.severity.value} ({incident.severity_reason})",
        f"- Opened: {iso(incident.opened_at)}",
    ]
    if incident.budget_consumed is not None:
        lines.append(f"- Error budget consumed: {incident.budget_consumed:.4f}")
    if incident.impact is not None:
        lines.append(
            f"- Impact: {incident.impact.user_visible_requests} user-visible requests; "
            f"services {', '.join(incident.impact.affected_services) or 'none'}"
        )
    lines += ["", "## Cause", ""]
    if att is None:
        lines.append("No attribution was recorded.")
    else:
        lines.append(
            f"Verdict: **{att.verdict}** (review: {att.review_state}, produced by {att.produced_by})."
        )
        if att.cause:
            c = att.cause
            lines.append(
                f"Cause: `{c.object_ref}` `{c.field}` {c.previous} -> {c.current} "
                f"(change {c.change_event_id}). {c.reason}."
            )
        if att.intent:
            lines.append(f"Intent: {att.intent}: {att.intent_reason}")
        lines += ["", att.narrative]
        if att.ruled_out:
            lines += ["", "Ruled out:"] + [f"- {r.description}: {r.reason}" for r in att.ruled_out[:8]]
        if att.missing_evidence or att.unknowns:
            lines += ["", "Still unknown:"] + [f"- {m}" for m in [*att.missing_evidence, *att.unknowns][:10]]
    guardrails = [e for e in history if e.type == EventType.GUARDRAIL_TRIGGERED]
    steps = [e for e in history if e.type == EventType.AGENT_STEP]
    lines += [
        "",
        "## What worked and what did not",
        "",
        f"- Agent steps: {len(steps)}; guardrail rejections: {len(guardrails)}.",
    ]
    v = incident.verification
    if v is not None:
        lines.append(
            f"- Verification: cause removed {v.cause_removed}, symptom resolved {v.symptom_resolved}, "
            f"recovered {v.recovered} (SLI {v.sli_before} -> {v.sli_after}, held {v.hold_seconds}s). {v.note}"
        )
    lines += ["", "## Timeline", ""] + [_line(e) for e in history]
    return "\n".join(lines) + "\n"
