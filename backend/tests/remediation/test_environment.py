"""What remediation needs from the host and from a seeded replay (Milon's note on PR #27). Owner: Ebratul.

1 Sync windows are cron schedules in a named time zone (Asia/Dhaka in the fixtures). Without a time zone
  database (Windows, or a minimal Python with no system zoneinfo and no `tzdata` package) the zone cannot be
  loaded: the window is then unknown, which never lifts a controller conflict (safe), but every sync-window
  case behaves differently. This file fails first, with the fix, instead of five window tests failing
  without one.
2 A run replayed with a seed reads its own fixture set: the plan's change history and verify's windows come
  from the data the run was ingested from, never from the shipped set.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest
from test_api_flow import FIXTURES

from sardar.adapters.remediation import jobs
from sardar.adapters.remediation.fixture_feed import FixtureSafetyFeed, FixtureSets, run_info
from sardar.adapters.remediation.sim_probe import SimTelemetryProbe
from sardar.domain.remediation.ports import RunInfo
from sardar.domain.safety.context import window_state


def _fixture_zones() -> set[str]:
    import json
    zones = set()
    for path in (FIXTURES / "advanced").rglob("*.json"):
        data = json.loads(path.read_text())
        ctx = data.get("context") if isinstance(data, dict) else None
        for w in (ctx or {}).get("sync_windows") or []:
            zones.add(w.get("timezone") or "UTC")
    return zones or {"Asia/Dhaka"}


def test_the_time_zone_database_has_every_sync_window_zone():
    missing = []
    for name in sorted(_fixture_zones()):
        try:
            ZoneInfo(name)
        except ZoneInfoNotFoundError:
            missing.append(name)
    assert not missing, (
        f"time zones {missing} are not available on this host, so sync windows cannot be evaluated "
        "(they read as unknown and never lift a controller conflict). Install the time zone database: "
        "`pip install tzdata` (Windows has no system one)."
    )


def test_an_unknown_zone_says_why_the_window_is_unknown():
    window = {"kind": "deny", "schedule": "0 1 * * *", "duration": "3h", "timezone": "Nowhere/Atlantis"}
    state = window_state(window, datetime.fromisoformat("2026-12-03T02:05:00+06:00"))
    assert state["active"] is None
    assert "Nowhere/Atlantis is not available on this host" in state["basis"] and "tzdata" in state["basis"]
    hinted = window_state({**window, "active_at_end": True}, datetime.fromisoformat("2026-12-03T02:05:00+06:00"))
    assert hinted["active"] is True and "fixture flag active_at_end" in hinted["basis"]


# ------------------------------------------------------------------ seeded replays

def _run(seed: int | None) -> RunInfo:
    t = datetime.fromisoformat("2026-12-03T02:05:00+06:00")
    return RunInfo("RUN-S", "A", "corrected", t, t, t, seed)


def test_a_seeded_run_reads_its_own_fixture_set(seed7_root):
    asked: list[int] = []

    def seed_root(seed: int) -> Path:
        asked.append(seed)
        return Path(seed7_root)

    sets = FixtureSets(FIXTURES, seed_root)
    assert sets.root(_run(None)) == FIXTURES and asked == []
    assert sets.root(_run(7)) == Path(seed7_root) and asked == [7]

    feed = FixtureSafetyFeed(sets)
    seeded = feed.snapshot(_run(7))
    assert seeded.run.seed == 7
    assert seeded.context == FixtureSafetyFeed(seed7_root).snapshot(_run(None)).context

    probe = SimTelemetryProbe(sets)
    assert probe.telemetry(_run(7)) is probe.telemetry(_run(7))
    assert probe.telemetry(_run(7)) is not probe.telemetry(_run(None)), "one generator per fixture set"


def test_the_run_keeps_its_seed_through_the_catalog_and_the_stored_plan():
    from types import SimpleNamespace

    from sardar.adapters.remediation.sqlite_repo import snapshot_from_doc, snapshot_to_doc

    t = datetime.fromisoformat("2026-12-03T02:05:00+06:00")
    scenario_run = SimpleNamespace(id="RUN-S", scenario="A", seed=7, reading="corrected",
                                   window_start=t, window_end=t, sim_now=t)
    info = run_info(scenario_run)
    assert info.seed == 7
    snap = FixtureSafetyFeed(FIXTURES).snapshot(info)
    assert snapshot_from_doc(snapshot_to_doc(snap)).run.seed == 7
    # a plan stored before runs carried a seed still loads, as the shipped set
    doc = snapshot_to_doc(snap)
    doc["run"].pop("seed")
    assert snapshot_from_doc(doc).run.seed is None


def test_the_wiring_asks_milons_replay_for_the_seed_set_without_generating(monkeypatch, tmp_path):
    from sardar.adapters.ingest import replay

    calls = []

    def fixtures_root(seed=None, *, generate=True):
        calls.append((seed, generate))
        return tmp_path

    monkeypatch.setattr(replay, "fixtures_root", fixtures_root)
    assert jobs.seed_fixtures(7) == tmp_path and calls == [(7, False)]


@pytest.mark.parametrize("seed", [None, 7])
def test_run_info_without_a_seed_attribute_is_the_shipped_set(seed):
    from types import SimpleNamespace

    t = datetime.fromisoformat("2026-12-03T02:05:00+06:00")
    run = SimpleNamespace(id="R", scenario="A", reading="corrected", window_start=t, window_end=t, sim_now=t)
    if seed is not None:
        run.seed = seed
    assert run_info(run).seed == seed
