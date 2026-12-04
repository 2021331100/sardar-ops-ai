"""Composition hook for Omi's stages (owner: Omi).

``AttributeStage.from_services`` calls ``attribution_ports(services)``: the stage stays in
the domain, and the choice of adapters (SQLite evidence store, reasoning adapter from
``config/adapters.yaml``, Milon's MetricsQuery when it exists) is made here.
"""

from __future__ import annotations

import importlib
from typing import Any

from sardar.adapters.logs.evidence import EvidenceRepo
from sardar.adapters.reasoning.factory import make_reasoning
from sardar.app.config import REPO_ROOT, load_yaml

# Milon's MetricsQuery adapter; used as soon as it exists, until then attribution runs on traces and logs
METRICS_QUERY = "sardar.adapters.metrics.query:FixtureMetricsQuery"


def _optional(path: str) -> Any | None:
    module, _, attr = path.partition(":")
    try:
        return getattr(importlib.import_module(module), attr)
    except (ModuleNotFoundError, AttributeError):
        return None


def attribution_ports(services: Any) -> dict[str, Any]:
    repo = EvidenceRepo(services.store.db_path)
    agent_cfg = load_yaml("agent")
    choice = str(load_yaml("adapters").get("ports", {}).get("reasoning", "rules"))
    metrics_cls = _optional(METRICS_QUERY)
    return {
        "logs": repo.logs,
        "traces": repo.traces,
        "changes": repo.changes(),
        "metrics": metrics_cls(services.store) if metrics_cls is not None else None,
        "config": agent_cfg.get("attribution", {}),
        "reasoning": make_reasoning(choice, agent_cfg.get("reasoning", {}), REPO_ROOT),
        "clock": services.clock,
        "budget": agent_cfg.get("budgets", {}),
        "allowed_tools": allowed_agent_tools(agent_cfg),
        "stop_reason": lambda incident_id: takeover_reason(services.store, incident_id),
    }


def allowed_agent_tools(agent_cfg: dict) -> list[str]:
    """Read and propose tools from config/agent.yaml. Write tools are never offered to the agent."""
    tools = agent_cfg.get("tools", {}) or {}
    return [*tools.get("read", []), *tools.get("propose", [])]


def takeover_reason(store: Any, incident_id: str) -> str | None:
    """A human took over if the history holds a takeover step (POST /incidents/{id}/agent/takeover)."""
    for event in reversed(store.history(incident_id)):
        if event.type == "agent_step" and event.payload.get("stage") == "takeover":
            return f"taken over by {event.actor}"
    return None


def correlation_ports(services: Any) -> dict[str, Any]:
    repo = EvidenceRepo(services.store.db_path)
    return {"logs": repo.logs, "traces": repo.traces}
