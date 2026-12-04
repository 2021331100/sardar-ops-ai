"""Shared test setup. Owner: Sagor.

config/adapters.yaml runs the demo with `reasoning: llm`, and most tests read that file. So a
developer's .env key would make `make test` call Claude: slow, paid and not repeatable. Tests
therefore run with no key, and the llm adapter falls back to rules (the same path as an outage).
Set SARDAR_TEST_LIVE_LLM=1 to keep the key for a deliberate live run.
"""

from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def _no_live_llm(monkeypatch):
    if os.environ.get("SARDAR_TEST_LIVE_LLM") != "1":
        # set, not deleted: the .env loader only fills variables that are not set
        monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    yield
