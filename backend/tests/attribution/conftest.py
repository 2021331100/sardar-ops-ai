import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "backend" / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

PSET = REPO / "pset_final"


def _load(rel: str) -> dict:
    path = PSET / "fixtures" / rel
    if not path.exists():
        pytest.skip(f"organizer pack not found: {path}")
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


@pytest.fixture(scope="session")
def load_fixture():
    return _load


@pytest.fixture(scope="session")
def pset_dir() -> Path:
    if not PSET.exists():
        pytest.skip("organizer pack not found")
    return PSET
