"""F, G, H and M on a fixture set regenerated with another seed, as judges will do (Done criteria).

F and A run in test_api_flow.test_flow_on_a_fresh_seed. G, H and M run the same assertions as on the
organizer's set: the flows read every value, id and time from the fixture they are given.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_api_flow import flow_G, flow_H
from test_metastable import flow_M

from sardar.adapters.store.migrate import migrate
from sardar.app import config as app_config


@pytest.fixture
def seed_env(tmp_path, monkeypatch, seed7_root):
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "seed.db"))
    monkeypatch.setenv("SARDAR_FIXTURES_DIR", str(seed7_root))
    app_config.settings.cache_clear()
    migrate(app_config.settings().db_path)
    from sardar.app.main import create_app
    from sardar.app.routers.plans import remediation

    yield TestClient(create_app()), remediation(), Path(seed7_root)
    app_config.settings.cache_clear()


@pytest.mark.slow
@pytest.mark.parametrize("flow", [flow_G, flow_H, flow_M], ids=["G", "H", "M"])
def test_G_H_M_on_a_fresh_seed(seed_env, flow):
    client, services, root = seed_env
    flow(client, services, root)
