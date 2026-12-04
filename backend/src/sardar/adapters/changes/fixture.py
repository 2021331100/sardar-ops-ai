"""Fixture-backed ChangeEventSource (owner: Omi): serves changes normalised by the change ACL."""

from __future__ import annotations

from datetime import datetime

from sardar.adapters.changes.acl import normalise_changes, searched_sources
from sardar.domain.types import ChangeEvent


class FixtureChangeSource:
    def __init__(self) -> None:
        self._runs: dict[str, list[ChangeEvent]] = {}
        self._sources: list[str] = []

    def load(self, run_id: str, data: dict) -> list[ChangeEvent]:
        changes = [ChangeEvent(**rec) for rec in normalise_changes(data, run_id)]
        self._runs[run_id] = changes
        self._sources = searched_sources(data)
        return changes

    def list_changes(
        self, run_id: str, start: datetime, end: datetime, sources: list[str] | None = None
    ) -> list[ChangeEvent]:
        out = []
        for ch in self._runs.get(run_id, []):
            if sources and ch.source not in sources:
                continue
            when = ch.at or ch.synced_at
            # a change dated after the window is still returned: ranking rules it out with a reason
            if when is not None and when < start:
                continue
            out.append(ch)
        return out

    def get(self, run_id: str, change_id: str) -> ChangeEvent | None:
        return next((c for c in self._runs.get(run_id, []) if c.id == change_id), None)

    def searched_sources(self) -> list[str]:
        return list(self._sources)
