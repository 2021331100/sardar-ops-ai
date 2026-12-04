"""tests/conftest.py keeps a developer's .env key out of the test run. Owner: Sagor."""

from __future__ import annotations

import os

from sardar.adapters.reasoning.factory import make_reasoning


def test_tests_run_without_an_anthropic_key():
    assert os.environ.get("ANTHROPIC_API_KEY") == ""


def test_the_default_llm_adapter_answers_from_rules_without_calling_the_model():
    reasoning = make_reasoning("llm", {}, ".")
    result = reasoning.complete("narrate", {"incident_id": "INC-0001"}, {"type": "object"})
    assert result.model.startswith("rules (AI_UNAVAILABLE")
