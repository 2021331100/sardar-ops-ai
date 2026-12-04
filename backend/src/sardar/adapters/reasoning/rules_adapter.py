"""Rules reasoning adapter (owner: Omi): deterministic answers when no model is used.

Used when ``reasoning: rules`` is configured, and as the fallback when the LLM is
unavailable. It answers every task from the payload alone and never invents an id:
the evidence it cites is only what the payload already carries.
"""

from __future__ import annotations

import json

from sardar.domain.attribution.classify import classify, flag_from_log_text
from sardar.domain.types import ReasoningResult


def _ids(payload: dict) -> list[str]:
    return [str(i) for i in payload.get("evidence_ids", []) if i]


def _classify_log(p: dict) -> dict:
    text = str(p.get("log_line") or p.get("text") or "")
    flag = flag_from_log_text(text)
    if flag is None:
        return {"failure_mode": "unknown", "reason": "no rule recognises this log text", "evidence": _ids(p)}
    fc = classify(p.get("status"), flag, p.get("reporter"))
    return {
        "failure_mode": fc.mode,
        "reason": f"log text maps to flag {flag}: {fc.explanation}",
        "evidence": _ids(p),
    }


def _assess_intent(p: dict) -> dict:
    change = p.get("change") or {}
    if change.get("is_emergency") or change.get("change_record"):
        ref = change.get("change_record") or "emergency flag"
        return {
            "intent": "deliberate_mitigation",
            "reason": f"linked to emergency record {ref}",
            "evidence": _ids(p),
            "ambiguities": [],
        }
    return {
        "intent": "unknown",
        "reason": "no change record or emergency flag; a human should judge intent",
        "evidence": _ids(p),
        "ambiguities": ["commit text is not used as proof of intent"],
    }


def _attribute(p: dict) -> dict:
    return {
        "verdict": p.get("verdict", "declined"),
        "change_event_id": p.get("change_event_id"),
        "missing_evidence": list(p.get("missing_evidence", [])),
        "unknowns": list(p.get("unknowns", [])),
        "evidence": _ids(p),
        "owner_reasoning": "owner taken from the changed object; not assessed by a model",
    }


def _narrate(p: dict) -> dict:
    text = str(p.get("narrative") or "").strip() or "No narrative is available; see the evidence list."
    return {"narrative": text, "unknowns": list(p.get("unknowns", [])), "evidence": _ids(p)}


def _plan_step(p: dict) -> dict:
    """Fixed investigation order: changes, then logs, then propose the rules attribution."""
    tools = list(p.get("tools", []))
    done = {h.get("tool") for h in p.get("history", []) if "rejected" not in h}
    for tool in ("list_changes", "query_logs"):
        if tool in tools and tool not in done:
            return {
                "tool": tool,
                "args": {},
                "reasoning": f"rules: read {tool.split('_', 1)[1]} for the run",
                "evidence": [],
            }
    att = (p.get("context") or {}).get("attribution") or {}
    cause = att.get("cause") or {}
    known = set(p.get("evidence_ids", []))
    cited = [e["id"] for e in cause.get("evidence", []) if e.get("id") in known]
    if "propose_attribution" in tools:
        return {
            "tool": "propose_attribution",
            "args": {
                "verdict": att.get("verdict", "declined"),
                "change_event_id": cause.get("change_event_id"),
            },
            "reasoning": "rules: the ranked attribution is supported by the evidence read",
            "evidence": cited,
        }
    if "ask_operator" in tools:
        return {
            "tool": "ask_operator",
            "args": {"question": "Autonomy allows observation only. Review the evidence?"},
            "reasoning": "rules: nothing more can be read; a human decides",
            "evidence": [],
        }
    return {
        "tool": tools[0] if tools else "list_changes",
        "args": {},
        "reasoning": "rules: observe only",
        "evidence": [],
    }


_TASKS = {
    "classify_log": _classify_log,
    "assess_intent": _assess_intent,
    "attribute": _attribute,
    "narrate": _narrate,
    "plan_step": _plan_step,
}


class RulesReasoning:
    model = "rules"

    def complete(self, task: str, payload: dict, schema: dict) -> ReasoningResult:
        fn = _TASKS.get(task)
        if fn is None:
            return ReasoningResult("", None, self.model, 0, 0, "malformed")
        out = fn(payload)
        return ReasoningResult(json.dumps(out, sort_keys=True), out, self.model, 0, 0, None)
