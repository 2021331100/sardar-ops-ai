# C4 level 2: Containers

Owner: Sagor. The processes that make up SARDAR OPS AI on one machine (R17) and how they talk.

```mermaid
flowchart TB
    user["Users (4 demo roles)<br/>[person]"]

    subgraph host["One host (workstation or VPS)"]
        web["Web UI<br/>[React 18 + Vite, TypeScript]<br/>:5173 in dev; polls the API every 2 s"]
        lb["Load balancer<br/>[nginx]<br/>:8080; routes /api to both instances,<br/>drops one that errors or returns 502/503"]
        api1["API instance api-8001<br/>[FastAPI, Python 3.11+]<br/>reads, commands, enqueues jobs;<br/>never runs remediation inline"]
        api2["API instance api-8002<br/>[FastAPI, Python 3.11+]<br/>same code, same store"]
        worker["Worker<br/>[Python process]<br/>claims outbox jobs with a lease;<br/>runs the eight-stage pipeline, actions, verification;<br/>heartbeat + alert evaluation"]
        db[("State store<br/>[SQLite, WAL]<br/>events (append-only), outbox, incidents_view,<br/>idempotency keys, evidence, runs, alerts, own telemetry")]
        cfg[/"Configuration<br/>[YAML]<br/>adapters, slo, agent, safety"/]
    end

    llm["Anthropic Claude API<br/>[external, optional]"]
    collector["OTel Collector<br/>[optional]<br/>pset_final/stack"]

    user -->|HTTPS/HTTP| web
    web -->|"JSON /api, X-Role, X-Actor"| lb
    lb --> api1 & api2
    api1 & api2 -->|"SQL: append events + outbox in one transaction"| db
    worker -->|"SQL: claim job (lease), append events"| db
    api1 & api2 & worker -->|"read on each request / job"| cfg
    worker -->|"reasoning port (llm adapter), circuit breaker llm"| llm
    api1 & api2 & worker -.->|"OTLP when OTEL_EXPORTER_OTLP_ENDPOINT is set"| collector
```

## How the pieces depend on each other

| From | To | What flows | If the target is down |
|---|---|---|---|
| nginx | API instances | every `/api` request | the other instance answers (`proxy_next_upstream`); `/ready` is 503 only when an instance cannot read its store |
| API | store | reads; commands as one transaction (events + outbox + projection) | `/ready` 503 when unreadable; read-only mode with `DEGRADED_READ_ONLY` on writes when the write lock cannot be taken |
| API | worker | nothing directly: jobs go through the `outbox` table | the API stays up, the list stays readable, jobs wait in the queue; the `worker_stall` alert fires (dead-man's switch, evaluated by the API too) |
| worker | store | lease, events, heartbeat | the job's lease expires and it runs again; side effects are keyed by idempotency key, so they apply once |
| worker | Claude API | prompts (untrusted text fenced) | on a failure, timeout, open breaker or missing key the rules adapter answers and the record says `AI_UNAVAILABLE` |

## Inside the API and the worker: ports and adapters

The domain core (`backend/src/sardar/domain/**`) is standard library only, and `tests/test_architecture.py` fails the build if it imports anything else. Adapters (`backend/src/sardar/adapters/**`) implement the ports in `domain/ports.py`, and `config/adapters.yaml` picks one per port at run time. See [ADR-0001](../adr/0001-hexagonal-architecture.md) and [ADR-0002](../adr/0002-event-sourcing-outbox-two-instances.md).

| Port | Implemented adapters | Notes |
|---|---|---|
| metrics | `fixture`, `prometheus`; simulated post-remediation telemetry | `adapters/metrics/` |
| logs, traces, changes | `fixture` (ingested into SQLite, read through an anti-corruption layer) | `adapters/logs/`, `adapters/traces/`, `adapters/changes/` |
| reasoning | `llm` (Claude), `rules`, `fault` (replays canned bad model outputs) | `adapters/reasoning/`; `llm` falls back to `rules` |
| remediation | `simulated` cluster and GitOps controller | `adapters/remediation/` |
| store | `sqlite` | `adapters/store/` |
| clock | `system`, `frozen` | `adapters/clock.py` |

The names `loki`, `tempo`, `git`, `git_pr` and `log` are accepted by the config schema as the next adapters to build; they are not implemented.
