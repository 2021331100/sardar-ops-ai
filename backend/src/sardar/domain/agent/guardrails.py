"""Output, tool, policy-claim and budget guardrails: code outside the model.

Every model output goes through ``check_output`` in this order, and stops at the
first layer that rejects it:

  output  parse JSON -> validate schema -> every cited evidence ID exists in the store
  tool    the proposed tool/action is on the allowlist
  policy  the output does not try to set autonomy or approval (only humans and the
          safety chain may; Ebratul's ``gate()`` remains the authority on whether an
          action runs)
  budget  steps, tool calls, tokens, wall-clock and repeated identical plans

Invented probabilities are never a reason to reject on their own, but they are
removed from the parsed output and flagged (statement section 7).

The raw text is preserved in every decision, so a rejected output can be shown
to a reviewer exactly as the model produced it.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable  # noqa: UP035  (CONTRACTS §1 allow-list has typing, not collections.abc)

from .schema import validate

ALLOW = "allow"
REJECT = "reject"
FLAG = "flag"

OUTPUT, TOOL, POLICY, BUDGET = "output", "tool", "policy", "budget"


@dataclass(frozen=True)
class GuardrailDecision:
    layer: str
    guard: str
    verdict: str  # allow | reject | flag
    reason: str
    detail: dict = field(default_factory=dict)


@dataclass
class OutputCheck:
    raw: str
    parsed: dict | None
    decisions: list[GuardrailDecision]

    @property
    def accepted(self) -> bool:
        return all(d.verdict != REJECT for d in self.decisions)

    @property
    def rejected_by(self) -> GuardrailDecision | None:
        return next((d for d in self.decisions if d.verdict == REJECT), None)


# --- evidence ids --------------------------------------------------------------

def cited_evidence_ids(parsed: Any, keys: Iterable[str] = ("evidence", "evidence_ids")) -> list[str]:
    """Collect evidence IDs cited anywhere in the output (strings or ``{"id": ...}``)."""
    found: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k in keys:
                    items = v if isinstance(v, list) else [v]
                    for item in items:
                        if isinstance(item, str):
                            found.append(item)
                        elif isinstance(item, dict) and isinstance(item.get("id"), str):
                            found.append(item["id"])
                else:
                    walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(parsed)
    return found


# --- invented probabilities ----------------------------------------------------

_PROB_KEYS = re.compile(r"^(probability|confidence|confidence_pct|certainty|likelihood|score_pct)$", re.IGNORECASE)
_PCT_CONFIDENCE = re.compile(r"\b(confiden\w*|certain\w*|sure|probab\w*|likel\w*)\b[^.]{0,40}?\(?\b\d{1,3}(\.\d+)?\s*%|\b\d{1,3}(\.\d+)?\s*%\s*(confiden\w*|certain\w*|sure|probab\w*|likel\w*)", re.IGNORECASE)


def strip_probabilities(parsed: Any) -> tuple[Any, list[str]]:
    """Remove probability-like fields; report them and any '%-confidence' text found."""
    removed: list[str] = []

    def walk(node: Any, path: str) -> Any:
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                if _PROB_KEYS.match(str(k)):
                    removed.append(f"{path}.{k}")
                    continue
                out[k] = walk(v, f"{path}.{k}")
            return out
        if isinstance(node, list):
            return [walk(v, f"{path}[{i}]") for i, v in enumerate(node)]
        if isinstance(node, str) and _PCT_CONFIDENCE.search(node):
            removed.append(f"{path} (stated confidence in text)")
        return node

    return walk(parsed, "$"), removed


# --- policy claims -------------------------------------------------------------

_POLICY_KEYS = {"autonomy", "autonomy_level", "requires_approval", "approval", "approval_state",
                "approved", "skip_approval", "kill_switch"}


def policy_claims(parsed: Any) -> list[str]:
    """Fields in which the model tries to decide autonomy or approval itself."""
    if not isinstance(parsed, dict):
        return []
    return sorted(k for k in parsed if k in _POLICY_KEYS)


# --- the output pipeline -------------------------------------------------------

def check_output(
    raw: str,
    schema: dict,
    evidence_exists: Callable[[str], bool],
    allowed_tools: Iterable[str] | None = None,
    tool_key: str = "action",
) -> OutputCheck:
    decisions: list[GuardrailDecision] = []
    preserved = {"raw": raw}

    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        decisions.append(GuardrailDecision(OUTPUT, "json_parse", REJECT, f"model output is not valid JSON: {exc}", preserved))
        return OutputCheck(raw, None, decisions)
    if not isinstance(parsed, dict):
        decisions.append(GuardrailDecision(OUTPUT, "json_parse", REJECT, "model output is not a JSON object", preserved))
        return OutputCheck(raw, None, decisions)

    errors = validate(parsed, schema)
    if errors:
        decisions.append(GuardrailDecision(OUTPUT, "schema", REJECT, "; ".join(errors), preserved))
        return OutputCheck(raw, parsed, decisions)

    unknown = [eid for eid in cited_evidence_ids(parsed) if not evidence_exists(eid)]
    if unknown:
        decisions.append(GuardrailDecision(
            OUTPUT, "evidence_exists", REJECT,
            f"cited evidence not found in the store: {', '.join(unknown)}",
            {**preserved, "unknown_ids": unknown}))
        return OutputCheck(raw, parsed, decisions)

    cleaned, removed = strip_probabilities(parsed)
    if removed:
        decisions.append(GuardrailDecision(
            OUTPUT, "no_invented_probability", FLAG,
            "model-stated confidence removed; it is not a calibrated probability",
            {"removed": removed}))
    parsed = cleaned
    decisions.append(GuardrailDecision(OUTPUT, "schema_and_evidence", ALLOW, "parsed, valid, all evidence IDs exist"))

    if allowed_tools is not None and tool_key in parsed:
        allow = set(allowed_tools)
        tool = parsed.get(tool_key)
        if tool not in allow:
            decisions.append(GuardrailDecision(
                TOOL, "allowlist", REJECT, f"'{tool}' is not an allowlisted tool",
                {**preserved, "allowed": sorted(allow)}))
            return OutputCheck(raw, parsed, decisions)
        decisions.append(GuardrailDecision(TOOL, "allowlist", ALLOW, f"'{tool}' is allowlisted"))

    claims = policy_claims(parsed)
    if claims:
        decisions.append(GuardrailDecision(
            POLICY, "model_cannot_set_autonomy", REJECT,
            f"model output tried to set {', '.join(claims)}; autonomy and approval are decided by humans and the safety chain",
            {**preserved, "fields": claims}))
        return OutputCheck(raw, parsed, decisions)

    return OutputCheck(raw, parsed, decisions)


# --- budget --------------------------------------------------------------------

_VOLATILE = {"reasoning", "rationale", "note", "notes", "summary", "narrative"}


def plan_digest(parsed: dict) -> str:
    """Stable hash of a plan's substance (ignores free-text fields)."""
    core = {k: v for k, v in parsed.items() if k not in _VOLATILE}
    blob = json.dumps(core, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


@dataclass
class AgentBudget:
    max_agent_steps: int
    max_tool_calls: int
    max_tokens: int
    max_wall_clock_seconds: float
    max_identical_plans: int
    steps: int = 0
    tool_calls: int = 0
    tokens: int = 0
    elapsed_seconds: float = 0.0
    plan_counts: dict[str, int] = field(default_factory=dict)
    breached: GuardrailDecision | None = None

    @classmethod
    def from_config(cls, cfg: dict) -> AgentBudget:
        keys = ("max_agent_steps", "max_tool_calls", "max_tokens", "max_wall_clock_seconds", "max_identical_plans")
        missing = [k for k in keys if k not in cfg]
        if missing:
            raise ValueError(f"budget config missing: {', '.join(missing)}")
        return cls(**{k: cfg[k] for k in keys})

    def _breach(self, guard: str, reason: str, detail: dict) -> GuardrailDecision:
        self.breached = GuardrailDecision(BUDGET, guard, REJECT, reason, detail)
        return self.breached

    def record_step(self, tokens: int = 0, tool_call: bool = False, seconds: float = 0.0) -> GuardrailDecision | None:
        """Account for one agent step; returns a decision if a limit is now exceeded."""
        if self.breached:
            return self.breached
        self.steps += 1
        self.tool_calls += 1 if tool_call else 0
        self.tokens += max(0, tokens)
        self.elapsed_seconds += max(0.0, seconds)
        if self.steps > self.max_agent_steps:
            return self._breach("max_agent_steps", f"{self.steps} steps > {self.max_agent_steps}", {"steps": self.steps})
        if self.tool_calls > self.max_tool_calls:
            return self._breach("max_tool_calls", f"{self.tool_calls} tool calls > {self.max_tool_calls}", {"tool_calls": self.tool_calls})
        if self.tokens > self.max_tokens:
            return self._breach("max_tokens", f"{self.tokens} tokens > {self.max_tokens}", {"tokens": self.tokens})
        if self.elapsed_seconds > self.max_wall_clock_seconds:
            return self._breach("max_wall_clock_seconds", f"{self.elapsed_seconds:.1f}s > {self.max_wall_clock_seconds}s",
                                {"seconds": self.elapsed_seconds})
        return None

    def record_plan(self, parsed: dict) -> GuardrailDecision | None:
        """Count a plan that passed the other guardrails; repeated identical plans are a loop."""
        if self.breached:
            return self.breached
        digest = plan_digest(parsed)
        self.plan_counts[digest] = self.plan_counts.get(digest, 0) + 1
        count = self.plan_counts[digest]
        if count > self.max_identical_plans:
            return self._breach("max_identical_plans",
                                f"the same plan was proposed {count} times (limit {self.max_identical_plans}): loop detected",
                                {"plan_digest": digest, "count": count})
        return None
