"""Composition hook for Omi's stages (owner: Omi).

``AttributeStage.from_services`` calls ``attribution_ports(services)``: the stage stays in
the domain, and the choice of adapters (SQLite evidence store, reasoning adapter from
``config/adapters.yaml``, Milon's MetricsQuery when it exists) is made here.
"""

from __future__ import annotations

import importlib
import os
from typing import Any

from sardar.adapters.logs.evidence import EvidenceRepo
from sardar.adapters.reasoning.factory import make_reasoning
from sardar.adapters.reasoning.learning_store import LearningStore
from sardar.app.config import REPO_ROOT, load_yaml

# Milon's per-run metric store (MetricsQuery); without it attribution runs on traces and logs
METRICS_QUERY = "sardar.adapters.ingest.observe_store:ObserveStore"
# Ebratul's wiring: its RemediationService holds the live autonomy policy (kill switch, levels, tools)
REMEDIATION_WIRE = "sardar.adapters.remediation.jobs:wire"


def _optional(path: str) -> Any | None:
    module, _, attr = path.partition(":")
    try:
        return getattr(importlib.import_module(module), attr)
    except (ModuleNotFoundError, AttributeError):
        return None


def indicators() -> dict[str, dict]:
    """The SLO indicators (config/slo.yaml, Milon's): id -> metric, kind and latency threshold.

    Attribution reads the metric of the indicator that fired, so a merchant or latency incident is
    judged on its own series rather than on the service-wide error rate.
    """
    slo = load_yaml("slo") or {}
    out: dict[str, dict] = {}
    for section in slo.values():
        for sli in (section.get("slis") or []) if isinstance(section, dict) else []:
            if sli.get("id") and sli.get("metric"):
                out.setdefault(str(sli["id"]), {"metric": sli["metric"], "kind": sli.get("kind"),
                                                "threshold_le": sli.get("threshold_le")})
    return out


def attribution_ports(services: Any) -> dict[str, Any]:
    repo = EvidenceRepo(services.store.db_path)
    agent_cfg = load_yaml("agent")
    choice = str(load_yaml("adapters").get("ports", {}).get("reasoning", "rules"))
    metrics_cls = _optional(METRICS_QUERY)
    logs, traces = live_evidence(repo)
    return {
        "logs": logs,
        "traces": traces,
        "changes": repo.changes(),
        "metrics": metrics_cls(services.store.db_path) if metrics_cls is not None else None,
        "config": {**agent_cfg.get("attribution", {}), "indicators": indicators()},
        "reasoning": make_reasoning(choice, agent_cfg.get("reasoning", {}), REPO_ROOT),
        "clock": services.clock,
        "budget": agent_cfg.get("budgets", {}),
        "allowed_tools": allowed_agent_tools(agent_cfg),
        "stop_reason": lambda incident_id: takeover_reason(services.store, incident_id),
        "autonomy": lambda incident_id: _autonomy(services, incident_id),
        "learned_rules": LearningStore(services.store.db_path).rules,
        "learned_rule_problems": LearningStore(services.store.db_path).rule_problems,
        "allowed_actions": allowed_plan_actions(agent_cfg),
        "prior_proposals": lambda incident_id: prior_proposals(services.store, incident_id),
    }


_HTTP_CLIENTS: dict[str, Any] = {}


def _http_client(base_url: str) -> Any:
    """One pooled HTTP client per backend for the process; adapters are cheap and made per call."""
    import httpx

    if base_url not in _HTTP_CLIENTS:
        _HTTP_CLIENTS[base_url] = httpx.Client(timeout=10.0)
    return _HTTP_CLIENTS[base_url]


def live_evidence(repo: EvidenceRepo) -> tuple[Any, Any]:
    """Logs and traces from config/adapters.yaml: the evidence store, or Loki / Tempo in front of it."""
    ports = load_yaml("adapters").get("ports", {}) or {}
    logs, traces = repo.logs, repo.traces
    if ports.get("logs") == "loki":
        from sardar.adapters.logs.loki import DEFAULT_URL as LOKI_URL
        from sardar.adapters.logs.loki import LokiLogQuery

        url = os.environ.get("LOKI_URL") or LOKI_URL
        logs = LokiLogQuery(url, fallback=repo.logs, client=_http_client(url))
    if ports.get("traces") == "tempo":
        from sardar.adapters.traces.tempo import DEFAULT_URL as TEMPO_URL
        from sardar.adapters.traces.tempo import TempoTraceQuery

        url = os.environ.get("TEMPO_URL") or TEMPO_URL
        traces = TempoTraceQuery(url, fallback=repo.traces, client=_http_client(url))
    return logs, traces


def allowed_plan_actions(agent_cfg: dict) -> list[str]:
    """Actions a proposed plan may name: the recovery ladder and the write tools.

    Naming one is only a proposal; whether it runs is decided by the safety chain.
    """
    per_action = (agent_cfg.get("autonomy", {}) or {}).get("per_action", {}) or {}
    write = (agent_cfg.get("tools", {}) or {}).get("write", []) or []
    return sorted({*per_action, *write})


def prior_proposals(store: Any, incident_id: str) -> list[str]:
    """Digests of proposals the agent already handed over on this incident (identical-plan budget)."""
    from sardar.domain.agent.loop import PROPOSE_TOOLS, proposal_key

    out = []
    for event in store.history(incident_id):
        p = event.payload
        if event.type != "agent_step" or p.get("stage") != "agent" or p.get("tool") not in PROPOSE_TOOLS:
            continue
        if any(g.get("verdict") == "reject" for g in p.get("guardrails", [])):
            continue  # a rejected answer was never handed over
        out.append(proposal_key(p["tool"], p.get("args") or {}))
    return out


def _policy(services: Any) -> Any | None:
    """The live AutonomyPolicy, read when the agent runs (an operator may flip the kill switch)."""
    wire = _optional(REMEDIATION_WIRE)
    if wire is None:
        return None
    return wire(services).remediation.policy()


def _autonomy(services: Any, incident_id: str) -> str:
    """Effective level before each agent step. The kill switch makes it L0: read tools only.

    If the policy cannot be read, the agent gets L0 too (fail closed), never a guessed level.
    """
    try:
        policy = _policy(services)
    except Exception:  # policy store unreadable: observe only
        return "L0"
    if policy is None:
        return "L1"
    return policy.autonomy_for(incident_id).value


def allowed_agent_tools(agent_cfg: dict) -> list[str]:
    """Read and propose tools. Write tools are never offered to the agent.

    The kill switch is applied per step through ``_autonomy`` (L0 -> read tools only).
    """
    tools = agent_cfg.get("tools", {}) or {}
    return [*tools.get("read", []), *tools.get("propose", [])]


def takeover_reason(store: Any, incident_id: str) -> str | None:
    """A human took over if the history holds a takeover step (POST /incidents/{id}/agent/takeover)."""
    for event in reversed(store.history(incident_id)):
        if event.type == "agent_step" and event.payload.get("stage") == "takeover":
            return f"taken over by {event.actor}"
    return None


def correlation_ports(services: Any) -> dict[str, Any]:
    logs, traces = live_evidence(EvidenceRepo(services.store.db_path))
    return {"logs": logs, "traces": traces}
