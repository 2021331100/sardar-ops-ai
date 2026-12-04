from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "backend" / "src"
if str(SRC) not in sys.path:  # until Sagor's pyproject sets pythonpath
    sys.path.insert(0, str(SRC))

from sardar.domain.slo.config import parse_slo_config

FIXTURES = Path(os.environ.get("SARDAR_FIXTURES_DIR", REPO / "pset_final" / "fixtures"))


def load_run(scenario: str, reading: str = "corrected", root: Path = FIXTURES) -> SimpleNamespace:
    folder = root / "corrected" if reading == "corrected" else root
    data = json.loads((folder / f"scenario-{scenario}.compact.json").read_text(encoding="utf-8"))
    start = datetime.fromisoformat(data["window"]["start"])
    end = datetime.fromisoformat(data["window"]["end"])
    cols = data["request_observations"]["columns"]
    obs = []
    for n, row in enumerate(data["request_observations"]["rows"], start=1):
        rec = dict(zip(cols, row))
        rec["ts"] = start + timedelta(seconds=rec.pop("timestamp"))
        rec["id"] = f"REQ-{n:05d}"
        obs.append(SimpleNamespace(**rec))
    return SimpleNamespace(data=data, start=start, end=end, observations=obs,
                           rps=float(data["window"]["requests_per_second"]))


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: regenerates fixtures with another seed")


@pytest.fixture(scope="session")
def slo_raw() -> dict:
    return yaml.safe_load((REPO / "config" / "slo.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def slo_config(slo_raw):
    return parse_slo_config(slo_raw)
