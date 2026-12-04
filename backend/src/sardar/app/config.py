"""Settings and YAML config loading. Owner: Sagor.

Paths resolve from the repo root so every process (API 8001/8002, worker, tests) sees the same files.
Environment overrides: SARDAR_DB, SARDAR_CONFIG_DIR, SARDAR_FIXTURES_DIR, SARDAR_INSTANCE.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (no extra dependency). Existing environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.split(" #", 1)[0].strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    repo_root: Path
    db_path: Path
    config_dir: Path
    fixtures_dir: Path
    instance: str


@lru_cache(maxsize=1)
def settings() -> Settings:
    _load_dotenv(REPO_ROOT / ".env")
    return Settings(
        repo_root=REPO_ROOT,
        db_path=Path(os.environ.get("SARDAR_DB", REPO_ROOT / "data" / "sardar.db")),
        config_dir=Path(os.environ.get("SARDAR_CONFIG_DIR", REPO_ROOT / "config")),
        fixtures_dir=Path(os.environ.get("SARDAR_FIXTURES_DIR", REPO_ROOT / "fixtures")),
        instance=os.environ.get("SARDAR_INSTANCE", "api-local"),
    )


def load_yaml(name: str) -> dict[str, Any]:
    """Read config/<name>.yaml fresh each call, so a config edit is picked up without a restart."""
    path = settings().config_dir / f"{name}.yaml"
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}
