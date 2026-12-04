"""Ports (hexagonal architecture). Code form of CONTRACTS.md §4. Owner: Sagor. Standard library only."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from sardar.domain.events import DomainEvent
from sardar.domain.types import (
    Action,
    ActionResult,
    Anomaly,
    ChangeEvent,
    Incident,
    LogLine,
    MetricSample,
    PipelineContext,
    ReasoningResult,
    RequestObservation,
    ScenarioRun,
    Span,
    StageResult,
    Status,
)


class Clock(Protocol):
    def now(self) -> datetime: ...


class MetricsQuery(Protocol):  # Milon
    def requests(
        self, run_id: str, start: datetime, end: datetime, service: str | None = None
    ) -> list[RequestObservation]: ...

    def series(
        self, run_id: str, name: str, match: dict[str, str], start: datetime, end: datetime
    ) -> list[MetricSample]: ...

    def describe_query(self, name: str, match: dict[str, str]) -> str: ...  # PromQL or fixture query text


class LogQuery(Protocol):  # Omi
    def search(
        self,
        run_id: str,
        start: datetime,
        end: datetime,
        *,
        service: str | None = None,
        trace_id: str | None = None,
        request_id: str | None = None,
    ) -> list[LogLine]: ...

    def describe_query(self, **kw) -> str: ...


class TraceQuery(Protocol):  # Omi
    def trace(self, run_id: str, trace_id: str) -> list[Span]: ...

    def search(
        self,
        run_id: str,
        start: datetime,
        end: datetime,
        *,
        status: str | None = None,
        service: str | None = None,
    ) -> list[Span]: ...

    def describe_query(self, **kw) -> str: ...


class ChangeEventSource(Protocol):  # Omi
    def list_changes(
        self, run_id: str, start: datetime, end: datetime, sources: list[str] | None = None
    ) -> list[ChangeEvent]: ...

    def get(self, run_id: str, change_id: str) -> ChangeEvent | None: ...

    def searched_sources(self) -> list[str]: ...


class Reasoning(Protocol):  # Omi
    # task in {"classify_log", "assess_intent", "attribute", "narrate", "plan_step"}
    def complete(self, task: str, payload: dict, schema: dict) -> ReasoningResult: ...


class Remediation(Protocol):  # Ebratul
    def current(self, object_ref: str, field: str) -> str | None: ...

    def apply(self, action: Action, idempotency_key: str, dry_run: bool) -> ActionResult: ...

    def undo(self, action: Action, idempotency_key: str) -> ActionResult: ...

    def controller_state(self, object_ref: str) -> dict: ...  # self_heal, interval, sync_window, last_revert


class Notification(Protocol):  # Ebratul
    def notify(self, event: DomainEvent) -> None: ...


class AuditStore(Protocol):  # Sagor
    def append(
        self,
        events: list[DomainEvent],
        outbox: list[dict] | None = None,
        expected_version: int | None = None,
    ) -> None: ...  # one transaction

    def load(self, entity_id: str) -> list[DomainEvent]: ...

    def stream(self, after_seq: int = 0, limit: int = 500) -> list[DomainEvent]: ...

    def healthy(self) -> bool: ...


class IncidentViews(Protocol):  # Sagor (CQRS read side: the incidents_view projection)
    def get_incident(self, incident_id: str) -> Incident | None: ...

    def list_incidents(
        self, *, severity: str | None = None, status: str | None = None, service: str | None = None
    ) -> list[Incident]: ...

    def incidents_by_signature(self, signature: str) -> list[Incident]: ...  # newest first

    def incidents_by_group(self, run_id: str, group_key: str) -> list[Incident]: ...  # alert storm (O), newest first

    def history(self, entity_id: str) -> list[DomainEvent]: ...  # entity_id match OR correlation_id match


class IncidentCommand(Protocol):  # Sagor (driving port; API and worker change state only through this)
    def open(self, anomaly: Anomaly, actor: str) -> Incident: ...

    def get(self, incident_id: str) -> Incident: ...  # NotFound if missing

    def transition(
        self,
        incident_id: str,
        to: Status,
        reason: str,
        actor: str,
        role: str,
        payload: dict | None = None,
    ) -> Incident: ...  # InvalidTransition if not allowed

    def record(self, incident_id: str, event_type: str, actor: str, role: str, payload: dict) -> None: ...


class RunCatalog(Protocol):  # Milon implements (scenario_runs table); worker uses it to load a run
    def get_run(self, run_id: str) -> ScenarioRun | None: ...


class Stage(Protocol):  # each stage owner builds their own stage class
    name: str

    def run(self, ctx: PipelineContext) -> StageResult: ...
