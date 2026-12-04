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


_TASKS = {
    "classify_log": _classify_log,
    "assess_intent": _assess_intent,
    "attribute": _attribute,
    "narrate": _narrate,
}


class RulesReasoning:
    model = "rules"

    def complete(self, task: str, payload: dict, schema: dict) -> ReasoningResult:
        fn = _TASKS.get(task)
        if fn is None:
            return ReasoningResult("", None, self.model, 0, 0, "malformed")
        out = fn(payload)
        return ReasoningResult(json.dumps(out, sort_keys=True), out, self.model, 0, 0, None)
