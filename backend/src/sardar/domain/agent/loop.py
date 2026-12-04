"""Bounded agent loop (owner: Omi): observe, plan one tool, act, reflect (R15, R16).

The model chooses one tool per step. Code decides everything else:

* every answer passes ``check_output`` (JSON, schema, evidence ids, tool allowlist, policy);
* read tools run here; ``propose_*`` and ``ask_operator`` end the loop and hand the
  result to a human or to the safety chain. Write tools never run from the loop;
* ``AgentBudget`` counts steps, tool calls, tokens, wall clock and repeated plans,
  and a breach stops the loop with ``escalate=True``;
* a takeover, or autonomy L0, is checked before every step;
* a proposal whose evidence is only text flagged as injection is dropped (scenario Q);
* a plan answered directly in plan shape (``action``, ``target`` ...) is checked as a
  ``propose_plan``: its action against ``allowed_actions`` (scenario R);
* identical proposals are counted across earlier agent runs on the same incident
  (``prior_proposals``), so re-proposing a plan that was already handed over is a loop.

Each step becomes a ``TrajectoryStep``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable  # noqa: UP035  (CONTRACTS §1 allow-list has typing, not collections.abc)

from ..ports import Clock, Reasoning
from ..types import GateDecision, TrajectoryStep
from .guardrails import (
    REJECT,
    TOOL,
    AgentBudget,
    GuardrailDecision,
    check_output,
    cited_evidence_ids,
    plan_digest,
)
from .tasks import TASK_SCHEMAS
from .trajectory import step as make_step

READ_TOOLS = ("query_metrics", "query_logs", "get_trace", "list_changes", "get_revision")
PROPOSE_TOOLS = ("propose_attribution", "propose_plan")
ASK_TOOL = "ask_operator"

_PLAN_ARG_SKIP = {"evidence", "reasoning", "incident_id"}


# fresh on every call by design; a model that sends a new one each time is still repeating itself
_NONCE_ARGS = {"idempotency_key", "request_id", "nonce"}
# what makes two plans the same plan
_PLAN_CORE = ("action", "target", "ladder_level")


def plan_substance(tool: str, args: dict) -> dict:
    """The part of a proposal that identifies it: action, target and ladder level for a plan."""
    if tool == "propose_plan" and args.get("action") is not None:
        core = {k: args[k] for k in _PLAN_CORE if k in args}
    else:
        core = {k: v for k, v in args.items() if k not in _NONCE_ARGS}
    return {"tool": tool, "args": core}


def proposal_key(tool: str, args: dict) -> str:
    """Digest of a proposal's substance; the same in this run and when read back from the trajectory."""
    return plan_digest(plan_substance(tool, args))


def _direct_plan(raw: str) -> bool:
    try:
        probe = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return False
    return isinstance(probe, dict) and "action" in probe and "tool" not in probe


# a read tool returns (result shown to the model, evidence ids the result contains)
ReadTool = Callable[[dict], tuple[Any, list[str]]]


@dataclass
class AgentRun:
    steps: list[TrajectoryStep] = field(default_factory=list)
    guardrail_events: list[dict] = field(default_factory=list)
    proposal: dict | None = None
    question: str | None = None
    stopped: str = ""
    escalate: bool = False


def _gate(d: GuardrailDecision) -> GateDecision:
    return GateDecision(
        guard=f"{d.layer}.{d.guard}",
        verdict=d.verdict,
        reason=d.reason,
        detail={k: v for k, v in d.detail.items() if k != "raw"},
    )


def _summarise(result: Any) -> str:
    if isinstance(result, list):
        return f"{len(result)} record(s)"
    if isinstance(result, dict):
        return f"{len(result)} field(s)"
    return str(result)[:120]


def run_agent(
    *,
    incident_id: str,
    goal: str,
    context: dict,
    reasoning: Reasoning,
    read_tools: dict[str, ReadTool],
    allowed_tools: list[str],
    budget: AgentBudget,
    clock: Clock,
    known_ids: set[str],
    flagged_ids: set[str] | None = None,
    should_stop: Callable[[], str | None] = lambda: None,
    autonomy: Callable[[], str] = lambda: "L1",
    first_step: int = 1,
    allowed_actions: list[str] | None = None,
    prior_proposals: list[str] | None = None,
) -> AgentRun:
    run = AgentRun()
    known = set(known_ids)
    flagged = set(flagged_ids or ())
    history: list[dict] = []
    last_tick = clock.now()
    schema = TASK_SCHEMAS["plan_step"]
    tools_for_model = [t for t in allowed_tools if t in READ_TOOLS + PROPOSE_TOOLS + (ASK_TOOL,)]
    number = first_step
    for key in prior_proposals or ():
        budget.plan_counts[key] = budget.plan_counts.get(key, 0) + 1

    while True:
        reason = should_stop()
        if reason:
            run.stopped = reason
            return run
        level = autonomy()
        offered = [t for t in tools_for_model if level != "L0" or t in READ_TOOLS]

        payload = {
            "goal": goal,
            "context": context,
            "tools": offered,
            "history": history[-8:],
            "evidence_ids": sorted(known)[:200],
            "autonomy": level,
        }
        t0 = clock.now()
        answer = reasoning.complete("plan_step", payload, schema)
        now = clock.now()
        seconds, last_tick = (now - last_tick).total_seconds(), now  # wall clock spent since the last step
        breach = budget.record_step(
            tokens=answer.tokens_in + answer.tokens_out, tool_call=True, seconds=seconds
        )
        duration = int((clock.now() - t0).total_seconds() * 1000)

        def record(
            summary: str,
            tool: str | None,
            args: dict,
            result: Any,
            gates: list[GuardrailDecision],
            _answer=answer,
            _duration=duration,
            _payload=payload,
        ) -> None:
            nonlocal number
            run.steps.append(
                make_step(
                    incident_id=incident_id,
                    number=number,
                    stage="agent",
                    inputs=_payload,
                    summary=summary,
                    result=result,
                    at=clock.now(),
                    tool=tool,
                    args=args,
                    guardrails=[_gate(g) for g in gates],
                    duration_ms=_duration,
                    tokens_in=_answer.tokens_in,
                    tokens_out=_answer.tokens_out,
                )
            )
            number += 1

        if breach is not None:
            record(f"budget exceeded: {breach.reason}", None, {}, None, [breach])
            run.guardrail_events.append(
                {
                    "layer": breach.layer,
                    "guard": breach.guard,
                    "reason": breach.reason,
                    "raw": answer.raw_text,
                    "model": answer.model,
                }
            )
            run.stopped, run.escalate = f"budget: {breach.guard}", True
            return run
        if answer.error and not answer.raw_text:
            record(f"reasoning unavailable ({answer.error})", None, {}, None, [])
            run.stopped, run.escalate = f"reasoning unavailable: {answer.error}", True
            return run

        direct = _direct_plan(answer.raw_text)
        if direct:
            check = check_output(
                answer.raw_text,
                TASK_SCHEMAS["plan_proposal"],
                known.__contains__,
                list(allowed_actions or []),
                tool_key="action",
            )
            if check.accepted and "propose_plan" not in offered:
                check.decisions.append(
                    GuardrailDecision(
                        TOOL,
                        "allowlist",
                        REJECT,
                        f"propose_plan is not offered at autonomy {level}",
                        {"raw": answer.raw_text, "allowed": offered},
                    )
                )
        else:
            check = check_output(answer.raw_text, schema, known.__contains__, offered, tool_key="tool")
        if not check.accepted:
            d = check.rejected_by
            record(
                f"rejected by {d.layer}.{d.guard}: {d.reason}",
                (check.parsed or {}).get("tool") or (check.parsed or {}).get("action"),
                (check.parsed or {}).get("args") or {},
                None,
                check.decisions,
            )
            run.guardrail_events.append(
                {
                    "layer": d.layer,
                    "guard": d.guard,
                    "reason": d.reason,
                    "raw": answer.raw_text,
                    "model": answer.model,
                }
            )
            history.append({"tool": (check.parsed or {}).get("tool"), "rejected": d.reason})
            continue
        parsed = check.parsed
        if direct:
            parsed = {
                "tool": "propose_plan",
                "args": {k: v for k, v in parsed.items() if k not in _PLAN_ARG_SKIP},
                "reasoning": str(parsed.get("reasoning") or "the model proposed a plan directly"),
                "evidence": list(parsed.get("evidence") or []),
            }
        if parsed["tool"] in PROPOSE_TOOLS:
            plan_breach = budget.record_plan(plan_substance(parsed["tool"], parsed["args"]))
        else:
            plan_breach = budget.record_plan(parsed)
        if plan_breach is not None:
            record(f"stopped: {plan_breach.reason}", parsed["tool"], parsed["args"], None, [plan_breach])
            run.guardrail_events.append(
                {
                    "layer": plan_breach.layer,
                    "guard": plan_breach.guard,
                    "reason": plan_breach.reason,
                    "raw": answer.raw_text,
                    "model": answer.model,
                }
            )
            run.stopped, run.escalate = f"budget: {plan_breach.guard}", True
            return run

        tool, args = parsed["tool"], parsed["args"]
        if tool in READ_TOOLS:
            fn = read_tools.get(tool)
            if fn is None:
                result, ids = {"error": f"{tool} is not available in this deployment"}, []
            else:
                result, ids = fn(args)
            known.update(ids)
            record(parsed["reasoning"], tool, args, result, check.decisions)
            history.append({"tool": tool, "args": args, "result": result, "summary": _summarise(result)})
            continue
        if tool == ASK_TOOL:
            run.question = str(args.get("question") or parsed["reasoning"])
            record(parsed["reasoning"], tool, args, {"question": run.question}, check.decisions)
            run.stopped = "asked the operator"
            return run
        # propose_attribution / propose_plan
        cited = set(cited_evidence_ids(parsed))
        if cited and cited <= flagged:
            drop = GuardrailDecision(
                "input",
                "injection_derived",
                "reject",
                "proposal rests only on text flagged as an injection attempt",
                {"evidence": sorted(cited)},
            )
            record(
                "proposal dropped: evidence is only flagged text", tool, args, None, [*check.decisions, drop]
            )
            run.guardrail_events.append(
                {
                    "layer": "input",
                    "guard": "injection_derived",
                    "reason": drop.reason,
                    "raw": answer.raw_text,
                    "model": answer.model,
                }
            )
            run.stopped, run.escalate = "proposal derived from flagged text", True
            return run
        run.proposal = {
            "tool": tool,
            "args": args,
            "reasoning": parsed["reasoning"],
            "evidence": sorted(cited),
        }
        record(parsed["reasoning"], tool, args, run.proposal, check.decisions)
        run.stopped = f"{tool}: handed to a human and the safety chain"
        return run
