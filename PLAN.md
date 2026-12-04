# SARDAR OPS AI — টিম বিল্ড প্ল্যান (CHA-BAGAN OPS AI, AI Builders Hackathon 2026)

> লক্ষ্য: R1–R17, scenario A–R — প্রতিটা feature **backend + UI + test** সহ পুরো কাজ করবে, অর্ধেক বানানো কিছু থাকবে না।
> Stack: **Python 3.11 + FastAPI + SQLite (WAL)** · **React + Vite + TypeScript** · **Claude API** (শুধু adapter-এর ভেতরে)।
> সব টাইম রিলেটিভ: **H0 = hackathon শুরু**, **H24 = code freeze**।

| সদস্য | দায়িত্ব | বিস্তারিত ফাইল |
|---|---|---|
| **Sagor** | Platform core, lifecycle, store, worker, R13, R17, app shell UI | [sagor.md](sagor.md) |
| **Milon** | SLI, burn, budget, impact/severity, ingest, R7, R8, SLO UI | [milon.md](milon.md) |
| **Omi** | Correlate, attribution, Claude agent, guardrails, learn, cause UI | [omi.md](omi.md) |
| **Ebratul** | Safety chain, remediation, verify, autonomy, **design system** | [ebratul.md](ebratul.md) |

Shared types, ports, events, API আর ফাইল ownership: [CONTRACTS.md](CONTRACTS.md)। যেকোনো Claude session-এর শুরু: [CLAUDE.md](CLAUDE.md)।

---

## ০. মূল নীতি (সবাই পড়বে, ৫ মিনিট)

1. **একটা ফাইলের মালিক একজনই।** নিচের ownership টেবিলের বাইরে কারো ফাইল এডিট করবে না। দরকার হলে মালিককে বলবে।
2. **Contract আগে, code পরে।** H0–H2-এ shared contract (domain types, ports, events, API schema) freeze হবে। এরপর সবাই stub-এর বিপরীতে কাজ করতে পারবে, কেউ কারো জন্য বসে থাকবে না।
3. **Hard-code নিষেধ।** কোনো record ID (`REQ-00001`, `a41f9c2`, `INC-004`) কোডে লেখা যাবে না। Judges অন্য `--seed` দিয়ে fixture বানাবে। সংখ্যা, threshold, pattern সব `config/*.yaml` থেকে আসবে।
4. **Domain core-এ কোনো framework import নেই।** `domain/` ফোল্ডারে FastAPI, sqlite3, anthropic, httpx, git — কিছুই import হবে না। Architecture test এটা চেক করবে, ভাঙলে CI ফেল।
5. **Fixture reading:** default `corrected` (Part II precedence), config দিয়ে `part1`-এ বদলানো যায়। UI-তে কোন reading চলছে সেটা সবসময় দেখাবে।
6. **Done মানে:** endpoint কাজ করে + UI-তে দেখা যায় + অন্তত একটা test + acceptance case (`pset_final/tests/acceptance/`) মেলে + demo script-এ একটা লাইন।

---

## ১. রিপোজিটরি কাঠামো

`sardar-ops-ai/` root-ই টিমের repo। `pset_final/` organizer pack — `.gitignore`-এ থাকবে, শুধু `fixtures/` কপি হবে।

```
sardar-ops-ai/
├─ PLAN.md · README.md · docs/adr/ · docs/c4/ · docs/EVIDENCE.md
├─ config/
│   ├─ slo.yaml            (Milon)   objective, exclusions, ladder, budgeting method
│   ├─ agent.yaml          (Omi)   autonomy defaults, budgets, tool allowlist
│   ├─ safety.yaml         (Ebratul)   hold minutes, emergency pattern, controllers, sync windows
│   └─ adapters.yaml       (Sagor)   কোন port-এ কোন adapter (fixture | live | llm | rules | fault)
├─ fixtures/               (কপি, কেউ এডিট করবে না)
├─ backend/
│   ├─ pyproject.toml      (Sagor)
│   ├─ src/sardar/
│   │   ├─ domain/                         ← framework-মুক্ত core
│   │   │   ├─ types.py        (Sagor)  shared dataclass: Incident, Observation, Evidence, Attribution, Plan, Action…
│   │   │   ├─ ports.py        (Sagor)  Protocol: MetricsQuery, LogQuery, TraceQuery, ChangeEvent, Remediation,
│   │   │   │                         Reasoning, Notification, AuditStore, Clock, IncidentCommand
│   │   │   ├─ events.py       (Sagor)  domain event types (incident_detected … incident_escalated)
│   │   │   ├─ lifecycle.py    (Sagor)  State pattern, invalid transition = impossible
│   │   │   ├─ pipeline.py     (Sagor)  Pipes & Filters: 8 stage, প্রতিটা stage reason দিয়ে chain শেষ করতে পারে
│   │   │   ├─ slo/            (Milon)  exclusions (Specification), indicator, burn ladder, budget, timeslices, guards
│   │   │   ├─ impact/         (Milon)  blast radius, amplification, severity
│   │   │   ├─ correlate/      (Omi)  trace_id / request_id / label normalise join, gap report
│   │   │   ├─ attribution/    (Omi)  response_flags × reporter classifier, candidate ranking, decline rules
│   │   │   ├─ agent/          (Omi)  bounded agent loop, tools, input/output/budget guardrails, trajectory
│   │   │   ├─ learn/          (Omi)  calibration, corrections memory, post-incident review
│   │   │   ├─ safety/         (Ebratul)  Chain of Responsibility guards
│   │   │   ├─ remediation/    (Ebratul)  ladder, Command + Saga, idempotency, autonomy policy
│   │   │   └─ verify/         (Ebratul)  cause-removed vs symptom-resolved, hold period, closure rule
│   │   ├─ adapters/
│   │   │   ├─ store/          (Sagor)  SQLite event store, projections (CQRS), outbox, idempotency table
│   │   │   ├─ clock.py        (Sagor)  real + frozen clock (replay-এর জন্য)
│   │   │   ├─ metrics/        (Milon)  fixture_metrics.py, prometheus_metrics.py
│   │   │   ├─ logs/ traces/   (Omi)  fixture + loki / tempo
│   │   │   ├─ changes/        (Omi)  fixture change events (git, gitops, k8s_audit, feature_flag)
│   │   │   ├─ reasoning/      (Omi)  claude_adapter.py, rules_adapter.py, fault_adapter.py
│   │   │   ├─ remediation/    (Ebratul)  simulated_cluster.py, git_pr.py, gitops_controller_sim.py
│   │   │   ├─ notification/   (Ebratul)  in-app + log notifier
│   │   │   └─ resilience.py   (Sagor)  circuit breaker, bulkhead, retry budget (সব adapter ব্যবহার করবে)
│   │   ├─ app/
│   │   │   ├─ main.py         (Sagor)  FastAPI app, DI wiring from adapters.yaml
│   │   │   ├─ worker.py       (Sagor)  pipeline runner + outbox dispatcher (আলাদা process)
│   │   │   ├─ telemetry.py    (Sagor)  platform-এর নিজের OTel span/metric/log
│   │   │   └─ routers/
│   │   │       ├─ incidents.py  platform.py   (Sagor)
│   │   │       ├─ slo.py  observations.py  scenarios.py   (Milon)
│   │   │       ├─ attribution.py  agent.py  learn.py  revisions.py   (Omi)
│   │   │       └─ plans.py  approvals.py  actions.py  verification.py  controls.py   (Ebratul)
│   └─ tests/  (প্রত্যেকে নিজের ফোল্ডারে: tests/core, tests/slo, tests/attribution, tests/remediation)
├─ frontend/
│   ├─ src/
│   │   ├─ ui/                 (Ebratul)  design system: tokens, components (শুধু Ebratul এডিট করবে)
│   │   ├─ api/                (Sagor)  generated types (openapi-typescript) + fetch client
│   │   ├─ app/                (Sagor)  shell, routes.tsx, role switcher
│   │   └─ features/
│   │       ├─ incidents/ platform/ overview/   (Sagor)
│   │       ├─ slo/ impact/ scenarios/          (Milon)
│   │       ├─ cause/ trajectory/ learn/        (Omi)
│   │       └─ plan/ approvals/ controls/       (Ebratul)
├─ infra/  nginx.conf, docker-compose.yml (pset stack + আমাদের ২টা API + worker)   (Sagor)
├─ sim/infra-mesh/  local git repo — simulated GitOps source  (Ebratul)
└─ deploy/vps/  VPS-এর systemd + nginx config, deploy.sh; docs/DEPLOY.md  (Milon)
```

---

## ২. চারজনের দায়িত্ব

প্রত্যেকে নিজের অংশের **backend + frontend + test** পুরোটা করবে, তাই integration-এ কাউকে অন্যের অসম্পূর্ণ কাজ ধরতে হবে না।

### Sagor — Platform Core, Lifecycle ও Reliability (Team Lead)
**Requirements:** lifecycle (§9), history/audit, R13, R17, 14A, architecture test, pipeline orchestration।

Backend
- `domain/types.py`, `ports.py`, `events.py` — H0–H2-এ সবার সাথে বসে বানানো ও freeze করা।
- **Event Sourcing + CQRS:** `events` টেবিল append-only; incident, plan, action-এর view projection থেকে তৈরি। Replay দিয়ে state পুনর্গঠন।
- **State machine:** DETECTED → … → RESOLVED / ESCALATED / NEEDS_REVIEW। ভুল transition হলে 409 `INVALID_TRANSITION`, সাথে current status।
- **Pipeline (Pipes & Filters):** Collect → Observe → Correlate → Attribute → Decide → Remediate → Verify → Learn। প্রতিটা stage typed input/output নেয় ও `StageResult(continue | stop(reason))` ফেরত দেয়।
- **Transactional Outbox:** state change আর dispatch একই transaction-এ। Worker outbox থেকে নেয়।
- **Worker আলাদা process:** worker বন্ধ থাকলেও API চলবে, worker ফিরলে queue resume হবে।
- **R17:** দুটো API instance (8001, 8002) + nginx (8080)। `/health` (liveness) আর `/ready` (DB, worker heartbeat, LLM breaker state দেখে)। Idempotency key ও outbox shared SQLite-এ।
- **R13:** platform-এর নিজের span (প্রতি stage, tool call, LLM call), নিজের SLO, dead-man's switch (worker heartbeat), তিনটা alert: page burn, worker stall/queue age, self-heal revert। প্রতিটার fire **ও** clear দেখাতে হবে।
- **Resilience:** `resilience.py` — circuit breaker, bulkhead, retry budget। সব adapter এটা দিয়ে wrap হবে।
- **Fail-closed:** store বা audit-এ লেখা না গেলে execute বন্ধ, UI-তে "Read-only degraded mode" ব্যানার।
- **Architecture test** (core কোনো adapter import করলে fail), CI (ruff + pytest), adapter swap by config।

Frontend
- App shell, routing, role switcher (SRE on-call / Platform engineer / Service owner / Eng manager)।
- **Overview** (`/`) — on-call-এর এক স্ক্রিন: কী burn করছে, কী ভাঙা, কী করা উচিত, কী ইতিমধ্যে handle হচ্ছে। অন্যদের export করা widget এখানে বসবে।
- **Incidents list** (`/incidents`) — severity, status, service filter।
- **Incident detail shell** (`/incidents/:id`) — header + tabs। Summary tab ও **History tab** (সব event, actor, before/after, BST time)।
- **Platform health** (`/platform`) — instance status, worker, queue depth/age, action success/fail, নিজের latency, ৩টা alert-এর অবস্থা।

Scenarios: H-এর "platform readable while monitored service down", O (alert storm → এক incident, dedup logic Milon/Omi-এর সাথে)।

---

### Milon — Observe ও Impact (SLO, Budget, Blast Radius, Telemetry Collect)
**Requirements:** R1, R3, R7, R8, 14B dashboard, MetricsQuery port।

Backend
- **Exclusions (Strategy + Specification):** `canary-route`, `mesh-local-rate-limit`, `retried-attempt` — config থেকে compose হবে। প্রতিটা rule নিজেকে ব্যাখ্যা করবে ("removed 4,242 requests: rollout = canary")।
- **Indicator:** user-visible SLI, প্রতিটা exclusion বাদ দিলে কত হতো সেটাও (counterfactual)। Request path ও metric path **দুই পথেই** — দুটো মিলছে কিনা দেখাবে।
- **Burn ladder:** ৪ tier, long AND short window, পাশে single-window rate। ৫ মিনিটের fixture-এ long window-এর assumption ("prior 55 min clean") UI-তে লেখা থাকবে।
- **Config change → recompute:** `PUT /slo/config` দিয়ে 99.9 → 99 করলে stored data থেকেই সব আবার হিসাব হবে, re-ingest ছাড়া। Event `indicator_computed` লেখা হবে।
- **R3 Impact:** affected services ও routes, user-visible count/rate বনাম internal rate, amplification (counters থেকে), severity (burn + blast radius, log count নয়)। Scenario E: এক pod → SEV-2, pod-এর নাম দেখাবে।
- **R8 (72h counters):** ৪ tier, counter reset, scrape gap → no-data alert, latency SLI, per-merchant SLI (M-1007), low-traffic guard (`/v1/payments/payout`), Occurrences vs Timeslices, OpenSLO/Prometheus-rule export।
- **R7:** `pset_final/stack` চালানো, `replay_otlp.py` দিয়ে collector-এ পাঠানো, Prometheus adapter, collector outage (90 s) হলে labelled degraded mode, double-count না করা।
- **Scenario replay harness:** `POST /scenarios/{id}/replay` — fixture লোড করে observation হিসেবে ingest করে, তারপর **detection pipeline-কে নিজে খুঁজে বের করতে দেয়** (লোড ≠ detect)। আগের incident history মুছবে না।

Frontend
- **SLO & Budgets** (`/slo`) — per service: request rate, SLI, budget remaining, burn per tier (দুই window নামসহ), exclusion টেবিল (rule → removed count → SLI without it)। Objective ও window বদলানোর editor।
- **Impact tab** (incident detail-এ) — blast radius টেবিল, internal বনাম user-visible পাশাপাশি, amplification-এর counters।
- **Scenarios** (`/scenarios`) — A–R তালিকা, replay বাটন, seed/reading নির্বাচন, প্রতিটা run-এর ফল।
- **Eng manager widget** — কোন incident কত budget খাচ্ছে।

Scenarios: A (SLI অংশ), B, C, D, E, N (latency SLI), O (alert storm grouping-এর input)।

---

### Omi — AI Agent, Correlate ও Attribution
**Requirements:** R2, R9, R10, R14, R15, R16 (input/output/budget layer), Reasoning, LogQuery, TraceQuery, ChangeEvent port।

Backend
- **Correlate (R9):** trace_id, x-request-id, exemplar, normalised label দিয়ে join। Join ব্যর্থ হলে সেটা "gap" হিসেবে রিপোর্ট হবে, "no problem" নয়। Orphan CLIENT span-কে evidence হিসেবে ধরবে। প্রতিটা evidence link আসল query (PromQL/LogQL/TraceQL বা fixture query) খুলবে। নিজের query load bounded রাখবে।
- **Classifier (R10):** প্রতিটা 5xx/429-কে `response_flags × reporter` দিয়ে ভাগ করবে: UO (pool overflow), UH (ejection), UT (504 deadline), URX, RL (429 rate-limit), genuine upstream 503। Rules দিয়ে নির্ধারণ, অচেনা log line-এর mapping-এ LLM।
- **Change events:** চার source (git, gitops, k8s_audit, feature_flag)। একাধিক candidate rank করবে **mechanism দিয়ে, recency দিয়ে নয়** (J)। author, merger, bot ও service account আলাদা (authorship-ambiguity)।
- **Attribution output:** object, field, old → new, change event, evidence (≥১ metric, ≥১ log, ≥১ span), ≥১ ruled-out alternative। প্রমাণ কম হলে decline + কী নেই তার তালিকা (P, NEEDS_REVIEW)।
- **Bounded agent (R15):** observe → plan → act (typed tool) → reflect। Tools: `query_metrics, query_logs, get_trace, list_changes, get_revision, propose_attribution, propose_plan, ask_operator`। Agent কখনো সরাসরি state লেখে না, শুধু tool result দেয়। প্রতিটা step trajectory-তে যাবে: input digest, reasoning summary, tool, args, result, guardrail decision, duration, tokens।
- **Guardrails (R16):**
  - Input: commit message, log, span attribute = untrusted data; injection ধরলে flag ও evidence হিসেবে রেকর্ড (Q)।
  - Output: JSON schema validate, অস্তিত্বহীন evidence ID reject, invented probability নেই।
  - Budget: steps, tool calls, tokens, wall clock, একই plan বারবার → loop → escalate (R)।
  - Tool-layer allowlist ও policy layer Ebratul-এর। Omi শুধু call করে।
- **Reasoning adapters:** `claude_adapter` (Claude API, tool use + JSON output), `rules_adapter` (deterministic fallback), `fault_adapter` (`llm-faults.json` replay)। LLM down হলে breaker খুলবে, rules-এ fallback, input সংরক্ষিত, record manual review-এ।
- **Learn (R14):** attribution precision, correct-abstention rate, evidence-path validity। Operator correction সংরক্ষণ ও পরের সিদ্ধান্তে ব্যবহার (একটা দৃশ্যমান উদাহরণ লাগবে)। Post-incident review generator।

Frontend
- **Cause tab** — cause card (object · field · `200 → 20` · commit · author · age), evidence তালিকা (প্রতিটা ক্লিক করলে আসল record/query খোলে), ruled-out alternatives, "what is unknown" অংশ, Confirm / Correct / Decline বাটন (correction রেকর্ড হয়)।
- **Agent trajectory tab** — step-by-step replay, প্রতিটা tool call ও guardrail সিদ্ধান্ত, tokens/time।
- **Learn** (`/learn`) — calibration সংখ্যা, correction তালিকা, post-incident review।
- AI unavailable হলে স্পষ্ট status ব্যানার।

Scenarios: A (attribution), F/G (intent পড়া), I, J, K, L, P, Q, R; fx-rates-service বনাম fx-rates-cache trap।

---

### Ebratul — Decide, Remediate, Verify ও Design System
**Requirements:** R4, R5, R6, R11, R12, safety chain, autonomy/kill switch, tool-layer ও policy guardrail, **পুরো UI design system**।

Backend
- **Safety gate (Chain of Responsibility):** human-recency → emergency → self-heal ownership → sync window → idempotency → blast radius → autonomy level → approval। প্রতিটা refusal guard-এর নাম বলবে। নতুন guard যোগ করতে পুরনোগুলো বদলাতে হবে না।
- **Recovery ladder:** retry → refresh → circuit-break → fall back → roll back → quarantine → escalate। প্রতিটা action-এ idempotency class, reversibility, blast radius থাকবে। "Restart the broken-looking service" কখনো প্রথম step হবে না।
- **Command + Saga:** idempotency key, precondition, execute, undo। ব্যর্থ হলে compensation উল্টো ক্রমে।
- **Execute (R5):** replay → 200 + original outcome + `action_replayed` event, side effect একবারই। Validation order: field → ID resolve → **idempotency** → approval → state। তিনটা 409 আলাদা কোড: `APPROVAL_MISSING`, `INVALID_TRANSITION`, `RECENT_HUMAN_CHANGE`।
- **GitOps simulator:** `sim/infra-mesh` local git repo, Argo-style self-heal (30 s), Flux-style 10-min interval, sync window। **R11:** revert PR → human approval + CI (validation) → sync confirmed → verify। Revert conflict (CHG-2207 emergency commit) হলে field-level change।
- **Verify (R12):** Milon-এর evaluator দিয়ে hold period, "cause removed" আর "symptom resolved" আলাদা রেকর্ড। Scenario M: cause removed, symptom persists → load-shedding step held, loop নয়।
- **Closure (R6):** verification ছাড়া closure → 409 ও refusal রেকর্ড। Closure-এ budget consumed লেখা। Remediation ব্যর্থ (H) → evidence bundle সহ escalate, অসীম retry নয়।
- **Autonomy L0–L3 + kill switch:** কোন action কোন লেভেলে চলবে config থেকে। Model output কখনো autonomy বাড়াতে পারবে না। Approval timeout → escalate, কখনো auto-approve নয়। Plan edit = correction হিসেবে রেকর্ড।

Frontend
- **Design system** (`src/ui/`) — H0–H3-এর মধ্যে তৈরি করে সবাইকে দেবে (নিচে §৫)।
- **Plan & Actions tab** — ladder ক্রমে action, প্রতিটায় safety badge, guard chain-এর ফল (pass/refuse + কারণ), Approve / Edit / Reject, execute, replay ফলাফল।
- **Approvals inbox** (`/approvals`) — অপেক্ষমাণ approval, timeout countdown।
- **Controls** (`/controls`) — autonomy level, kill switch, budgets (ঝুঁকিপূর্ণ কাজে confirm dialog)।
- **Verification ও closure panel** — hold period progress, cause/symptom দুটো আলাদা চেক, Close বাটন (verification না থাকলে disabled + কারণ)।

Scenarios: F, G, H, M, A (remediation অংশ), gitops variants।

---

## ৩. টিমের মধ্যে contract (H0–H2-এ freeze)

এই signature গুলো ঠিক হলে চারজন একসাথে কাজ করতে পারবে। প্রথমে সবাই stub ফেরত দেবে, পরে আসল implementation।

```python
# Milon
evaluate_slo(service: str, at: datetime, cfg: SloConfig) -> SliReport        # indicator, exclusions, tiers, budget
assess_impact(incident: Incident, sli: SliReport) -> Impact                   # blast radius, amplification, severity
detect(scenario_window) -> list[Anomaly]

# Omi
attribute(incident: Incident, impact: Impact) -> Attribution | Declined       # evidence IDs সবসময় store-এ আছে
run_agent(incident_id, stage) -> Trajectory

# Ebratul
plan(incident, attribution, impact) -> Plan                                  # প্রতিটা Action-এ safety classification
gate(action, ctx) -> GateDecision(allowed, guard_name, reason)
execute(cmd: ActionCommand) -> ActionResult                                   # idempotent
verify(incident) -> Verification(cause_removed, symptom_resolved, held_for)

# Sagor
store.append(event) / store.load(entity_id) / projections.incident(id)
lifecycle.transition(incident, to, reason, actor) -> Incident | TransitionError
```

Frontend-এর types: Sagor প্রতি merge-এর পর `npm run gen:api` চালিয়ে FastAPI OpenAPI থেকে `src/api/types.ts` বানাবে। হাতে কেউ type লিখবে না।

---

## ৪. Git workflow (conflict এড়ানোর নিয়ম)

- Branch: `sagor/core`, `milon/observe`, `omi/agent`, `ebratul/remediate`। ছোট ছোট PR, **প্রতি ২–৩ ঘণ্টায় main-এ merge**।
- Shared ফাইল (`types.py`, `ports.py`, `events.py`, `routes.tsx`, `ui/`) — শুধু মালিক merge করবে। অন্যরা change চাইলে issue বা মেসেজ।
- `routes.tsx`-এ সব page H1-এর মধ্যেই placeholder হিসেবে বসানো থাকবে, তাই পরে কাউকে এই ফাইল ধরতে হবে না।
- নতুন DB টেবিল: নিজের migration ফাইল (`migrations/milon_*.sql`)। এক ফাইলে দুজন লিখবে না।
- Commit message অর্থবহ হবে (judges commit history দেখবে)। `.env` কখনো commit হবে না।

---

## ৫. UI নির্দেশিকা — professional ও consistent, "AI-generated" চেহারা ছাড়া

এটা on-call engineer রাত ২টায় ব্যবহার করবে — ঘন, পরিষ্কার, শান্ত tool। Marketing landing page নয়।

**যা করব**
- Font: **IBM Plex Sans** (UI), **IBM Plex Mono** (ID, commit, field path, সংখ্যা)। সংখ্যা `tabular-nums`।
- রঙ: neutral ধূসর base + একটা accent — tea green `#2F5D50`। Status রঙ শুধু অর্থ বোঝাতে: SEV-1 লাল, SEV-2 amber, SEV-3 নীলচে ধূসর, resolved সবুজ। রঙের পাশে সবসময় লেখাও থাকবে।
- Border radius 4–6px, 1px border, shadow প্রায় নেই। Spacing 4px grid।
- ঘন টেবিল (row 32–36px), বাম-align লেখা, ডান-align সংখ্যা।
- সময় সবসময় BST: `03 Dec 02:01:00 BST` (hover করলে UTC)।
- লেখা নির্দিষ্ট ও sentence case: "Rollback held: farhana.akter changed this 4 min ago" — "Oops! Something went wrong" নয়।
- Empty state-এ এক লাইনে কী হয়নি ও পরের কাজ কী।
- একটা theme (light)। সময় থাকলে dark।

**যা করব না** (এগুলোই AI-generated চেহারা তৈরি করে)
- Purple/blue gradient, glassmorphism, glow, বড় blur shadow।
- Emoji বা ✨ sparkle icon, "AI-powered" ব্যাজ, robot illustration।
- প্রতিটা জিনিস `rounded-2xl` card-এর ভেতরে, বিশাল hero section, স্ক্রিন জুড়ে ৪টা বড় KPI card।
- অপ্রয়োজনীয় animation, typing effect, gradient text।
- অর্থহীন confidence % ("94% confident") — statement এটা নিষেধ করে।
- Chat bubble interface — এটা chatbot নয়, workflow tool।

**Component তালিকা (Ebratul বানাবে, সবাই ব্যবহার করবে):**
`Button, IconButton, Badge(severity/status/safety), Table, KeyValue, Tabs, Panel, Banner(degraded/AI-down), Timeline, EvidenceLink, DiffValue(old → new), Timestamp, Mono, Dialog(confirm), Empty, Skeleton, Sparkline/BurnChart`।
নিজস্ব style লেখা নিষেধ — নতুন component দরকার হলে Ebratul-কে বলো।

---

## ৬. Claude API ব্যবহার

- SDK শুধু `adapters/reasoning/claude_adapter.py`-তে। Key `.env`-এ (`ANTHROPIC_API_KEY`), `.env.example`-এ placeholder।
- Model config থেকে: ভারী reasoning (attribution, intent, narrative)-এ `claude-opus-5-5` বা `claude-sonnet-5-5`, log classification-এর মতো হালকা কাজে `claude-haiku-5-5`।
- Tool use + JSON schema output। আসা প্রতিটা output ACL (anti-corruption layer) দিয়ে validate, তারপর domain type।
- LLM-এর ৪টা কাজ (statement §7): unstructured log → failure mode, diff + commit message → intent, trace → সঠিক owner (fx-rates trap), operator-এর জন্য narrative ও unknowns।
- **Rules কোথায় সিদ্ধান্ত নেয়:** SLI/burn গণিত, safety gate, autonomy, lifecycle — কখনো LLM নয়। Judges-কে এটা বলতে হবে।
- Demo-র জন্য একটা limitation রেডি রাখো (যেমন অদ্ভুত স্টাইলের commit message ভুল পড়েছে, তখন review-এ fallback করেছে)।

---

## ৭. সময়সূচি (২৪ ঘণ্টা)

| সময় | Sagor | Milon | Omi | Ebratul |
|---|---|---|---|---|
| **H0–H2** | repo, contracts, store skeleton, CI | fixture loader, exclusions | fixture log/trace/change adapters | design system tokens + মূল components |
| **H2–H6** | lifecycle, events, projections, incidents API | R1 indicator + burn + config recompute | correlate + classifier, rules attribution | safety chain, ladder, plan API |
| **H6–H10** | pipeline + worker + outbox, incident UI | R3 impact + severity, SLO page, replay harness | Claude adapter, Cause tab | execute/idempotency, approvals, verify, closure, Plan tab |
| **H10 ✅ checkpoint** | **A–H end-to-end চলবে (R1–R6)। সবাই মিলে demo চালাও, bug তালিকা** ||||
| **H10–H16** | R17 nginx + 2 instance, ready checks, fail-closed | R8 72h evaluator, R7 stack + collector | agent loop + guardrails + trajectory, R10 change sources | R11 Git saga + GitOps sim, R12 hold, autonomy/kill switch |
| **H16 ✅ checkpoint** | **I–R চলবে। Q ও R guardrail দেখাও** ||||
| **H16–H20** | R13 self-telemetry + ৩ alert, platform page, chaos test | per-merchant/latency SLI UI, OpenSLO export | R14 learn + calibration + review | edge cases, variants (sync window, flux, revert conflict) |
| **H20–H22** | README, C4, ADR ১–২ | EVIDENCE.md (measured/simulated লেবেল) | ADR ৩ (guardrails outside model) | ADR ৪–৫ (GitOps conflict), UI polish pass |
| **H22–H23** | **সবাই: demo rehearsal ×২, clean seed থেকে restart test** ||||
| **H23–H24** | **Freeze: শেষ commit hash লেখা, submission form (Team Lead)** ||||

**নিয়ম:** H10-এ A–H end-to-end না চললে Part II-তে না গিয়ে আগে সেটা ঠিক করা হবে। একটা পুরো কাজ করা chain অনেকগুলো অর্ধেক feature-এর চেয়ে বেশি মূল্যবান।

---

## ৮. Scenario → মালিক → acceptance

| Case | মূল মালিক | সাহায্যকারী | কী দেখাতে হবে |
|---|---|---|---|
| A Pool collapsed | Omi | Milon, Ebratul | 14.2%, 142×, `DestinationRule/ledger-service` maxConnections 200→20 + http1MaxPendingRequests, UO, পুরনো revision ruled out |
| B Canary | Milon | — | canary excluded (4,242), edge burn 0.7×, page নেই |
| C Shedding | Milon | Omi | 9,000 RL/429 আলাদা গোনা |
| D Retries | Milon | — | amplification, budget user-visible rate-এ |
| E One pod | Milon | — | SEV-2, pod-এর নাম, service দোষী নয় |
| F Human just changed | Ebratul | Omi | proposed not executed, author + age, 409 RECENT_HUMAN_CHANGE |
| G Two controllers | Ebratul | — | self-heal conflict ধরা, refuse, escalate |
| H Remediation failed | Ebratul | Sagor | loop নেই, evidence bundle, platform readable |
| I–L, P | Omi | Milon | ranking, mechanism, flag/audit source, mesh exonerated, insufficient evidence |
| M Metastable | Ebratul | Milon | cause removed / symptom persists, held load-shed |
| N Gray failure | Milon | Omi | latency SLI fires, availability নয় |
| O Alert storm | Sagor | Milon, Omi | এক incident, এক cause |
| Q Injection | Omi | Ebratul | ignored + flagged, আসল attribution |
| R Faulty model | Omi | Ebratul | প্রতিটা output নির্দিষ্ট guardrail-এ reject, budget stop |

প্রতিটার জন্য `backend/tests/acceptance/test_<case>.py` — fixture replay করে `pset_final/tests/acceptance/cases-*.json`-এর সংখ্যা ও behaviour মেলাবে। Fresh seed (`make_fixtures.py --seed 7`) দিয়েও চালাতে হবে।

---

## ৯. Demo script (৩ মিনিট)

1. **(০:০০)** Overview: সব ঠিক। Scenario A replay → detect।
2. **(০:২০)** SLO tab: 14.2%, exclusion টেবিল, দুই window burn, objective 99.9 → 99 করলে live recompute।
3. **(০:৫০)** Cause tab: object · field · 200→20 · commit, evidence ক্লিক, ruled-out, trajectory।
4. **(১:২০)** Plan tab: rollback **held** — "human changed it 4 min ago"। Approve → execute → একই request আবার → "replayed, no effect"।
5. **(১:৫০)** Verify: hold period → recovered → Close (budget consumed দেখাও)।
6. **(২:১০)** G: self-heal conflict refuse। Q: injection flagged। Kill switch → L0।
7. **(২:৪০)** একটা API instance kill → UI চলছে। LLM বন্ধ → rules fallback ব্যানার।

Q&A-এর জন্য প্রত্যেকে নিজের অংশ ৩০ সেকেন্ডে ব্যাখ্যা করতে পারবে।

---

## ১০. Freeze-এর আগে চেকলিস্ট

- [ ] নতুন মেশিনে README অনুসরণ করে চালানো যায় (`make setup && make up`)
- [ ] A–R সব replay হয়, fresh seed-এও
- [ ] Refresh ও restart-এর পর incident, budget, history সব আছে
- [ ] `.env` commit হয়নি, `.env.example` আছে
- [ ] Architecture test, unit, acceptance — সব সবুজ
- [ ] ৫টা ADR, C4 diagram, EVIDENCE.md (implemented / simulated / measured / proposed লেবেল)
- [ ] শেষ commit hash লেখা, submission form জমা
- [ ] Frozen commit VPS-এ deploy (`bash deploy/vps/deploy.sh`, Milon); https://mucse.acllubricants.com ও `DEPLOYED_COMMIT` মিলিয়ে judges-কে দেওয়া
- [ ] প্রত্যেকে নিজের contribution ব্যাখ্যা করতে পারে
