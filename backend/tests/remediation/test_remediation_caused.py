"""Scenario H: the attributed cause is a remediation that already ran. Owner: Ebratul.

H's history: a human set the ledger pool limit from 0 to 20, then an earlier remediation rolled it back to 0,
which the upstream rejects. Attribution names that remediation as the cause (`source: remediation`, previous
"20", current "0"; Omi's acl.from_remediation_attempt). Rolling it back would restore 20, the value the
remediation was reverting: both revisions are broken. The ladder offers no automatic step, roll_back least of
all, and the plan escalates with the evidence bundle.

The cause is read from the fixture through the same ingest Omi's attribution uses, on the shipped set and on
a set regenerated with another seed. Nothing names a record ID, a value or a time.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_api_flow import AGENT, FIXTURES, events, flow_H, open_attributed, status

from sardar.adapters.changes.acl import normalise_changes
from sardar.domain.remediation.ladder import build_plan

NOW = datetime.fromisoformat("2026-12-03T02:05:00+06:00")
AUTOMATIC = {"retry_with_backoff", "refresh_credentials", "circuit_break", "fall_back", "roll_back",
             "open_revert_pr", "quarantine", "load_shed"}


def _fixture(root: Path) -> dict:
    return json.loads((Path(root) / "corrected" / "scenario-H.compact.json").read_text(encoding="utf-8"))


def remediation_cause(root: Path) -> tuple[dict, dict]:
    """The attribution cause for H's remediation change, and the fixture's attempt record."""
    data = _fixture(root)
    change = next(c for c in normalise_changes(data, "RUN-H") if c["source"] == "remediation")
    cause = {"object_ref": f"{change['object_kind']}/{change['object_name']}", "field": change["field"],
             "previous": change["previous"], "current": change["current"], "change_event_id": change["id"],
             "source": "remediation", "mechanism": "upstream rejects the value", "rank": 1,
             "reason": "the upstream rejected the value the remediation applied", "evidence": []}
    return cause, data["context"]["remediation_attempt"]


def attribution(cause: dict) -> SimpleNamespace:
    return SimpleNamespace(verdict="attributed", cause=SimpleNamespace(**cause), failure_mode="host_ejection",
                           intent="unknown", candidates=[], missing_evidence=[])


def impact() -> SimpleNamespace:
    return SimpleNamespace(service="payments-api", scope="service", affected_pods=(),
                           affected_routes=(SimpleNamespace(route="/v1/payments", total=1000, bad=200),))


def plan(config, cause: dict, attempts=()):
    return build_plan(attribution(cause), impact(), config, plan_id="PLAN-H", incident_id="INC-H",
                      created_at=NOW, previous_attempts=list(attempts))


def _sets(request) -> list[Path]:
    return [FIXTURES, Path(request.getfixturevalue("seed7_root"))]


@pytest.mark.parametrize("which", ["shipped", "seed7"])
def test_a_remediation_cause_is_never_rolled_back_again(config, request, which):
    root = FIXTURES if which == "shipped" else Path(request.getfixturevalue("seed7_root"))
    cause, attempt = remediation_cause(root)
    assert cause["current"] == attempt["applied_value"], "the cause is the value the remediation applied"

    result = plan(config, cause, [attempt])
    kinds = [a.kind for a in result.plan.actions]
    assert kinds == ["escalate"], "no automatic step: a human chooses the next value"
    assert not AUTOMATIC & set(kinds)
    assert result.basis["state"] == "remediation_caused"
    note = result.basis["state_note"]
    assert "remediation that already ran" in note and cause["previous"] in note

    rb = next(s.reason for s in result.skipped if s.kind == "roll_back")
    assert "remediation that already ran" in rb and f"restores {cause['previous']}" in rb
    assert {s.kind for s in result.skipped} >= {"roll_back", "circuit_break", "fall_back"}
    esc = result.plan.actions[0]
    assert "remediation that already ran" in esc.args["reason"]


def test_the_source_mark_alone_is_enough(config):
    """Attribution's mark holds even when the attempt record is not in the history passed to the ladder."""
    cause, _ = remediation_cause(FIXTURES)
    result = plan(config, cause)
    assert [a.kind for a in result.plan.actions] == ["escalate"]
    assert result.basis["state"] == "remediation_caused"


def test_a_roll_back_this_incident_applied_is_recognised_by_its_value(config):
    """No source mark (a cause from another adapter), but a roll_back earlier in this incident set the very
    value the cause is now at: the same reading, matched on target and value."""
    cause, _ = remediation_cause(FIXTURES)
    unmarked = {**cause, "source": "kubernetes"}
    ours = {"action": "roll_back", "target": cause["object_ref"], "applied_value": cause["current"],
            "at": NOW.isoformat(), "note": "applied earlier in this incident and did not verify"}
    result = plan(config, unmarked, [ours])
    assert [a.kind for a in result.plan.actions] == ["escalate"]
    assert "applied earlier in this incident" in result.basis["state_note"]
    # another object, or another value, is not that remediation
    other = {**ours, "target": "DestinationRule/another-service"}
    assert plan(config, unmarked, [other]).basis.get("state") != "remediation_caused"
    stale = {**ours, "applied_value": cause["previous"]}
    assert plan(config, unmarked, [stale]).basis.get("state") != "remediation_caused"


def test_the_human_change_before_it_keeps_the_ordinary_ladder(config):
    """The git change the remediation undid is an ordinary cause: its previous value is unsafe, so roll_back
    is skipped for that reason, and the ladder still offers its other rungs."""
    cause, attempt = remediation_cause(FIXTURES)
    human = {**cause, "previous": cause["current"], "current": cause["previous"], "source": "git"}
    result = plan(config, human, [attempt])
    assert result.basis.get("state") != "remediation_caused"
    assert "roll_back" not in [a.kind for a in result.plan.actions]
    assert "previous revision is broken too" in next(s.reason for s in result.skipped if s.kind == "roll_back")


@pytest.mark.parametrize("which", ["shipped", "seed7"])
def test_H_with_the_remediation_cause_escalates_at_once_with_the_bundle(env, request, which):
    client, services = env
    root = FIXTURES if which == "shipped" else Path(request.getfixturevalue("seed7_root"))
    cause, _ = remediation_cause(root)
    inc = open_attributed(services, "H", root=root, cause_doc=cause)
    out = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()
    assert [a["kind"] for a in out["plan"]["actions"]] == ["escalate"]
    assert out["plan"]["ladder"]["basis"]["state"] == "remediation_caused"
    assert out["next"] == "escalated"
    assert status(client, inc) == "ESCALATED"
    assert not events(client, inc, "action_executed"), "nothing ran"
    bundle = events(client, inc, "incident_escalated")[-1]["payload"]["evidence_bundle"]
    assert bundle["attribution"]["cause"]["source"] == "remediation"
    assert bundle["plan"]["id"] == out["plan"]["id"]


def test_H_with_the_human_change_as_cause_is_unchanged(env):
    """The existing H flow (cause: the human change) still ends escalated with no endless retry."""
    flow_H(*env)
