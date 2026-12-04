"""ID generation (CONTRACTS.md §1). Owner: Sagor. Standard library only.

Formats: INC-0001, PLAN-0001, ACT-0001, EVT-000001, RUN-0001, JOB-000001 (outbox jobs). Counters live in the store
(adapters/store), the domain only knows the format.
"""

from __future__ import annotations

from typing import Protocol

ID_FORMATS: dict[str, tuple[str, int]] = {
    "incident": ("INC", 4),
    "plan": ("PLAN", 4),
    "action": ("ACT", 4),
    "event": ("EVT", 6),
    "run": ("RUN", 4),
    "job": ("JOB", 6),
}


class IdGenerator(Protocol):
    def next_id(self, kind: str) -> str: ...


def format_id(kind: str, n: int) -> str:
    if kind not in ID_FORMATS:
        raise ValueError(f"unknown id kind: {kind}")
    prefix, width = ID_FORMATS[kind]
    return f"{prefix}-{n:0{width}d}"
