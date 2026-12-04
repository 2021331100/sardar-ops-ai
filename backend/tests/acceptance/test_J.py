"""Acceptance J: delayed effect (cases-part2.json). Owner: Omi.

Expected: attribution by mechanism; the recent commit explicitly ruled out.

Which changes are "the recent commit" and "the limit cut" is read from the fixture's own
change events. In the organizer's generator the overflow is computed only for the last
three hours and the diurnal peak falls outside them, so the shipped file holds no failure
above baseline. The platform then declines and ranks the limit cut by mechanism; if a
fixture does carry the overflow, the same test expects it attributed.
"""

from __future__ import annotations

from omi_support import attribution, case, env, fixtures, fresh_fixtures, load, run_case  # noqa: F401

CASE = case("cases-part2.json", "J")


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def test_J_attribution_by_mechanism_and_the_recent_commit_ruled_out(env, fixtures):  # noqa: F811
    data = load(fixtures, CASE["fixture"])
    att = attribution(env[0], run_case(env, data))

    commits = sorted((c for c in data["change_events"] if c["source"] == "git"), key=lambda c: c["at"])
    recent = commits[-1]
    assert any(recent["sha"] in r["description"] for r in att["ruled_out"]), "the recent commit is ruled out"
    assert all(recent["sha"] not in (c["change_event_id"] or "") for c in att["candidates"])

    cuts = [
        c
        for c in commits
        if "connectionPool" in (c.get("field") or "")
        and _num(c.get("current")) is not None
        and _num(c.get("previous")) is not None
        and _num(c["current"]) < _num(c["previous"])
    ]
    cut = cuts[-1]
    top = att["candidates"][0]
    assert top["field"] == cut["field"] and (top["previous"], top["current"]) == (
        cut["previous"],
        cut["current"],
    )
    if att["verdict"] == "attributed":
        assert att["cause"]["field"] == cut["field"]
    else:
        assert att["verdict"] == "declined" and att["failure_mode"] is None
        assert any("baseline" in m for m in att["missing_evidence"])
        assert "latent" in top["mechanism"]
