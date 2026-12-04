"""Fault reasoning adapter (owner: Omi): replays canned bad model outputs (scenario R).

Each call returns the next output of ``llm-faults.json`` in order, as raw text. The
guardrails must reject every one at its named layer; this adapter does not help them.
"""

from __future__ import annotations

import json
from pathlib import Path

from sardar.adapters.reasoning.claude_adapter import extract_json
from sardar.domain.types import ReasoningResult


class FaultReasoning:
    model = "fault"

    def __init__(self, path: str | Path) -> None:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self.outputs: list[dict] = list(data.get("outputs", []))
        self._next = 0

    def current_fault(self) -> dict | None:
        return self.outputs[self._next - 1] if 0 < self._next <= len(self.outputs) else None

    def complete(self, task: str, payload: dict, schema: dict) -> ReasoningResult:
        if not self.outputs:
            return ReasoningResult("", None, self.model, 0, 0, "unavailable")
        out = self.outputs[self._next % len(self.outputs)]
        self._next += 1
        raw = str(out.get("raw", ""))
        parsed = extract_json(raw)
        return ReasoningResult(raw, parsed, self.model, 0, 0, None if parsed is not None else "malformed")
