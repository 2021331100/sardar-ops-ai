"""Safety facts for a run, read from the organizer fixture (SafetyFeed + RunLookup adapters).

Turns Part I `config_revisions` and Part II four-source `change_events` into CONTRACTS §3 ChangeEvents
and keeps the fixture context (controllers, sync windows, emergency pattern, remediation attempts).
Everything comes from the file; no scenario letter or record ID is known here. When Omi's
ChangeEventSource lands on main, `changes` can come from it instead (same type).
"""
from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from sardar.adapters.ingest.fixture_loader import FixtureError, FixtureLoader, to_utc
from sardar.adapters.remediation.storm import storm_attempts
from sardar.domain.errors import NotFound
from sardar.domain.remediation.ports import RunInfo, SafetySnapshot
from sardar.domain.types import ChangeEvent

_EMAIL = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$", re.IGNORECASE)
_BOT = re.compile(r"\[bot\]|(^|[^a-z])bot($|[^a-z])|-bot@|^(auto-sync|self-heal|argocd|flux|renovate|dependabot)\b",
                  re.IGNORECASE)
_PATH_KIND = {"destinationrules": "DestinationRule", "virtualservices": "VirtualService",
              "serviceentries": "ServiceEntry", "gateways": "Gateway", "peerauthentications": "PeerAuthentication"}


def actor_type(actor: str | None) -> str:
    """Same rule as Omi's attribution/actors.py: only an identified email is a human."""
    text = (actor or "").strip()
    if not text or text.lower().startswith("unknown"):
        return "unknown"
    if text.startswith("system:serviceaccount:"):
        return "service_account"
    if _BOT.search(text):
        return "bot"
    return "human" if _EMAIL.match(text) else "unknown"


def _dt(value: Any) -> datetime | None:
    return to_utc(value) if value else None


def _event(run_id: str, **kw: Any) -> ChangeEvent:
    base = dict(run_id=run_id, repo=None, path=None, object_kind=None, object_name=None, field=None,
                previous=None, current=None, sha=None, author=None, merged_by=None, message=None,
                is_emergency=False, change_record=None, merged_at=None, synced_at=None, raw={})
    base.update(kw)
    base["actor_type"] = actor_type(base["author"])
    base["at"] = _dt(base["at"])
    return ChangeEvent(**base)


def from_revision(run_id: str, rev: dict) -> ChangeEvent:
    return _event(
        run_id, id=str(rev["id"]), source="git", at=rev["committed_at"], repo=rev.get("repository"),
        path=rev.get("path"), object_kind=rev.get("object_kind"), object_name=rev.get("object_name"),
        field=rev.get("field"), previous=rev.get("previous_value"), current=rev.get("current_value"),
        sha=rev.get("commit_sha"), author=rev.get("author"), merged_by=rev.get("merged_by"),
        message=rev.get("message"), is_emergency=bool(rev.get("is_emergency")),
        change_record=rev.get("change_record"), merged_at=_dt(rev.get("merged_at")),
        synced_at=_dt(rev.get("synced_at")), raw=rev,
    )


def object_from_path(path: str | None) -> tuple[str | None, str | None]:
    if not path:
        return None, None
    parts = path.strip("/").split("/")
    if len(parts) >= 2 and parts[-2] in _PATH_KIND:
        return _PATH_KIND[parts[-2]], parts[-1].rsplit(".", 1)[0]
    return None, None


def from_change_event(run_id: str, n: int, ev: dict) -> ChangeEvent:
    source = str(ev.get("source"))
    common = dict(id=str(ev.get("id") or f"CHG-{n:03d}"), source=source, at=ev["at"], raw=ev)
    if source == "git":
        kind, name = object_from_path(ev.get("path"))
        return _event(run_id, **common, repo=ev.get("repo"), path=ev.get("path"), object_kind=kind,
                      object_name=name, field=ev.get("field"), previous=ev.get("previous"),
                      current=ev.get("current"), sha=ev.get("sha"), author=ev.get("author"),
                      merged_by=ev.get("merged_by"), message=ev.get("message"),
                      is_emergency=bool(ev.get("is_emergency")), change_record=ev.get("change_record"))
    if source == "k8s_audit":
        kind, _, name = str(ev.get("resource", "")).partition("/")
        return _event(run_id, **common, object_kind=kind or None, object_name=name or None, field=ev.get("field"),
                      previous=ev.get("previous"), current=ev.get("value"), author=ev.get("user"),
                      message=ev.get("note"))
    if source == "feature_flag":
        return _event(run_id, **common, object_kind="FeatureFlag", object_name=ev.get("flag"),
                      previous=ev.get("previous"), current=ev.get("current"), author=ev.get("actor"))
    return _event(run_id, **common, author=ev.get("initiated_by") or ev.get("controller"), message=ev.get("event"))


class FixtureSets:
    """The fixture set a run was replayed from: the shipped set, or the one generated for the run's seed.

    `seed_root(seed)` is Milon's replay.fixtures_root for that seed. Without it (tests, a single fixture
    directory) every run reads `default`. Loaders are cached per directory.
    """

    def __init__(self, default: str | Path, seed_root: Callable[[int], Path] | None = None) -> None:
        self.default = Path(default)
        self.seed_root = seed_root
        self._loaders: dict[Path, FixtureLoader] = {}

    def root(self, run: RunInfo) -> Path:
        if run.seed is None or self.seed_root is None:
            return self.default
        return Path(self.seed_root(int(run.seed)))

    def loader(self, run: RunInfo) -> FixtureLoader:
        root = self.root(run)
        if root not in self._loaders:
            self._loaders[root] = FixtureLoader(root)
        return self._loaders[root]


def advanced_file(loader: FixtureLoader, scenario: str) -> str | None:
    """The Part II file of a scenario, or None for a Part I scenario (or no index)."""
    try:
        infos = loader.list_scenarios()
    except FixtureError:
        return None
    info = next((i for i in infos if i.id == scenario), None)
    return info.file if info is not None and info.part != "I" else None


class FixtureSafetyFeed:
    def __init__(self, fixtures: str | Path | FixtureSets) -> None:
        self.sets = fixtures if isinstance(fixtures, FixtureSets) else FixtureSets(fixtures)

    def snapshot(self, run: RunInfo) -> SafetySnapshot:
        loader = self.sets.loader(run)
        advanced = advanced_file(loader, run.scenario)
        try:
            if advanced:
                data = loader.load_advanced(advanced)
                context = data.get("context") or {}
                changes = [from_change_event(run.id, i, e)
                           for i, e in enumerate(data.get("change_events") or [], start=1)]
            else:
                loaded = loader.load(run.scenario, run.reading)
                context = loaded.context
                changes = [from_revision(run.id, r) for r in loaded.config_revisions]
        except FixtureError as exc:
            raise NotFound(f"Fixture for run {run.id} not found", detail=str(exc)) from exc
        attempt = context.get("remediation_attempt")
        attempts = [attempt] if isinstance(attempt, dict) else []
        if advanced:
            # A revert the fixture already shows, and whether the symptom outlived it (metastable storm).
            attempts += storm_attempts(data, changes, run.sim_now)
        return SafetySnapshot(
            run=run, changes=tuple(changes), controllers=tuple(context.get("controllers") or ()),
            sync_windows=tuple(context.get("sync_windows") or ()),
            emergency_pattern=context.get("declared_emergency_pattern"),
            remediation_attempts=tuple(attempts), context=context,
        )


def run_info(run: Any) -> RunInfo:
    """A ScenarioRun (Milon's RunCatalog, the pipeline context) as the subset remediation keeps."""
    return RunInfo(run.id, run.scenario, run.reading, run.window_start, run.window_end, run.sim_now,
                   getattr(run, "seed", None))


class FixtureRunLookup:
    """RunLookup over the RunCatalog port (CONTRACTS §4: `get_run(run_id) -> ScenarioRun | None`).

    `extra` lets tests and the pipeline register runs directly (the stage registers ctx.run), so a plan
    can be made even before Milon's RunCatalogAdapter is on main. An unknown run is NOT_FOUND, never
    another run.
    """

    def __init__(self, db_path: str | Path, extra: dict[str, RunInfo] | None = None, catalog: Any = None) -> None:
        self.db_path = db_path
        self.extra = dict(extra or {})
        self.catalog = catalog

    def register(self, run: Any) -> None:
        info = run if isinstance(run, RunInfo) else run_info(run)
        self.extra[info.id] = info

    def run(self, run_id: str) -> RunInfo:
        if run_id in self.extra:
            return self.extra[run_id]
        found = self.catalog.get_run(run_id) if self.catalog is not None else None
        if found is not None:
            return run_info(found)
        raise NotFound(f"Run {run_id} not found", detail=f"no scenario run with id {run_id!r}; replay the scenario first")
