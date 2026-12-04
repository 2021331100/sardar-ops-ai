# ADR-0001: Hexagonal architecture with a standard-library core and config-chosen adapters

- Status: accepted
- Owner: Sagor
- Requirements: statement §18–§19 (architecture patterns, "swap live", "enforce and test it"), R13, R17

## Context

The platform decides things that matter: whether an SLO is really burning, which change caused it, and whether a fix may run. Those decisions must be the same whether the telemetry comes from fixtures, a live Prometheus or a simulator, and whether the reasoning comes from Claude, from rules, or from a fault injector replaying bad model output (scenario R).

Four people build it in parallel within 24 hours, each owning one part (SLO, attribution, remediation, platform). Each part depends on the others only through data. Without a hard boundary, an attribution rule could end up calling SQLite directly, or a guard could import FastAPI. Then nobody could test a decision without a running database, and swapping an adapter during judging would mean editing code.

The statement asks for exactly this. It wants a core that does not import adapters, with a failing build if it does. It also wants one port switched to a second adapter during judging by configuration only, with the same incident run again.

## Decision

**Ports and adapters**, enforced by a test.

- `backend/src/sardar/domain/**` is the core: types, events, lifecycle, the pipeline runner, SLO maths, attribution rules, guardrails, the safety chain and the alert rules. It imports only the Python standard library, and not even all of that. `tests/test_architecture.py` parses every core module. It fails if anything outside `sys.stdlib_module_names` is imported, and also if an I/O module is (`sqlite3`, `os`, `pathlib`, `socket`, `subprocess`, `threading`, `time`, `logging` and others). Time comes in through the `Clock` port. Files and the network come in through adapters.
- `domain/ports.py` declares every port as a `typing.Protocol`: `MetricsQuery`, `LogQuery`, `TraceQuery`, `ChangeEventSource`, `Reasoning`, `Remediation`, `Notification`, `AuditStore`, `IncidentViews`, `IncidentCommand`, `RunCatalog`, `Stage` and `Clock`. The core depends on these Protocols and nothing else.
- `backend/src/sardar/adapters/**` implements them: fixture, SQLite, Prometheus, Claude, rules, fault and the simulated cluster. Adapters may import anything.
- `backend/src/sardar/app/**` is the outer layer. FastAPI routers and the worker translate HTTP and jobs into port calls, and `app/deps.py` wires adapters to ports.
- **Configuration chooses the adapter.** `config/adapters.yaml` names one adapter per port, and `deps.adapter_choices()` validates it against the allowed set. The file is read fresh on each request, so changing `reasoning: rules` to `reasoning: llm` takes effect on the next request with no restart and no code change.
- **Stages are Pipes and Filters.** `domain/pipeline.py` runs `collect → observe → correlate → attribute → decide → remediate → verify → learn`. Each stage reads and fills a typed `PipelineContext` and returns its events. Any stage can end the chain with a recorded reason. The runner, not the stage, makes the status changes between stages, so the lifecycle stays in one place (`domain/lifecycle.py`).
- **Extension points have fixed paths.** A stage class, a job handler or the run catalog is found by module path (`deps.STAGE_CLASSES`, `JOB_MODULES`, `RUN_CATALOG`). An owner who adds one does not need to edit anyone else's file.

## Consequences

- Every rule can be unit-tested in microseconds, with no database, network or clock. The SLO maths, attribution, guards, guardrails and alert rules are all pure functions over dataclasses. Most of the test suite works this way.
- Swapping an adapter live is a one-line config edit, and the incident that runs afterwards is the same incident.
- Cross-team contracts live in one file (`CONTRACTS.md`: types, ports, events, routes, tables), and the architecture test keeps the boundary from eroding under time pressure.
- Cost: some duplication at the boundary. Adapters translate fixture or SQLite rows into domain dataclasses (`domain/codec.py`, anti-corruption layers in `adapters/*/acl.py`). pydantic is used only in `app/` for HTTP validation, so request bodies are validated twice: once as JSON shape (pydantic), once as domain rules.
- Cost: the core cannot log or time itself. Spans are opened around stages by the runner, using a span factory injected from `app/telemetry.py`, so the core still never imports OpenTelemetry.
- Not done: the config schema accepts `loki`, `tempo`, `git`, `git_pr` and `log`, but those adapters are not written yet, and the `Notification` port has no adapter. Adding one is a new class behind an existing port, with no change to the core.
