# SARDAR OPS AI

A bounded AI incident commander for the Kolapata Pay service mesh. Built for the **CHA-BAGAN OPS AI** challenge, AI Builders Hackathon 2026 (MU, Sylhet, 4–5 December 2026).

It runs the loop **Collect → Observe → Correlate → Attribute → Decide → Remediate → Verify → Learn**:

1. Decides whether the SLO is really burning.
2. Attributes the burn to a specific change, with evidence, or declines when the evidence is not there.
3. Proposes the smallest safe recovery step, and runs it only through a deterministic safety chain and, at autonomy L1, a human.
4. Verifies the cause was removed and the symptom resolved, separately.
5. Records operator confirmations and corrections.

Every decision and refusal is an event in an append-only history.

| | |
|---|---|
| Team | Sagor (lead: platform core), Milon (SLO, impact, telemetry), Omi (correlation, attribution, AI agent, guardrails), Ebratul (safety chain, remediation, verification, design system) |
| Repository | https://github.com/2021331100/sardar-ops-ai |
| Frozen commit | _filled in at code freeze_ |
| Hosted demo | https://mucse.acllubricants.com (sign-in required; see `docs/DEPLOY.md`) |

---

## 1. Setup

**Requirements**:
- Linux or macOS. Windows works through Git Bash.
- Python **3.11+** and Node.js **18+** with npm.
- `make` and `git`.
- Optional: **nginx**, for the two-instance load balancer (R17).
- No Docker, broker or cloud account is needed.

```bash
git clone https://github.com/2021331100/sardar-ops-ai.git
cd sardar-ops-ai
git clone https://github.com/LotifurShabbir/pset_final.git pset_final   # organizer pack, read-only
make setup        # Python venv from backend/requirements.lock, npm install, fixtures, DB migrations, .env
```

`make setup` creates `.env` from `.env.example`. To use the Claude reasoning adapter, put your key there:

```
ANTHROPIC_API_KEY=sk-ant-...
```

Without a key everything still works: the reasoning port falls back to the rules adapter, and each result says so (`AI_UNAVAILABLE`). `.env` is git-ignored. Never commit it.

nginx (optional, for the R17 demo): on Ubuntu, `sudo apt install nginx`.

### Hooks (guardrails for the people and the coding assistant)

The team's rules are enforced by hooks, not only written down.

| Hook | Where | What it does |
|---|---|---|
| Claude Code `PreToolUse` on file edits | `.claude/team-hooks/protect-paths.sh` | Refuses edits to `pset_final/` (organizer pack, read-only) and to `.env` (secrets) |
| Claude Code `PreToolUse` on `git` / `gh` | `.claude/team-hooks/guard-commit.sh` | Refuses a commit or PR text with an AI attribution line, and a direct push to `main` |
| Claude Code `PostToolUse` on file edits | `.claude/team-hooks/check-edited.sh` | Checks the file just edited: `ruff` for backend Python, the architecture test for `sardar/domain/**` (standard library only), `tsc` for the frontend, a YAML parse for `config/` |
| git `pre-commit` | `.githooks/pre-commit` | Refuses staged `pset_final/` or `.env` files; runs `ruff`, the architecture test and `tsc` on what is staged |
| git `commit-msg` | `.githooks/commit-msg` | Refuses an AI attribution line in the message |

The Claude Code hooks are in `.claude/settings.json` and load by themselves. The git hooks are opt-in: run `make hooks` once per clone. `git commit --no-verify` skips them for one commit.

## 2. Configuration

Everything that changes behaviour is a YAML file in `config/`, read fresh on each request. No restart is needed.

| File | Owner | What it controls |
|---|---|---|
| `config/adapters.yaml` | Sagor | One adapter per port (`metrics`, `logs`, `traces`, `changes`, `reasoning`, `remediation`, `store`, `clock`), the fixture reading (`corrected` / `part1`), the pipeline stages, worker lease/retry, and the platform's own alerts and SLO |
| `config/slo.yaml` | Milon | Objectives, windows, budgeting method, exclusion rules (canary, mesh shed, retried attempt), burn-rate ladder |
| `config/agent.yaml` | Omi | Reasoning adapter and fallback, models, agent budgets |
| `config/safety.yaml` | Ebratul | Guard chain order, human-change hold, blast radius, approvals, autonomy levels and kill switch, tool allowlist, ladder |

Environment overrides (see `.env.example`): `SARDAR_DB`, `SARDAR_CONFIG_DIR`, `SARDAR_FIXTURES_DIR`, `SARDAR_INSTANCE`; `OTEL_EXPORTER_OTLP_ENDPOINT` sends traces to a collector.

**Swap an adapter live** (statement §19): edit `config/adapters.yaml`, for example `reasoning: llm` → `reasoning: rules`, then replay the same scenario. The next run uses the new adapter, with no restart.

## 3. Start

```bash
make up           # API 8001 + 8002, worker, web UI (+ nginx on :8080 when installed). Ctrl+C stops all.
```

Open **http://localhost:5173**. The API docs are at `/api/docs`.

Or run each process in its own terminal:

| Command | What |
|---|---|
| `make api` | two API instances on :8001 and :8002 |
| `make worker` | the worker: pipeline, actions, verification, heartbeat, alert evaluation |
| `make lb` | nginx on :8080 in front of both instances |
| `make web` | Vite dev server on :5173 (proxies `/api` to :8080, or to :8001 without nginx) |

## 4. Demo roles

There is no login inside the app. The role switcher at the bottom left sets the `X-Role` and `X-Actor` headers, and the server enforces what each role may do.

| Role | Actor | Can |
|---|---|---|
| SRE on call | `sre-demo` | everything an operator does: confirm or correct a cause, approve or reject an action, change autonomy, kill switch, reopen |
| Platform engineer | `platform-demo` | same approval and autonomy rights as the SRE (`config/safety.yaml: approver_roles, autonomy_roles`) |
| Service owner | `owner-demo` | read incidents, impact, cause and history; cannot approve |
| Engineering manager | `manager-demo` | read severity, budgets and history; cannot approve |

The agent acts as `auto-agent` with role `agent`. It can propose, but it can never approve, close an incident, or raise its own autonomy.

## 5. Data: seed and reset

All state is in `data/sardar.db` (SQLite). Incidents, history and budgets survive refresh and restart.

```bash
make seed            # replay every scenario (A–R and the advanced variants) through the running API
make seed SEED=7     # regenerate the fixtures with another seed first (the judges' check)
make reset           # delete data/sardar.db and re-run migrations (stop the API and worker first)
```

You can also replay one scenario from the **Scenarios** page, or with `POST /api/scenarios/{id}/replay`. A replay stores the run and queues the pipeline. The worker opens an incident only where Observe finds a user-visible burn. Nothing depends on a record ID or a scenario letter.

**Reliability drills** (R17, §14A, §14C):

| Command | Shows |
|---|---|
| `make kill-8001` | one API instance dies; nginx routes to 8002 and the UI keeps working |
| `make kill-worker` | `SIGKILL` the worker mid-job; `/ready` stays 200, the `worker_stall` alert fires; `make worker` again and the job finishes once |
| `make chaos-db-lock` | hold the database write lock; writes answer `DEGRADED_READ_ONLY`, reads work, the UI shows read-only mode |
| `make test-chaos` | the same drills as automated tests with real processes |
| `make measure-latency` | client-side p50/p95/p99 of `GET /api/incidents` with route, concurrency, duration and method |

## 6. AI approach

The model proposes. Code decides. A human confirms. Details are in [ADR-0004](docs/adr/0004-guardrails-outside-model.md).

- **Rules first.** The decisions that matter come from deterministic code over the evidence: whether the SLO is burning (Milon, `domain/slo`), the failure mode from `response_flags × reporter`, whether a change can cause that mode by mechanism, object and direction, the ranking, and declining when evidence is missing (Omi, `domain/attribution`).
- **The model adds judgement where rules are weak.** It reads unfamiliar log lines, judges the intent of a change, reasons about owners and candidate causes, and writes the operator narrative. Calls go through the `reasoning` port (`adapters/reasoning/claude_adapter.py`) with two models chosen in `config/agent.yaml`:
  - **Claude Sonnet 5.5** (`claude-sonnet-5-5`) for attribution, intent and narrative
  - **Claude Haiku 5.5** (`claude-haiku-5-5`) for log classification
- **Guardrails are code outside the model**, at every call:
  - input fencing of untrusted text, plus injection detection (scenario Q)
  - output schema validation, with every cited evidence ID checked against the store
  - a tool allowlist
  - a policy layer (the model cannot set autonomy or approval)
  - budgets for steps, tool calls, tokens and time; a repeated plan stops the loop (scenario R)
  - every rejection names its guard and keeps the raw output
- **No invented confidence.** Probability fields from the model are removed and flagged. The UI shows evidence, not percentages.
- **Actions** pass Ebratul's safety chain:
  - Guards in order: human recency, emergency, self-heal ownership, sync window, idempotency, blast radius, autonomy, action budget, approval.
  - Each refusal names its guard. An action runs on the simulated cluster under an idempotency key, so a replayed submission is recorded but applied once.
  - Verification records "cause removed" and "symptom resolved" separately, and closure needs both.
- **Fallback.** If the key is missing, the API fails or the `llm` circuit breaker is open, the rules adapter answers, the record is marked `AI_UNAVAILABLE`, and the input is kept for manual review.
- **Learning.** Operator confirmations and corrections of a cause are recorded as events (`cause_confirmed`, `cause_corrected`) in the incident history. A correction can carry a rule: either set the intent of a change, or exclude an object from the causes. A rule can apply to all services or to one. The next attribution applies the rule and records `learning_applied`, citing the correction. The Learn page shows the corrections, the calibration runs and what is still open.

## 7. Architecture

- **Hexagonal:** a standard-library-only domain core, ports as `typing.Protocol`, adapters chosen by config, and an architecture test that fails the build if the core imports an adapter. [ADR-0001](docs/adr/0001-hexagonal-architecture.md)
- **Event-sourced incidents** with a CQRS projection, a transactional outbox, a lease-based worker, two stateless API instances behind nginx, and fail-closed writes. [ADR-0002](docs/adr/0002-event-sourcing-outbox-two-instances.md)
- **C4 diagrams:** [system context](docs/c4/context.md), [containers](docs/c4/container.md).
- **Other decisions:** [ADR-0003 SLO rules in configuration](docs/adr/0003-slo-rules-in-configuration.md), [ADR-0004 guardrails outside the model](docs/adr/0004-guardrails-outside-model.md).
- **Evidence** (implemented / simulated / measured / proposed): [docs/EVIDENCE.md](docs/EVIDENCE.md).
- **Team contracts** (types, ports, events, routes, tables, file ownership): [CONTRACTS.md](CONTRACTS.md).

```
backend/src/sardar/
  domain/     core: types, events, lifecycle, pipeline, slo, attribution, agent, safety, remediation, verify, alerts
  adapters/   metrics, logs, traces, changes, reasoning, remediation, store, clock, resilience
  app/        FastAPI routers, worker, wiring (deps.py), telemetry, platform operations
backend/migrations/   SQL per owner (00_sagor, 10_milon, 20_omi, 30_ebratul)
frontend/src/         ui/ (design system), features/<area>/, app/ (shell, routes, roles), api/ (client)
config/               adapters, slo, agent, safety
infra/                nginx.conf, seed, latency, chaos helpers
```

**Tests:** `make test` runs ruff and pytest: architecture, unit, contract, chaos and acceptance (`backend/tests/acceptance`, from `pset_final/tests/acceptance`). CI runs them on every push (`.github/workflows/ci.yml`).

## 8. External dependencies

| Dependency | Why | Required |
|---|---|---|
| Python packages in `backend/requirements.lock`: FastAPI, uvicorn, pydantic, PyYAML, httpx, anthropic, OpenTelemetry API/SDK, pytest, ruff | API, worker, tests | yes |
| npm packages in `frontend/package-lock.json`: React 18, Vite 5, TypeScript, Tailwind 3, React Router 6, TanStack Query 5, Recharts, lucide-react | web UI | yes |
| SQLite (bundled with Python) | state store | yes |
| nginx | load balancer for the two API instances (R17) | for the R17 demo |
| Anthropic Claude API | `llm` reasoning adapter | no (rules fallback) |
| OpenTelemetry Collector (`pset_final/stack`) | external trace export | no |

## 9. Attribution

- **Problem statement, fixtures, acceptance cases, starter stack and diagrams:** the organizer pack [`pset_final`](https://github.com/LotifurShabbir/pset_final). It is used read-only and is not vendored into this repository; `make fixtures` copies the fixtures locally.
- **Open-source libraries:** listed in section 8, under their own licenses.
- **AI assistance:** the team used Claude Code as a coding assistant during the hackathon. Every member reviewed the code in their area and can explain it.
- **All companies and people in the scenarios are fictional** (Kolapata Pay, its services, authors and merchants).

## 10. Known limitations

Status at the time of writing (update at freeze):

- **Revert PRs go to a local Git repository, not to GitHub.** `remediation: git_pr` runs the R11 saga (open PR, CI, approval, merge, sync, compensation) against a local repository rebuilt from each run's Git history.
- **Open review findings** are tracked in [#19](https://github.com/2021331100/sardar-ops-ai/issues/19) (attribution, learning). The Observe findings ([#21](https://github.com/2021331100/sardar-ops-ai/issues/21)) and the remediation findings ([#24](https://github.com/2021331100/sardar-ops-ai/issues/24)) are fixed, and each fix has a regression test.

Structural limitations:

- **No real infrastructure.** Telemetry and change events come from fixtures. The mesh, the Kubernetes objects and the GitOps controller are simulated, so nothing touches a real cluster. Live adapters exist behind shared circuit breakers: `metrics: prometheus` (window series and 72 h counters; if Prometheus cannot answer, the store serves them and the SLO report names the failover), `logs: loki` and `traces: tempo`. `changes: git` is accepted in the config, but change events still come from the fixtures.
- **One host.** SQLite in WAL mode serves two API instances and one worker on the same machine. Running on several hosts would need a Postgres store adapter (ADR-0002).
- **Prompt-injection detection is pattern-based.** It can miss a new phrasing. The defence does not rely on it alone: the model cannot act, and every action passes the safety chain and a human.
- **No authentication inside the app.** Roles come from the switcher, as the statement allows. The hosted demo sits behind an nginx sign-in.
- **The platform's own SLO is measured on one machine,** with the method stated (`make measure-latency`). It is not a production latency claim.
- **Model output varies.** With `reasoning: llm` the narrative and intent text differ between runs. The decisions that matter come from rules and do not.

## 11. Freeze

At code freeze the team lead:
1. Runs `make test`.
2. Confirms `.env` is not tracked (`git ls-files .env` prints nothing).
3. Writes the frozen commit hash into the table at the top of this README.
4. Deploys that commit to the VPS (`docs/DEPLOY.md`, Milon).
5. Submits the team form.

Nothing in `backend/`, `frontend/`, `config/` or the prompts changes after freeze.
