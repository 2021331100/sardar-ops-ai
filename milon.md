# milon.md — Observe ও Impact: SLI, Burn, Budget, Severity, Telemetry Ingest

> **Claude-এর জন্য:** তুমি Milon-কে সাহায্য করছ। আগে `CLAUDE.md` আর `CONTRACTS.md` পুরো পড়ো, তারপর এই ফাইল। Milon-এর সাথে বাংলায় কথা বলবে।
> শুধু নিচের "তোমার ফাইল" তালিকার ফাইল এডিট করবে। Branch: `milon/observe`।

## এক নজরে
তুমি সিদ্ধান্ত ১-এর মালিক: **"SLO কি সত্যিই burn করছে, নাকি dashboard মিথ্যা বলছে?"**
কাজের মধ্যে আছে: fixture ও telemetry ingest, scenario replay harness, তিনটা exclusion, user-visible SLI (request path ও metric path দুই দিক থেকে), ৪-tier multi-window burn, error budget, blast radius, amplification, severity, ৭২ ঘণ্টার counter evaluator (R8), OTel Collector stack (R7), আর verify-এর জন্য post-remediation simulated telemetry।
সবার pipeline তোমার data দিয়েই শুরু হয়, তাই **H6-এর মধ্যে A–E-এর সংখ্যা ঠিক থাকতে হবে।**

পড়তে হবে: statement §2 Decision 1, §4.6, R1 (§5), R3 (§5), Appendix A ও C, §17 errata #1, #4, #5, #6, #9, §18 R7 ও R8 · `pset_final/docs/FIXTURE_FORMAT.md` · `pset_final/tests/acceptance/cases-part1.json` · `pset_final/starter/load_fixture.py` · `pset_final/stack/README.md`।

## তোমার ফাইল
`backend/src/sardar/domain/slo/**`, `domain/impact/**`
`backend/src/sardar/adapters/metrics/**` (`fixture_metrics.py`, `prometheus_metrics.py`, `sim_telemetry.py`), `adapters/ingest/**` (fixture loader → DB)
`backend/src/sardar/app/routers/{slo,observations,scenarios}.py`
`backend/migrations/10_milon_*.sql`, `backend/tests/slo/**`, `tests/acceptance/test_{B,C,D,E,N}.py`
`config/slo.yaml`, `docs/EVIDENCE.md`
`frontend/src/features/{slo,impact,scenarios}/**`
**VPS deployment:** `deploy/vps/**`, `docs/DEPLOY.md`, আর VPS-এ আমাদের সব জিনিস (`/srv/sardar-ops-ai`, `sardar-api@*`, `sardar-worker`, nginx site `sardar-ops-ai*`)

**ধরবে না:** lifecycle বা incident state (Sagor-এর `IncidentCommand` ব্যবহার করবে), log/span/change টেবিল (Omi), `src/ui/**` (Ebratul)।

---

## ধাপে ধাপে কাজ

### ধাপ ১ (H0–H2) — Ingest ও replay harness
- [ ] `adapters/ingest/fixture_loader.py`: compact JSON → named-field record (statement A.2: `id = REQ-` + ৫ ডিজিট row index, `timestamp = window.start + offset` → UTC)। Part I ও `corrected/` দুটোই পড়তে পারবে, `advanced/*.json`-ও (72h counters, otlp, change_events)।
- [ ] Ingest ভাগ: request ও metric → তোমার টেবিল। Log, span ও change event → Omi-র ingest function (`sardar.adapters.logs.ingest.store_logs(run, records)` ইত্যাদি, H2-এ Omi-র সাথে নাম মিলিয়ে নাও)। Omi-র function তৈরি না হওয়া পর্যন্ত no-op stub।
- [ ] `scenario_runs` টেবিল: প্রতিটা replay = নতুন `RUN-xxxx`। আগের run কখনো মুছবে না (R6: "prior history discard নয়")। `sim_now` = fixture window end।
- [ ] `POST /scenarios/{id}/replay {seed?, reading?}`: ingest শেষে Sagor-এর outbox-এ `run_pipeline(run_id)` job রাখো (`IncidentCommand` বা Sagor-এর `enqueue()` helper)। **Load ≠ detect** — incident খোলা হবে শুধু তোমার `ObserveStage` anomaly পেলে।
- [ ] Seed দেওয়া হলে `python pset_final/tools/make_fixtures.py --seed N --out data/fixtures-N` চালিয়ে সেখান থেকে লোড (subprocess শুধু adapter-এ)।
- [ ] `GET /scenarios` (`fixtures/index.json` + `advanced/index.json` থেকে, hard-coded তালিকা নয়), `GET /runs/{id}`, `GET /observations`।

### ধাপ ২ (H2–H6) — R1: SLI, exclusions, burn, budget
- [ ] **`config/slo.yaml`** (`pset_final/starter/config/slo.example.yaml` থেকে): per-service objective, window_days, budgeting_method; exclusions; ladder; `long_window_assumption: "prior_clean"` (errata #5)।
- [ ] **Exclusions = Specification pattern** (`domain/slo/exclusions.py`): `Rule.matches(obs) -> bool`, `Rule.explain(count) -> str` ("removed 4,242 requests: is_canary = true")। Config থেকে compose; `enabled: false` করলে বাদ। Retried-attempt: `attempt_number > 1`। নতুন rule যোগ করতে পুরনো কোড বদলাতে হবে না।
- [ ] **Indicator** (`domain/slo/indicator.py`): edge path-এর service (`context.services[].edge_path`) — user-visible = সব exclusion বাদে বাকি request। প্রতিটা rule-এর জন্য counterfactual ("এই rule বন্ধ থাকলে SLI কত")। Off-path service (settlement, notification) → "internal metrics only" রিপোর্ট, SLI নয়।
- [ ] **Metric path:** `metric_series` (labels: `rollout`, `status`, `source`) থেকে একই সংখ্যা বের করা। Request path আর metric path মিলছে কিনা `SliReport` দুটোয় দেখাবে, না মিললে warning।
- [ ] **Burn ladder** (`domain/slo/burn.py`): `burn = error_rate / (1 - objective)`। ৪ tier, long AND short। ৫ মিনিটের fixture-এ short window = fixture data; long window = "prior 55 min clean" assumption ধরে হিসাব (A-তে 1h burn ≈ 11.8×, < 14.4× — errata #5)। Assumption-এর লেখা `TierResult.assumption`-এ যাবে। পাশে `single_window_burn`।
- [ ] **Budget** (`domain/slo/budget.py`): `budget_total = (1-objective) × expected requests in window_days` (rate fixture-এর `requests_per_second` থেকে)। Consumed = user-visible bad। Remaining ratio।
- [ ] **Recompute:** `PUT /slo/config` → নতুন `slo_config_versions` row + `slo_config_changed` event → সব open incident-এর SLI stored observation থেকেই আবার হিসাব → `indicator_computed` event। Re-ingest হবে না।
- [ ] **ObserveStage** + `detect()`: anomaly kind ও `signature` (`f"{run_id}:{service}:{kind}:{upstream?}"` — ID নয়, অর্থ থেকে)। নিয়ম:
  - user-visible burn কোনো tier-এ firing → `availability`, `page=True`
  - raw error বেশি কিন্তু user-visible ঠিক, আর canary বাদ পড়েছে → `canary` (SEV-2, page নয়)
  - এক pod-এ error / CrashLoopBackOff (`context.pods`) → `pod`
  - কিছুই নয় → `StageResult(proceed=False, reason="no user-visible burn")`

**Acceptance (corrected reading, objective 0.999):**

| Case | excluded | user-visible | burn |
|---|---|---|---|
| A | 0/0/0 | 4,260 / 30,000 = 14.2% | 142× |
| B | canary 4,242 | 18 / 25,758 | 0.7× (part1: 4,080 → 181/25,920, 7×) |
| C | rate-limit 9,000 | 105 / 21,000 = 0.5% | 5×, shed rate আলাদা দেখাও |
| D | retried 2,400 | 1,200 / 30,000 = 4% | 40× |
| E | — | 12 / 30,000 | 0.4×, SEV-2 |

`tests/acceptance/test_{B,C,D,E}.py` + A-এর SLI অংশ। সংখ্যা fixture থেকে গুনবে, টেস্টে শুধু expected মান থাকবে। `--seed 7` দিয়েও টেস্ট চালাও।

### ধাপ ৩ (H6–H10) — R3: Impact, severity, SLO UI
- [ ] **`assess_impact(incident, sli) -> Impact`** (`domain/impact/`): affected services (dependency graph `context.edge_path` থেকে, শুধু caller→callee দিকে; namespace বা team শেয়ার করলেই যোগ হবে না), routes, pods। User-visible বনাম internal। Amplification counters থেকে: D-তে `upstream_rq_total=32,400`, `upstream_rq_retry=2,400` → attempts per failed request 3, load amplification 32,400 ÷ 30,000 ≈ 1.08 (corrected), part1 reading 12% ÷ 4% = 3। দুটোই, label সহ।
- [ ] **Severity** (`domain/impact/severity.py`): SEV-1 = user-visible burn page threshold পার (কোন tier, কোন threshold — reason-এ লেখা)। SEV-2 = subset (canary, এক pod, এক route, internal dep)। SEV-3 = user impact নেই। Log count কখনো input নয়। `severity_changed` event।
- [ ] Ebratul-এর `DecideStage` তোমার `assess_impact` ডাকবে, তাই H6-এর মধ্যে signature stable রাখো।
- [ ] **Frontend:**
  - `/slo`: service টেবিল (request rate, SLI, objective, budget remaining bar, burn per tier — `1h/5m 11.8× / 142×` ফরম্যাটে, firing হলে badge)। Service-এ ক্লিক করলে detail: exclusion টেবিল (rule · explanation · removed · SLI without rule), request path বনাম metric path, single-window বনাম multi-window, `BurnChart`। Config editor: objective, window_days, exclusion toggle → Save → recompute (আগের ও নতুন সংখ্যা পাশাপাশি)।
  - `ImpactTab`: affected services/routes/pods টেবিল, user-visible বনাম internal পাশাপাশি `Stat`, amplification ও যেসব counter থেকে এসেছে (evidence link), severity ও reason।
  - `/scenarios`: A–R তালিকা (title, requirements, record counts), reading selector, seed input, Replay বাটন, run history।
  - `BurnSummaryWidget`: সবচেয়ে খারাপ ৩টা burn, budget remaining।
  - Eng manager view: কোন incident কত budget খেয়েছে (`/budgets`)।

### ✅ H10 checkpoint: A–H end-to-end।

### ধাপ ৪ (H10–H16) — R8 (72h) ও R7 (Collector)
- [ ] `advanced/*.json` counters (`istio_requests_total` cumulative, ১ মিনিট step, ৪,৩২০ point) → `counters_72h`।
- [ ] Evaluator: `increase()` counter reset handle করে (মান কমলে reset ধরে)। `null` = scrape gap → **no-data alert** (gap-কে শূন্য error ধরবে না)। ৪ tier আসল long window দিয়ে।
- [ ] **Latency SLI:** histogram bucket (`le` 100/300/1000/+Inf) থেকে threshold-এর নিচে request-এর অনুপাত। N: latency fires, availability নয়। `variants/latency-queueing.json`: first 503-এর আগে latency খারাপ হয়।
- [ ] **Per-merchant SLI:** `payments_requests_total` by merchant — M-1007 ১০০% fail, aggregate healthy থাকলেও আলাদা anomaly।
- [ ] **Low-traffic guard:** request কম হলে (config `min_requests`) burn alert নয়, "insufficient traffic" (`/v1/payments/payout` একটা failure)।
- [ ] **Occurrences বনাম Timeslices:** config `budgeting_method`; দুটোর ফল UI-তে পাশাপাশি।
- [ ] **Export:** `GET /slo/export?format=openslo|prometheus` (OpenSLO YAML বা Prometheus recording ও alert rule)।
- [ ] **R7:** `docker compose -f pset_final/stack/docker-compose.yml up -d`; `prometheus_metrics.py` (PromQL via httpx, Sagor-এর circuit breaker দিয়ে wrap)। `adapters.yaml`-এ `metrics: prometheus` করলে একই incident চলে। Collector 90 s outage (`stack/faults/collector_outage.sh 90`) → metrics adapter "degraded: collector unavailable" লেবেল, পুরনো data double-count নয় (sample ID বা time-window dedup)।
- [ ] **`sim_telemetry.next_window(run, cluster_state)`** (CONTRACTS §১১) — H12-এর মধ্যে Ebratul-কে দাও:
  - attributed field restored আর `remediation_attempt` বলছে না যে prior revision broken → baseline error (fixture-এর healthy অংশের rate)
  - H: prior revision-ও ভাঙা → service fully down
  - G: controller self-heal ৩০ s পর revert করে → মান আবার খারাপ, error ফেরত (corrected: ~0.7% ↔ 14% flap)
  - M: cause removed কিন্তু retry storm (`context.retry_policy`) কয়েক window থাকে, load-shed apply না হলে কমে না

### ধাপ ৫ (H16–H22)
- [ ] R8 UI: `/slo`-এ 72h chart, scrape gap হালকা ছায়া, counter reset marker, merchant breakdown, latency SLI কলাম।
- [ ] `docs/EVIDENCE.md`: environment, workload, steps, expected, observed, raw output, limitation। প্রতিটা লাইনে **implemented / simulated / measured / proposed** লেবেল (statement §14D)। সবার কাছ থেকে লাইন নাও।
- [ ] ADR-0003: "Exclusions, budgeting ও ladder কেন configuration-এ" (Strategy + Specification)।

### VPS deployment (সবসময়, যখন main-এ নতুন কিছু merge হয়)
বিস্তারিত ও নিয়ম: `docs/DEPLOY.md`। URL: https://mucse.acllubricants.com (IP: `82.112.237.249:8220`)।
- [x] প্রথম deploy: ২টা API instance + worker (systemd), nginx :8220 ও domain, Let's Encrypt SSL, SQLite `data/sardar.db`
- [ ] main-এ merge হলেই `bash deploy/vps/deploy.sh`; `DEPLOYED_COMMIT` মিলিয়ে দেখো
- [ ] `.env`-এ `ANTHROPIC_API_KEY` (Omi-র কাছ থেকে নাও), তারপর তিনটা service restart
- [x] Access control: নিজস্ব sign-in page (`deploy/vps/auth/`), logo `frontend/public/logo.svg` (favicon, header, login); password ও presenter link Milon-এর কাছে
- [ ] Freeze-এর পর frozen commit deploy করে judges-কে URL আর commit hash দাও
- **সাবধান:** VPS-এ আরও অনেক production app আছে। শুধু আমাদের জিনিস ধরবে, nginx বদলালে আগে `nginx -t`, `apt` চালাবে না, `data/` আর `.env` কখনো মুছবে না।

---

## অন্যদের সাথে interface
| তুমি দাও | কে নেয় | কখন |
|---|---|---|
| `evaluate_slo(service, run_id, cfg) -> SliReport` | Ebratul (verify), Sagor (alert), UI | H5 |
| `assess_impact(incident, sli) -> Impact` | Ebratul-এর DecideStage | H8 |
| `MetricsQuery` (fixture + prometheus) | Omi (evidence, query text) | H5 / H14 |
| `Anomaly.signature` | Sagor (dedup, O alert storm) | H6 |
| `sim_telemetry.next_window` | Ebratul (verify) | H12 |

| তুমি নাও | কার কাছ থেকে |
|---|---|
| `IncidentCommand`, store, outbox enqueue, `resilience` | Sagor (H2) |
| log/span/change ingest function | Omi (H2) |
| cluster state (`Remediation.current`, `controller_state`) | Ebratul (H10) |
| UI component | Ebratul (H3) |

## Done-এর সংজ্ঞা
- [ ] A–E-এর সংখ্যা corrected ও part1 দুই reading-এ মেলে, fresh seed-এও
- [ ] Objective 99.9 → 99 করলে UI-তে সব সংখ্যা ও tier বদলায়, re-ingest ছাড়া
- [ ] প্রতিটা exclusion-এর removed count আর counterfactual দেখা যায়
- [ ] Request path আর metric path দুই দিক থেকেই SLI
- [ ] N, M-1007, scrape gap ও counter reset সঠিক
- [ ] Prometheus adapter-এ swap করে একই উত্তর
