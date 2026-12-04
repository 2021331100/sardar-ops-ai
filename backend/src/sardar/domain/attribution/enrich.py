"""Model-assisted parts of an attribution: intent and narrative (statement section 7).

The rules decide the verdict, the cause and the ranking. The Reasoning port may then
add the intent of the cause change and the operator narrative. Every model answer
passes ``check_output`` first; a rejected answer is reported as a guardrail decision
and the rules text stays. Nothing here can change the verdict or the cause.
"""

from __future__ import annotations

import dataclasses
from typing import Callable  # noqa: UP035  (CONTRACTS §1 allow-list has typing, not collections.abc)

from ..agent.guardrails import check_output
from ..agent.tasks import TASK_SCHEMAS
from ..ports import Reasoning
from ..types import Attribution, ChangeEvent

GuardrailEvent = dict  # payload for a guardrail_triggered event


def _evidence_ids(att: Attribution) -> list[str]:
    refs = list(att.cause.evidence) if att.cause else []
    refs += [e for r in att.ruled_out for e in r.evidence]
    seen: list[str] = []
    for ref in refs:
        if ref.id not in seen:
            seen.append(ref.id)
    return seen


def _produced_by(model: str) -> str:
    if model == "fault":
        return "fault"
    if model.startswith("rules"):
        return "rules"
    return "llm"


def _ask(
    reasoning: Reasoning,
    task: str,
    payload: dict,
    exists: Callable[[str], bool],
    events: list[GuardrailEvent],
) -> tuple[dict | None, str]:
    result = reasoning.complete(task, payload, TASK_SCHEMAS[task])
    if result.error and not result.raw_text:
        return None, result.model
    check = check_output(result.raw_text, TASK_SCHEMAS[task], exists)
    if not check.accepted:
        d = check.rejected_by
        events.append(
            {
                "layer": d.layer,
                "guard": d.guard,
                "reason": d.reason,
                "task": task,
                "model": result.model,
                "raw": d.detail.get("raw", result.raw_text),
            }
        )
        return None, result.model
    return check.parsed, result.model


def enrich(
    att: Attribution,
    reasoning: Reasoning,
    evidence_exists: Callable[[str], bool],
    cause_change: ChangeEvent | None,
) -> tuple[Attribution, list[GuardrailEvent]]:
    events: list[GuardrailEvent] = []
    ids = _evidence_ids(att)
    models: list[str] = []
    changes: dict = {}

    if att.cause is not None and cause_change is not None:
        payload = {
            "change": {
                "id": cause_change.id,
                "object": att.cause.object_ref,
                "field": att.cause.field,
                "previous": att.cause.previous,
                "current": att.cause.current,
                "author": cause_change.author,
                "merged_by": cause_change.merged_by,
                "actor_type": cause_change.actor_type,
                "is_emergency": cause_change.is_emergency,
                "change_record": cause_change.change_record,
                "message": cause_change.message or "",
            },
            "failure_mode": att.failure_mode,
            "evidence_ids": ids,
        }
        parsed, model = _ask(reasoning, "assess_intent", payload, evidence_exists, events)
        models.append(model)
        if parsed is not None:
            changes["intent"] = parsed["intent"]
            changes["intent_reason"] = parsed["reason"]

    payload = {
        "verdict": att.verdict,
        "failure_mode": att.failure_mode,
        "narrative": att.narrative,
        "cause": dataclasses.asdict(att.cause) if att.cause else None,
        "missing_evidence": att.missing_evidence,
        "unknowns": att.unknowns,
        "evidence_ids": ids,
    }
    parsed, model = _ask(reasoning, "narrate", payload, evidence_exists, events)
    models.append(model)
    if parsed is not None:
        changes["narrative"] = parsed["narrative"]

    unknowns = list(att.unknowns)
    unavailable = next((m for m in models if "AI_UNAVAILABLE" in m), None)
    if unavailable:
        unknowns.append(f"model unavailable, rules fallback used: {unavailable}")
    if events:
        unknowns.append(f"{len(events)} model answer(s) rejected by guardrails; rules text kept")
    model_used = changes and any(_produced_by(m) != "rules" for m in models)
    produced = (
        next((_produced_by(m) for m in models if _produced_by(m) != "rules"), "rules")
        if model_used
        else "rules"
    )
    return dataclasses.replace(att, unknowns=unknowns, produced_by=produced, **changes), events
