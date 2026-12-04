"""Dependency wiring: config/adapters.yaml decides which adapter serves each port. Owner: Sagor.

Changing a value in adapters.yaml (e.g. reasoning: rules -> llm) swaps the adapter with no code change
(statement §19 "swap live"). H0 version reads and validates the choices; adapters are registered by their
owners as they land.
"""

from __future__ import annotations

from typing import Any

from sardar.app.config import load_yaml

ALLOWED: dict[str, set[str]] = {
    "metrics": {"fixture", "prometheus"},
    "logs": {"fixture", "loki"},
    "traces": {"fixture", "tempo"},
    "changes": {"fixture", "git"},
    "reasoning": {"llm", "rules", "fault"},
    "remediation": {"simulated", "git_pr"},
    "notification": {"in_app", "log"},
    "store": {"sqlite"},
    "clock": {"system", "frozen"},
}


def adapter_choices() -> dict[str, str]:
    cfg: dict[str, Any] = load_yaml("adapters")
    ports = cfg.get("ports", {})
    choices: dict[str, str] = {}
    for port, allowed in ALLOWED.items():
        value = str(ports.get(port, sorted(allowed)[0]))
        if value not in allowed:
            raise ValueError(f"config/adapters.yaml: ports.{port}={value!r} is not one of {sorted(allowed)}")
        choices[port] = value
    return choices


def fixture_reading() -> str:
    reading = str(load_yaml("adapters").get("fixtures", {}).get("reading", "corrected"))
    if reading not in {"corrected", "part1"}:
        raise ValueError(f"config/adapters.yaml: fixtures.reading={reading!r} must be corrected | part1")
    return reading
