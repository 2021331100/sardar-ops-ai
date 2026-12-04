# sagor.md — Platform Core, Lifecycle, Store ও Reliability (Team Lead)

> **Claude-এর জন্য:** তুমি Sagor-কে সাহায্য করছ। আগে `CLAUDE.md` আর `CONTRACTS.md` পুরো পড়ো, তারপর এই ফাইল। Sagor-এর সাথে বাংলায় কথা বলবে।
> শুধু নিচের "তোমার ফাইল" তালিকার ফাইল এডিট করবে। Branch: `sagor/core`।

## এক নজরে
তুমি পুরো platform-এর কঙ্কাল আর মেরুদণ্ড বানাচ্ছ: repo skeleton, shared contract-এর কোড, event store, lifecycle state machine, pipeline orchestrator, worker ও outbox, দুই instance আর load balancer, platform-এর নিজের telemetry ও alert, আর frontend-এর shell, incident list/detail ও history।
**তুমিই সবার আগে শুরু করবে, অন্যরা তোমার H0–H2-এর কাজের ওপর দাঁড়াবে।** তাই প্রথম ২ ঘণ্টা শুধু skeleton আর contract।

Statement-এ পড়তে হবে (`pset_final/statement/CHA-BAGAN-OPS-AI-statement.pdf`): §8 identity, §9 lifecycle ও history, §12 errors, §14A, §14B, §17, §18 (R13, R17), §19 (hexagonal, patterns)।

## তোমার ফাইল
`backend/pyproject.toml`, `Makefile`, `.github/**`, `infra/**`, `README.md`, `docs/c4/**`, `.env.example`, `.gitignore`
`backend/src/sardar/domain/{types,ports,events,errors,lifecycle,pipeline,ids}.py`
`backend/src/sardar/adapters/store/**`, `adapters/clock.py`, `adapters/resilience.py`
`backend/src/sardar/app/{main,worker,config,deps,telemetry,errors}.py`, `app/routers/{incidents,platform}.py`
`backend/migrations/00_sagor_*.sql`, `backend/tests/core/**`, `backend/tests/test_architecture.py`
`config/adapters.yaml`
`frontend/` scaffold, `frontend/src/api/**`, `src/app/**`, `src/features/{incidents,overview,platform}/**`

**ধরবে না:** অন্যদের `domain/*` ফোল্ডার, router, feature, `src/ui/**`।
H0–H1-এ placeholder বানানো যাবে (CONTRACTS §২), তারপর ওগুলো মালিকের।

---

## ধাপে ধাপে কাজ

### ধাপ ০ (H0–H1) — Skeleton, যাতে সবাই কাজ শুরু করতে পারে
- [x] `git init` (root `sardar-ops-ai/`), `.gitignore`-এ থাকবে: `pset_final/`, `.env`, `data/`, `node_modules`, `.venv`, `dist`।
- [x] `fixtures/` = `pset_final/fixtures/` কপি (`make fixtures`)।
- [x] `backend/pyproject.toml` (CONTRACTS §১-এর libs), `ruff` config, `pytest` config।
- [x] CONTRACTS.md §২-এর পুরো ফোল্ডার কাঠামো, `__init__.py` সহ।
- [x] **Placeholder:** প্রতিটা router ফাইল (empty `APIRouter`, main-এ include করা), প্রতিটা stage class (`proceed=True, reason="stub"`), প্রতিটা frontend tab ও widget component (`<Empty>` দেখায়), `config/slo.yaml`, `agent.yaml`, `safety.yaml` (`pset_final/starter/config/*.example.yaml` থেকে কপি করে শুরু)।
- [x] Frontend: Vite + React + TS + Tailwind + react-router + react-query + recharts + lucide-react। `routes.tsx`-এ ৯টা route।
- [x] `Makefile`: `setup, fixtures, migrate, api, worker, lb, web, test, gen-api, reset`।
- [x] main-এ push → বাকি তিনজনকে বলো "skeleton ready"।

### ধাপ ১ (H1–H2) — Contract code
- [x] CONTRACTS §৩–৭ হুবহু কোডে: `types.py`, `ports.py`, `events.py`, `errors.py` (exception class: `NotFound, ValidationFailed, ForbiddenRole, ApprovalMissing, InvalidTransition, RecentHumanChange, ControllerConflict, VerificationMissing, KillSwitchOn, DegradedReadOnly, AiUnavailable` — প্রতিটার `code`, `message`, `detail`)।
- [x] `ids.py`: ID generator interface (store counter থেকে)।
- [x] `app/errors.py`: exception → HTTP status + `{"error","message","detail"}`।
- [x] `test_architecture.py`: `sardar/domain/**`-এর সব `.py` ফাইলের import AST দিয়ে পড়ে stdlib allowlist ছাড়া কিছু থাকলে fail। সাথে `adapters` বা `app` import করলেও fail।

### ধাপ ২ (H2–H6) — Store, lifecycle, incidents API
- [x] **SQLite store** (`adapters/store/sqlite_store.py`): WAL, `busy_timeout=5000`, `events` ও `outbox` টেবিল। `append(events, outbox, expected_version)` এক transaction-এ; version না মিললে conflict error।
- [x] **Projections** (CQRS): `incidents_view` প্রতিটা event-এর পর update; `rebuild()` পুরো event stream থেকে আবার বানায় (test লাগবে)।
- [x] **`lifecycle.py`**: CONTRACTS §৬-এর transition table। Transition টেবিল ছাড়া state বদলানোর কোনো পথ থাকবে না। RESOLVED-এ যেতে হলে `recovery_verified` event আর closure payload দুটোই লাগবে, নইলে `VerificationMissing`।
- [x] **`IncidentCommandService`** (`domain/lifecycle.py` বা `domain/incidents.py`): `open / get / transition / record`। Transition হলে `status_changed` event স্বয়ংক্রিয়ভাবে লেখা হয়। Dedup: একই `signature` নিয়ে খোলা incident থাকলে নতুন না খুলে observation যোগ করে। Closed incident-এর পর একই signature এলে নতুন incident, `recurrence_of` সহ।
- [x] Router `incidents.py`: `GET /incidents` (filter), `GET /incidents/{id}` (সব যুক্ত: sli, impact, attribution, plan ids, verification), `PATCH` (severity change + reason, বা NEEDS_REVIEW-এ পাঠানো), `POST /reopen`, `GET /history/{entity_id}`।
- [x] Unknown ID → `NOT_FOUND`, কখনো কাছাকাছি ID দিয়ে substitute নয়।
- [x] Tests: প্রতিটা বৈধ ও অবৈধ transition, history-তে event আছে কিনা assert, projection rebuild = live view।

### ধাপ ৩ (H6–H10) — Pipeline, worker, outbox, Incident UI
- [x] **`pipeline.py`** (Pipes & Filters): stage তালিকা config থেকে, `Collect → Observe → Correlate → Attribute → Decide → Remediate → Verify → Learn`। কোনো stage `proceed=False` দিলে chain থামে, reason event-এ লেখা হয়। প্রতিটা stage-এর আগে-পরে span (R13)।
- [x] Stage-এর মধ্যে status transition: Observe শেষে `open`, Correlate শুরুতে `ATTRIBUTING`, Attribute-এর ফল অনুযায়ী `ATTRIBUTED` বা `NEEDS_REVIEW` (Omi-র stage result দেখে), Decide শেষে `PLANNING` (Ebratul নিজের stage-এ পরের transition করবে)। **এটা নিয়ে H6-এ Omi ও Ebratul-এর সাথে ৫ মিনিট মিলিয়ে নাও।**
- [x] **Worker** (`app/worker.py`): আলাদা process। (ক) outbox poll করে dispatch (job: `run_pipeline`, `resume_pipeline`, `execute_action`, `verify`), (খ) heartbeat লেখে প্রতি ৫ সেকেন্ডে, (গ) approval timeout চেক। Job claim: `UPDATE ... WHERE dispatched_at IS NULL` lease দিয়ে, যাতে দুইবার না চলে। Crash হলে lease expire হয়ে আবার চলবে। Side effect-এর idempotency Ebratul-এর key দিয়ে নিশ্চিত।
- [x] API কখনো inline remediation চালাবে না, শুধু outbox-এ job রাখবে।
- [x] **DI wiring** (`app/deps.py`): `config/adapters.yaml` পড়ে প্রতিটা port-এ adapter বসাবে, যেমন `metrics: fixture | prometheus`, `reasoning: llm | rules | fault`, `remediation: simulated | git_pr`। **Config বদলালেই adapter swap** (judges live দেখবে)।
- [x] **Frontend:**
  - App shell: বাম sidebar nav, উপরে environment bar (fixture reading, adapter set, role switcher, degraded banner slot)।
  - `/incidents`: টেবিল (ID mono, severity badge, status badge, service, summary, opened BST, budget consumed), filter chips।
  - `/incidents/:id`: header (ID, severity, status, service, autonomy level, opened), CONTRACTS §১০-এর ৭টা tab।
  - `SummaryTab`: চলতি অবস্থা এক নজরে, "machine proposed / human confirmed / system refused" তিন কলাম।
  - `HistoryTab`: `Timeline` component, প্রতিটা event-এর actor, role, BST time, before→after। Filter: decision / processing / agent।
  - `/` Overview: ৪টা widget grid + "open incidents" ছোট টেবিল।
  - `src/api/client.ts` + `npm run gen:api` (openapi-typescript, `http://localhost:8001/openapi.json` থেকে)।

### ✅ H10 checkpoint: Milon, Omi, Ebratul-কে নিয়ে A–H end-to-end চালানো। তুমি facilitator।

### ধাপ ৪ (H10–H16) — R17 + reliability (14A)
- [x] `infra/nginx.conf` (`pset_final/stack/lb/nginx.conf` থেকে নাও): upstream 8001 ও 8002, `max_fails=1 fail_timeout=5s`, `proxy_next_upstream error timeout http_502 http_503`। `/api/ready`-কে health check হিসেবে।
- [x] `/health` = process alive। `/ready` = DB write/read ঠিক আছে, worker heartbeat ১৫ সেকেন্ডের ভেতর, migrations up-to-date। LLM breaker খোলা থাকলে `ready` থাকবে কিন্তু `degraded: ["reasoning"]` দেখাবে।
- [x] **Fail-closed:** store `healthy()` false হলে action/approval endpoint `DEGRADED_READ_ONLY`। UI-তে degraded banner। Read endpoint চলবে।
- [x] **Resilience** (`adapters/resilience.py`): `CircuitBreaker(failure_threshold, reset_seconds)`, `Bulkhead(max_concurrent)`, `RetryBudget(ratio)`। Omi ও Milon তাদের adapter-এ wrap করবে। Breaker state `/platform/status`-এ দেখাবে।
- [x] **Chaos test** (`tests/core/test_chaos.py`): pipeline চলার মাঝে worker kill → restart → action একবারই apply (Ebratul-এর idempotency table দিয়ে যাচাই), event duplicate নেই।
- [x] Demo: `make kill-8001` → UI চলে, replayed action একবার।

### ধাপ ৫ (H16–H20) — R13 নিজের observability, Platform page
- [x] `app/telemetry.py`: OpenTelemetry SDK — প্রতিটা stage, tool call ও LLM call-এ span (Omi ও Ebratul তোমার `tracer` helper ব্যবহার করবে: `with span("tool.query_metrics", **attrs)`)। Metrics: API request rate/latency, queue depth, oldest job age, action success/fail। Collector চললে OTLP export, না চললে console exporter + local counter টেবিল।
- [x] **নিজের SLO:** API availability 99% আর `/incidents` p95 latency (মাপার পদ্ধতি ও concurrency `docs/EVIDENCE.md`-এ লিখবে)।
- [x] **Dead-man's switch:** worker heartbeat না এলে alert।
- [x] **৩টা alert** (`alerts` টেবিল, worker প্রতি ১০ সেকেন্ডে evaluate): (1) কোনো incident-এর SLI page burn পার হয়েছে (Milon-এর `SliReport.page` থেকে), (2) worker stall বা queue age > 60 s, (3) self-heal controller একটা platform action revert করেছে (Ebratul-এর `action_failed`/`saga_compensated` with `reason=controller_revert`)। প্রতিটার condition, window, recovery condition; fire আর clear দুটোই event।
- [x] `/platform` page: instance টেবিল (8001/8002 ready?), worker heartbeat age, queue depth/age, action success/fail, API rate ও p95, breaker states, ৩ alert-এর অবস্থা ও শেষ fire/clear time, নিজের SLO।
- [x] O (alert storm): ১৫টা service এক মিনিটে alert করলে dedup → এক incident। Milon-এর `Anomaly.signature` + Omi-র common upstream cause দিয়ে grouping। তুমি `open()`-এ grouping করবে: একই run ও একই upstream signature → একই incident, বাকিরা related observation। Test লিখবে।

### ধাপ ৬ (H20–H22) — Docs
- [x] `README.md` (setup, config, startup, demo roles, reset/seed, AI approach, dependencies, attribution, limitations)।
- [x] `docs/c4/` context + container diagram (Mermaid যথেষ্ট)।
- [x] ADR-0001 Hexagonal architecture ও port boundary, ADR-0002 Event sourcing + outbox ও দুই instance।
- [x] Freeze: শেষ commit hash `README`-এ (`d7fed78`), submission form (Team Lead হিসেবে তুমি)।

---

## অন্যদের কাছ থেকে যা পাবে (তার আগে stub ব্যবহার করবে)
| কী | কার কাছ থেকে | কখন |
|---|---|---|
| `CollectStage`, `ObserveStage`, `assess_impact`, `Anomaly.signature` | Milon | H6 |
| `CorrelateStage`, `AttributeStage`, `LearnStage`, `tracer` ব্যবহার | Omi | H8 |
| `DecideStage`, `RemediateStage`, `VerifyStage`, `idempotency_keys` টেবিল | Ebratul | H9 |
| `src/ui` component (`Table, Badge, Tabs, Timeline…`) | Ebratul | H3 |

## অন্যদের যা দেবে
H2-এর মধ্যে: contract code, store, `IncidentCommand`, router placeholder, `api/client.ts`। H6-এর মধ্যে: pipeline runner + worker, যাতে তাদের stage আসল flow-তে চলে।

## Done-এর সংজ্ঞা
- [x] Refresh ও `make api` restart-এর পর সব incident, history, budget আছে
- [x] Architecture test আর lifecycle test সবুজ
- [x] একটা instance kill করলে UI চলে, replay একবার apply হয়
- [x] ৩টা alert fire আর clear দুটোই দেখানো যায়
- [x] Adapter swap config দিয়ে live হয়
