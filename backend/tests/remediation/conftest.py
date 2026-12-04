"""Shared helpers for the safety / ladder / policy tests (owner: Ebratul).

Fixture change records are turned into ChangeEvent-shaped objects here, the way Omi's
ChangeEventSource will hand them over. Everything is read from the fixture file, so a
judge-generated fixture set with another seed works the same way.
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "backend" / "src"
if str(SRC) not in sys.path:  # pyproject sets pythonpath; this keeps `pytest` from the repo root working
    sys.path.insert(0, str(SRC))

from sardar.domain.safety.config import parse_safety_config  # noqa: E402

PSET = REPO / "pset_final"
FIXTURES = Path(os.environ.get("SARDAR_FIXTURES_DIR", PSET / "fixtures"))
MAKE_FIXTURES = PSET / "tools" / "make_fixtures.py"

_EMAIL = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$", re.IGNORECASE)
_PATH_KIND = {"destinationrules": "DestinationRule", "virtualservices": "VirtualService",
              "serviceentries": "ServiceEntry", "gateways": "Gateway"}


def actor_type(actor: str | None) -> str:
    """Same rule as Omi's attribution/actors.py (only an email is a human)."""
    text = (actor or "").strip()
    if not text or text.lower().startswith("unknown"):
        return "unknown"
    if text.startswith("system:serviceaccount:"):
        return "service_account"
    if re.search(r"\[bot\]|^(auto-sync|self-heal|argocd|flux|renovate|dependabot)\b", text, re.IGNORECASE):
        return "bot"
    return "human" if _EMAIL.match(text) else "unknown"


def ts(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def change(**kw) -> SimpleNamespace:
    """A ChangeEvent with every CONTRACTS §3 field (defaults for the rest)."""
    base = dict(id="CHG-1", run_id="RUN-T", source="git", at=None, repo=None, path=None, object_kind=None,
                object_name=None, field=None, previous=None, current=None, sha=None, author=None,
                merged_by=None, actor_type="unknown", message=None, is_emergency=False, change_record=None,
                merged_at=None, synced_at=None, raw={})
    base.update(kw)
    if isinstance(base["at"], str):
        base["at"] = ts(base["at"])
    if "actor_type" not in kw:
        base["actor_type"] = actor_type(base["author"])
    return SimpleNamespace(**base)


def from_revision(rev: dict) -> SimpleNamespace:
    """Part I compact `config_revisions` row."""
    return change(
        id=rev["id"], source="git", at=rev["committed_at"], repo=rev.get("repository"), path=rev.get("path"),
        object_kind=rev.get("object_kind"), object_name=rev.get("object_name"), field=rev.get("field"),
        previous=rev.get("previous_value"), current=rev.get("current_value"), sha=rev.get("commit_sha"),
        author=rev.get("author"), merged_by=rev.get("merged_by"), message=rev.get("message"),
        is_emergency=bool(rev.get("is_emergency")), change_record=rev.get("change_record"),
        merged_at=ts(rev.get("merged_at")), synced_at=ts(rev.get("synced_at")), raw=rev,
    )


def _object_from_path(path: str | None) -> tuple[str | None, str | None]:
    if not path:
        return None, None
    parts = path.strip("/").split("/")
    if len(parts) >= 2 and parts[-2] in _PATH_KIND:
        return _PATH_KIND[parts[-2]], parts[-1].rsplit(".", 1)[0]
    return None, None


def from_event(n: int, ev: dict) -> SimpleNamespace:
    """Part II four-source `change_events` row (git | gitops | k8s_audit | feature_flag)."""
    source = ev.get("source")
    common = dict(id=f"CHG-{n:03d}", source=source, at=ev["at"], raw=ev)
    if source == "git":
        kind, name = _object_from_path(ev.get("path"))
        return change(**common, repo=ev.get("repo"), path=ev.get("path"), object_kind=kind, object_name=name,
                      field=ev.get("field"), previous=ev.get("previous"), current=ev.get("current"),
                      sha=ev.get("sha"), author=ev.get("author"), merged_by=ev.get("merged_by"),
                      message=ev.get("message"), is_emergency=bool(ev.get("is_emergency")),
                      change_record=ev.get("change_record"))
    if source == "k8s_audit":
        kind, _, name = str(ev.get("resource", "")).partition("/")
        return change(**common, object_kind=kind or None, object_name=name or None, field=ev.get("field"),
                      previous=ev.get("previous"), current=ev.get("value"), author=ev.get("user"),
                      message=ev.get("note"))
    if source == "feature_flag":
        return change(**common, object_kind="FeatureFlag", object_name=ev.get("flag"), previous=ev.get("previous"),
                      current=ev.get("current"), author=ev.get("actor"))
    return change(**common, author=ev.get("initiated_by") or ev.get("controller"), message=ev.get("event"))


def _read(path: Path) -> dict:
    if not path.exists():
        pytest.skip(f"organizer fixture not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=32)
def part1(scenario: str, root: str = str(FIXTURES)) -> SimpleNamespace:
    data = _read(Path(root) / "corrected" / f"scenario-{scenario}.compact.json")
    ctx = data.get("context") or {}
    return SimpleNamespace(
        data=data, context=ctx,
        sim_now=ts(ctx.get("decision_time") or data["window"]["end"]),
        changes=[from_revision(r) for r in data.get("config_revisions") or []],
    )


@lru_cache(maxsize=16)
def variant(name: str, root: str = str(FIXTURES)) -> SimpleNamespace:
    data = _read(Path(root) / "advanced" / "variants" / f"{name}.json")
    ctx = data.get("context") or {}
    return SimpleNamespace(
        data=data, context=ctx,
        sim_now=ts(ctx.get("decision_time") or data["window"]["end"]),
        changes=[from_event(i, e) for i, e in enumerate(data.get("change_events") or [], start=1)],
    )


def acceptance_case(case_id: str) -> dict:
    for name in ("cases-part1.json", "cases-part2.json"):
        data = _read(PSET / "tests" / "acceptance" / name)
        cases = data if isinstance(data, list) else data.get("cases", [])
        for c in cases:
            if c.get("id") == case_id:
                return c
    pytest.skip(f"acceptance case {case_id} not found")


@pytest.fixture(scope="session")
def safety_raw() -> dict:
    return yaml.safe_load((REPO / "config" / "safety.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def config(safety_raw):
    return parse_safety_config(safety_raw)


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: regenerates fixtures with another seed")


@pytest.fixture(scope="session")
def seed7_root(tmp_path_factory):
    """The whole fixture set regenerated with another seed, as judges may do."""
    if not MAKE_FIXTURES.exists():
        pytest.skip("organizer tools not present")
    from sardar.adapters.ingest.fixture_loader import generate_fixtures
    return generate_fixtures(MAKE_FIXTURES, 7, tmp_path_factory.mktemp("seed7"))


def make_action(config, kind: str = "roll_back", target: str = "DestinationRule/ledger-service", **kw):
    from sardar.domain.remediation.model import Action, Autonomy, IdempotencyClass, LadderLevel
    args = kw.pop("args", {"object_ref": target, "field": "trafficPolicy.connectionPool.tcp.maxConnections",
                           "from_value": "20", "to_value": "200", "via": "apply"})
    level = {"roll_back": LadderLevel.ROLL_BACK, "circuit_break": LadderLevel.CIRCUIT_BREAK,
             "escalate": LadderLevel.ESCALATE, "open_revert_pr": LadderLevel.ROLL_BACK}.get(kind, LadderLevel.REFRESH)
    required = config.per_action.get(f"{kind}_{args.get('scope')}") or config.per_action.get(kind, Autonomy.L3)
    defaults = dict(id="ACT-0001", plan_id="PLAN-0001", ladder_level=level, kind=kind, target=target, args=args,
                    idempotency_class=IdempotencyClass.IDEMPOTENT, reversible=True,
                    reversibility_note="field-level; undo restores the value", blast_radius="single_service",
                    required_autonomy=required, requires_approval=False, approval_state="not_required",
                    gate=[], undo=None)
    defaults.update(kw)
    return Action(**defaults)


def make_ctx(config, sim_now="2026-12-03T02:05:00+06:00", changes=(), run_context=None, **kw):
    from sardar.domain.safety.context import SafetyContext
    now = ts(sim_now) if isinstance(sim_now, str) else sim_now
    return SafetyContext.for_run(config, now, list(changes), run_context or {}, **kw)


@pytest.fixture
def kit(config):
    return SimpleNamespace(
        config=config, change=change, part1=part1, variant=variant, acceptance_case=acceptance_case,
        action=lambda **kw: make_action(config, **kw), ctx=lambda **kw: make_ctx(config, **kw), ts=ts,
        fixture_json=lambda rel: _read(FIXTURES / rel),
    )


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """API on a temp database with the organizer fixtures: (TestClient, remediation Services)."""
    pack = PSET / "fixtures"
    if not pack.exists():
        pytest.skip("organizer pack not present")
    from fastapi.testclient import TestClient

    from sardar.adapters.store.migrate import migrate
    from sardar.app import config as app_config

    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "flow.db"))
    monkeypatch.setenv("SARDAR_FIXTURES_DIR", str(pack))
    app_config.settings.cache_clear()
    migrate(app_config.settings().db_path)
    from sardar.app.main import create_app
    from sardar.app.routers.plans import remediation

    yield TestClient(create_app()), remediation()
    app_config.settings.cache_clear()

