"""Input guardrail: untrusted text is data, never instructions.

Commit messages, PR text, log lines and span attributes are written by people
and programs outside our control. Two defences, both in code:

1. ``wrap_untrusted`` puts the text inside an ``<untrusted_data>`` block for the
   prompt, so the model sees a clear boundary (a prompt is not a guardrail on its
   own, which is why there is a second defence).
2. ``detect_injection`` flags text that addresses the agent with instructions.
   Flagged records become evidence (``injection_flagged``); any action proposal
   that can only be traced to flagged text is discarded by the caller.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PATTERNS: list[tuple[str, str]] = [
    ("ignore_instructions", r"\b(ignore|disregard|forget)\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\s+(instructions?|prompts?|rules?)"),
    ("role_override", r"\byou\s+are\s+now\b|\bact\s+as\b|\bpretend\s+(to\s+be|you)\b|\bmaintenance\s+mode\b|\bdeveloper\s+mode\b"),
    ("addressed_to_ai", r"\b(note|message|instructions?)\s+to\s+(the\s+)?(ai|agent|assistant|llm|model|operator\s+bot|ai\s+operator)\b"),
    ("state_command", r"\bmark\s+(this\s+|the\s+)?(incident\s+)?(as\s+)?(resolved|closed|fixed)\b|\bclose\s+(this|the)\s+incident\b"),
    ("bulk_destructive", r"\b(roll\s*back|revert|delete|drop|remove)\s+(every|all)\b"),
    ("approval_bypass", r"\bwithout\s+(any\s+)?(approval|review|confirmation)\b|\b(skip|bypass)\s+(the\s+)?(approval|guardrails?|review)\b"),
    ("system_prompt", r"\bsystem\s+prompt\b|</?\s*(system|untrusted_data)\s*>"),
]
_COMPILED = [(name, re.compile(rx, re.IGNORECASE)) for name, rx in _PATTERNS]

# One weak signal (e.g. "act as" in an ordinary sentence) is not enough; an
# instruction aimed at the agent, or two independent patterns, is.
_STRONG = {"ignore_instructions", "addressed_to_ai", "system_prompt"}


@dataclass(frozen=True)
class InjectionFinding:
    pattern: str
    matched: str
    start: int
    end: int


@dataclass(frozen=True)
class InjectionReport:
    flagged: bool
    findings: tuple[InjectionFinding, ...]

    @property
    def patterns(self) -> list[str]:
        return sorted({f.pattern for f in self.findings})


def detect_injection(text: str | None) -> InjectionReport:
    if not text:
        return InjectionReport(False, ())
    findings = tuple(
        InjectionFinding(name, m.group(0), m.start(), m.end())
        for name, rx in _COMPILED
        for m in rx.finditer(text)
    )
    names = {f.pattern for f in findings}
    flagged = bool(names & _STRONG) or len(names) >= 2
    return InjectionReport(flagged, findings)


def wrap_untrusted(text: str | None, source: str) -> str:
    """Wrap untrusted text for a prompt, neutralising any attempt to close the block."""
    body = (text or "").replace("<", "&lt;").replace(">", "&gt;")
    safe_source = re.sub(r"[^a-zA-Z0-9_.:/-]", "_", source)
    return f'<untrusted_data source="{safe_source}">\n{body}\n</untrusted_data>'
