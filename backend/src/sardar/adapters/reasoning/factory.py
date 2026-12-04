"""Pick the reasoning adapter from configuration (owner: Omi).

``llm`` is wrapped so that any failure (no key, breaker open, timeout, refusal) falls
back to the rules adapter. The result then says so in ``model`` (``rules (AI_UNAVAILABLE: ...)``),
which the UI shows as the fallback banner.
"""

from __future__ import annotations

from pathlib import Path

from sardar.adapters.reasoning.claude_adapter import ClaudeReasoning
from sardar.adapters.reasoning.fault_adapter import FaultReasoning
from sardar.adapters.reasoning.rules_adapter import RulesReasoning
from sardar.domain.types import ReasoningResult

FALLBACK_ERRORS = {"no_key", "breaker_open", "timeout", "unavailable", "refusal"}


class FallbackReasoning:
    def __init__(self, primary, fallback) -> None:
        self.primary = primary
        self.fallback = fallback

    def complete(self, task: str, payload: dict, schema: dict) -> ReasoningResult:
        result = self.primary.complete(task, payload, schema)
        if result.error not in FALLBACK_ERRORS:
            return result  # a malformed answer is not hidden: the output guardrail must see it
        backup = self.fallback.complete(task, payload, schema)
        return ReasoningResult(
            backup.raw_text,
            backup.parsed,
            f"rules (AI_UNAVAILABLE: {result.error})",
            result.tokens_in,
            result.tokens_out,
            backup.error,
        )


def make_reasoning(choice: str, config: dict, repo_root: str | Path = "."):
    if choice == "rules":
        return RulesReasoning()
    if choice == "fault":
        return FaultReasoning(Path(repo_root) / config.get("fault", {}).get("file", ""))
    if choice == "llm":
        return FallbackReasoning(ClaudeReasoning(config), RulesReasoning())
    raise ValueError(f"unknown reasoning adapter {choice!r} (use llm | rules | fault)")
