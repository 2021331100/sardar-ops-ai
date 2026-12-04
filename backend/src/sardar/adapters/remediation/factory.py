"""Builds RemediationService + VerifyService from explicit dependencies (no app imports here).

The routers call `build()` with Sagor's store / IncidentCommand / clock and the YAML dicts; tests call
it with a temp database and an in-memory run lookup.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sardar.adapters.remediation.fixture_feed import FixtureRunLookup, FixtureSafetyFeed, FixtureSets
from sardar.adapters.remediation.git_pr import GitPrAdapter
from sardar.adapters.remediation.gitops_controller_sim import GitOpsControllerSim
from sardar.adapters.remediation.sim_probe import SimTelemetryProbe
from sardar.adapters.remediation.simulated_cluster import SimulatedClusterFactory
from sardar.adapters.remediation.sqlite_repo import SqliteRemediationRepo
from sardar.domain.remediation.service import RemediationService
from sardar.domain.safety.config import parse_safety_config
from sardar.domain.verify.service import VerifyService


@dataclass
class Services:
    remediation: RemediationService
    verify: VerifyService
    runs: FixtureRunLookup


def fixtures_root(configured: Path, repo_root: Path) -> Path:
    """`make fixtures` copies pset_final/fixtures to fixtures/; fall back to the pack itself."""
    if (configured / "index.json").exists() or (configured / "corrected").exists():
        return configured
    return repo_root / "pset_final" / "fixtures"


def build(*, db_path: str | Path, fixtures: str | Path, safety_raw: dict, slo_raw: dict, command: Any, store: Any,
          clock: Any, runs: FixtureRunLookup | None = None, mode: Callable[[], str] | None = None,
          trace: Callable[..., Any] | None = None, seed_root: Callable[[int], Path] | None = None) -> Services:
    """`fixtures` is the shipped set; `seed_root(seed)` gives the set a seeded replay was made from, so the
    plan's change history and verify's windows come from the same data the run was ingested from."""
    config = parse_safety_config(safety_raw)
    sets = FixtureSets(fixtures, seed_root)
    runs = runs or FixtureRunLookup(db_path)
    git = GitPrAdapter(db_path)
    remediation = RemediationService(
        command=command, store=store, repo=SqliteRemediationRepo(db_path), feed=FixtureSafetyFeed(sets),
        runs=runs, clusters=SimulatedClusterFactory(db_path), config=config, clock=clock,
        git=git, sync=GitOpsControllerSim(db_path, git), mode=mode, trace=trace,
    )
    return Services(remediation, VerifyService(remediation, SimTelemetryProbe(sets, slo_raw)), runs)
