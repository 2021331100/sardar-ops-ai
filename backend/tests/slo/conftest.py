from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "backend" / "src"
if str(SRC) not in sys.path:  # until Sagor's pyproject sets pythonpath
    sys.path.insert(0, str(SRC))

from sardar.adapters.ingest.fixture_loader import FixtureLoader
from sardar.domain.slo.config import parse_slo_config

FIXTURES = Path(os.environ.get("SARDAR_FIXTURES_DIR", REPO / "pset_final" / "fixtures"))
MAKE_FIXTURES = REPO / "pset_final" / "tools" / "make_fixtures.py"


@lru_cache(maxsize=64)
def load_run(scenario: str, reading: str = "corrected", root: Path = FIXTURES) -> SimpleNamespace:
    loaded = FixtureLoader(root).load(scenario, reading)
    return SimpleNamespace(
        loaded=loaded,
        start=loaded.window_start,
        end=loaded.window_end,
        rps=loaded.requests_per_second,
        observations=[SimpleNamespace(**r) for r in loaded.requests],
        metrics=[SimpleNamespace(**m) for m in loaded.metrics],
    )


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: regenerates fixtures with another seed")


@pytest.fixture(scope="session")
def seed7_root(tmp_path_factory):
    """The whole fixture set regenerated with another seed, as judges may do."""
    if not MAKE_FIXTURES.exists():
        pytest.skip("organizer tools not present")
    from sardar.adapters.ingest.fixture_loader import generate_fixtures
    return generate_fixtures(MAKE_FIXTURES, 7, tmp_path_factory.mktemp("seed7"))


@pytest.fixture(scope="session")
def slo_raw() -> dict:
    return yaml.safe_load((REPO / "config" / "slo.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def slo_config(slo_raw):
    return parse_slo_config(slo_raw)
