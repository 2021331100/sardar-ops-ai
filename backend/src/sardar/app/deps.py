"""Dependency wiring: config/adapters.yaml decides which adapter serves each port. Owner: Sagor.

Changing a value in adapters.yaml (e.g. reasoning: rules -> llm) swaps the adapter with no code change
(statement §19 "swap live"). H0 version reads and validates the choices; adapters are registered by their
owners as they land.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass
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


# ---------------------------------------------------------------- store + incident command (step 2)

_stores: dict[str, Any] = {}


def store():
    """SqliteStore for the configured DB (AuditStore + IdGenerator + IncidentViews). One per DB path."""
    from sardar.adapters.store.sqlite_store import SqliteStore
    from sardar.app.config import settings

    path = str(settings().db_path)
    if path not in _stores:
        _stores[path] = SqliteStore(path)
    return _stores[path]


def clock():
    """Audit timestamps are wall-clock time. Scenario analysis uses the run's sim_now (FrozenClock) instead."""
    from sardar.adapters.clock import SystemClock

    return SystemClock()


def incident_command():
    from sardar.domain.incidents import IncidentCommandService
    from sardar.domain.types import Autonomy

    s = store()
    autonomy_cfg = load_yaml("safety").get("autonomy")  # Ebratul's file; optional `autonomy.default`
    default = str(autonomy_cfg.get("default", "L1")) if isinstance(autonomy_cfg, dict) else "L1"
    return IncidentCommandService(s, s, s, clock(), default_autonomy=Autonomy(default))


# ---------------------------------------------------------------- pipeline + worker wiring (step 3)
#
# Extension points owned by others. Each is optional until its owner lands it; the paths are fixed in
# CONTRACTS.md §4 so nobody has to edit this file:
#   - stage classes: STAGE_CLASSES below. A class with `from_services(services)` gets the Services bundle,
#     otherwise it is built with no arguments.
#   - RunCatalog (Milon):            sardar.adapters.ingest.runs:RunCatalogAdapter
#   - job handlers (Ebratul, any):   <module>.JOB_HANDLERS = {"execute_action": fn, "verify": fn}
#                                    <module>.PERIODIC = [fn, ...]   (e.g. approval timeouts)
#                                    with fn(payload: dict, services: Services) -> None / fn(services) -> None

STAGE_CLASSES: dict[str, str] = {
    "collect": "sardar.domain.slo.stage:CollectStage",
    "observe": "sardar.domain.slo.stage:ObserveStage",
    "correlate": "sardar.domain.correlate.stage:CorrelateStage",
    "attribute": "sardar.domain.attribution.stage:AttributeStage",
    "decide": "sardar.domain.remediation.stage:DecideStage",
    "remediate": "sardar.domain.remediation.stage:RemediateStage",
    "verify": "sardar.domain.verify.stage:VerifyStage",
    "learn": "sardar.domain.learn.stage:LearnStage",
}
RUN_CATALOG = "sardar.adapters.ingest.runs:RunCatalogAdapter"
JOB_MODULES: tuple[str, ...] = (
    "sardar.adapters.remediation.jobs",   # Ebratul: execute_action, verify, approval timeouts
)


def _import(path: str) -> Any:
    module, _, attr = path.partition(":")
    obj = importlib.import_module(module)
    return getattr(obj, attr) if attr else obj


def _optional(path: str) -> Any | None:
    """Import an extension point; None only when its module is not there yet (other errors surface)."""
    module = path.partition(":")[0]
    try:
        return _import(path)
    except ModuleNotFoundError as exc:
        if exc.name and (module == exc.name or module.startswith(exc.name + ".")):
            return None
        raise
    except AttributeError:
        return None


class MissingRunCatalog:
    """Used until Milon's RunCatalogAdapter exists: every lookup reports the run as unknown (never substituted)."""

    def get_run(self, run_id: str):
        return None


@dataclass
class Services:
    """What stages and job handlers may use. Built once per process."""

    store: Any
    command: Any
    clock: Any
    run_catalog: Any
    span: Callable[..., Any]

    def enqueue(self, topic: str, payload: dict, job_id: str | None = None) -> str:
        return self.store.enqueue(topic, payload, job_id=job_id)


def services() -> Services:
    from sardar.app.telemetry import span

    s = store()
    catalog_cls = _optional(RUN_CATALOG)
    catalog = catalog_cls(s) if catalog_cls is not None else MissingRunCatalog()
    return Services(store=s, command=incident_command(), clock=clock(), run_catalog=catalog, span=span)


def pipeline_stage_names() -> list[str]:
    names = load_yaml("adapters").get("pipeline", {}).get("stages")
    return list(names) if names else list(STAGE_CLASSES)


def build_pipeline(svc: Services):
    from sardar.domain.pipeline import Pipeline

    stages = []
    for name in pipeline_stage_names():
        if name not in STAGE_CLASSES:
            raise ValueError(f"config/adapters.yaml: unknown pipeline stage {name!r}; known: {list(STAGE_CLASSES)}")
        cls = _import(STAGE_CLASSES[name])
        stages.append(cls.from_services(svc) if hasattr(cls, "from_services") else cls())
    return Pipeline(stages, svc.command, span=svc.span)


def worker_settings() -> dict[str, float]:
    cfg = load_yaml("adapters").get("worker", {}) or {}
    return {
        "poll_seconds": float(cfg.get("poll_seconds", 0.5)),
        "heartbeat_seconds": float(cfg.get("heartbeat_seconds", 5)),
        "lease_seconds": float(cfg.get("lease_seconds", 60)),
        "max_attempts": int(cfg.get("max_attempts", 5)),
    }


def extra_job_handlers() -> tuple[dict[str, Callable], list[Callable]]:
    handlers: dict[str, Callable] = {}
    periodic: list[Callable] = []
    # adapters.yaml `worker.job_modules` adds modules (tests and chaos drills); the owned ones always load
    configured = load_yaml("adapters").get("worker", {}) or {}
    for module in (*JOB_MODULES, *(configured.get("job_modules") or [])):
        mod = _optional(module)
        if mod is None:
            continue
        handlers.update(getattr(mod, "JOB_HANDLERS", {}) or {})
        periodic.extend(getattr(mod, "PERIODIC", []) or [])
    return handlers, periodic


# ---------------------------------------------------------------- fail-closed (step 4, statement §14C)

def require_writable() -> None:
    """Call first in every endpoint that changes state (actions, approvals, PATCH, reopen ...).

    Remediation must not run when the platform cannot record what it did: if the store or its audit trail
    cannot take a write, refuse with DEGRADED_READ_ONLY (503). Reads keep working.
    """
    from sardar.domain.errors import DegradedReadOnly

    if not store().healthy():
        raise DegradedReadOnly(
            "Read-only degraded mode: the state store cannot take writes",
            detail="analysis and history stay readable; actions, approvals and closures are refused until it recovers",
        )
