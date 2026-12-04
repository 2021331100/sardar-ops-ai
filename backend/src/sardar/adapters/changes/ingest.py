"""Replay hand-off for change records (owner: Omi): ``store_changes(run, records)``.

Milon's replay imports this by name. ``records`` is either part 1 ``config_revisions`` or
advanced ``change_events``; the shape tells which, and so which sources were searched.
``context`` may carry ``declared_emergency_pattern``; without it the ACL default applies.
"""

from __future__ import annotations

from typing import Any

from sardar.adapters.changes.acl import normalise_changes, searched_sources
from sardar.adapters.changes.sqlite import SqliteChangeSource
from sardar.app.config import settings
from sardar.domain.types import ChangeEvent, ScenarioRun


def as_payload(records: Any, context: dict | None = None) -> dict:
    rows = [r for r in records or [] if isinstance(r, dict)]
    key = (
        "config_revisions"
        if rows and "commit_sha" in rows[0] and "source" not in rows[0]
        else "change_events"
    )
    return {key: rows, "context": dict(context or {})}


def store_changes(run: ScenarioRun, records: Any, db_path=None, context: dict | None = None) -> int:
    data = as_payload(records, context)
    changes = [ChangeEvent(**r) for r in normalise_changes(data, run.id)]
    repo = SqliteChangeSource(db_path or settings().db_path, run.id)
    return repo.store_changes(run.id, changes, searched_sources(data))
