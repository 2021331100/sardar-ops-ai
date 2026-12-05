# Evidence

Rules of evidence (statement §14D). Each result below is labelled with one of the following:

- **implemented**: the code exists and an automated test checks it.
- **simulated**: the result comes from a simulator, not a real system.
- **measured**: the result came from a run whose raw output is kept here.
- **proposed**: designed but not built.

Each result also gives the environment, workload, steps, what we expected, what we observed, the raw output, and its limitations. A diagram or a screenshot is not counted as proof.

Each owner adds lines for their own part. The sections below are Milon's: Observe, SLO, impact, R7, R8 and the simulated telemetry.

Other owners' evidence:

- Omi (correlate, attribution, agent guardrails, learn): [evidence/omi.md](evidence/omi.md)
- Ebratul (decide, safety chain, remediate, Git saga, verify, autonomy): [evidence/ebratul.md](evidence/ebratul.md)
- Sagor (platform core, worker, R13, R17): the chaos drills in `backend/tests/core/test_chaos.py`, listed below under "Platform reliability"

## Environment

| Item | Value |
|---|---|
| Frozen commit | `290a0cb` (branch `milon/observe`) |
| OS | Windows 11 Pro 10.0.26200, Git Bash |
| Python | 3.14.0; fastapi 0.165.1, pydantic 2.14.4, PyYAML 6.0.4, httpx 0.29.0, uvicorn 0.55.0, pytest 8.4.2, ruff 0.17.6 |
| Database | SQLite (WAL); a fresh temporary file per run |
| Fixtures | `pset_final/fixtures` (organizer pack, read-only), plus the same set regenerated with `make_fixtures.py --seed 7` |
| SLO configuration | `config/slo.yaml`; objective 0.999, 30 days, ladder 14.4/6/3/1, `long_window_assumption: sustained` |
| Raw output | [`evidence/milon-observe-replay.txt`](evidence/milon-observe-replay.txt), produced by [`evidence/milon_observe_replay.py`](evidence/milon_observe_replay.py) at 2026-12-04T09:35:20Z |

## Automated checks

| Check | Label | Result |
|---|---|---|
| `pytest` (whole backend) | measured | 382 passed |
| `pytest backend/tests/slo backend/tests/acceptance` (Milon) | measured | 156 passed; includes a full fixture regeneration with seed 7 |
| `ruff check backend` | measured | clean |
| Architecture test (`sardar/domain/**` imports only the standard library) | measured | passes, including `domain/slo` and `domain/impact` |
| Acceptance B, C, D, E (`backend/tests/acceptance/test_{B,C,D,E}.py`) | measured | pass in both readings. Expected numbers are read from `cases-part1.json`, never typed into the tests. |
| Acceptance N (`test_N.py`) | measured | passes: latency fires, availability does not, the scrape gap raises and clears a no-data alert |

## R1: user-visible SLI, exclusions, burn ladder, budget

- **Workload:** the Part I compact fixtures A–H in the corrected and part1 readings, then the corrected reading regenerated with seed 7.
- **Steps:** for each run, `POST /api/scenarios/{id}/replay`, then the worker's `run_pipeline` job (Collect, then Observe, then the runner opens the incident).
- **Expected:** the counts in `cases-part1.json`, with corrected-reading overrides where the case lists them.
- **Observed** (rows taken from the raw output):

| Reading | Scenario | Excluded (canary / shed / retry) | User-visible bad / total | 5 m burn | Firing tiers | Kind | Severity | Label |
|---|---|---|---|---|---|---|---|---|
| corrected | A | 0 / 0 / 0 | 4,260 / 30,000 | 142× | 1,2,3,4 | availability | SEV-1 | measured |
| corrected | B | 4,242 / 0 / 0 | 18 / 25,758 | 0.7× | none | canary | SEV-2 | measured |
| corrected | C | 0 / 9,000 / 0 | 105 / 21,000 | 5.0× | 3,4 | availability | SEV-1 | measured |
| corrected | D | 0 / 0 / 2,400 | 1,200 / 30,000 | 40× | 1,2,3,4 | availability | SEV-1 | measured |
| corrected | E | 0 / 0 / 0 | 12 / 30,000 | 0.4× | none | pod | SEV-2 | measured |
| corrected | H | 0 / 0 / 0 | 19,704 / 30,000 | 657× | 1,2,3,4 | availability | SEV-1 | measured |
| part1 | B | 4,080 / 0 / 0 | 181 / 25,920 | 7.0× | 2,3,4 | availability | SEV-1 | measured |
| seed 7 | A–H | identical to the corrected rows | | | | | | measured |

- **Request path and metric path agree:** for every Part I run, the request path and the metric path (`http_requests_total` / `http_requests_errors_total` at the gateway edge) give the same user-visible bad and total. The API reports this as `paths_agree: true` (`GET /api/slo/payments-api/report`). Label: measured.
- **Recompute without re-ingest:** `PUT /api/slo/config` with objective 0.99 saves version `v1` and records `slo_config_changed`. Every open incident is recomputed from the stored observations, and the single-window burn falls by exactly 10×. Stored row counts don't change. Test: `test_config_change_recomputes_open_incidents_without_reingest`. Label: implemented.
- **Budget:** charged on user-visible failures only. D is charged 1,200, not 3,600. Label: measured.
- **Limitations:**
  - The long windows of a 5-minute fixture are filled with an assumption (errata #5), which is written next to every tier: `sustained` treats the window rate as having held for the whole long window; `prior_clean` treats the rest of the long window as healthy.
  - Under `sustained`, part1 B (7×) pages at tier 2 (6×) and so opens SEV-1. The corrected reading of B does not page.

## R3: blast radius, internal versus user-visible, severity

| Scenario | Observed | Label |
|---|---|---|
| D | attempts per failed request 3.0, load amplification 32,400 / 30,000 = 1.08, part1 internal rate 12% / 4% = 3; counters `upstream_rq_total=32,400`, `upstream_rq_retry=2,400` shown with their series ids | measured |
| E | SEV-2: `payments-api-7d9f8c6b5-x4k2p not ready (5 of 6 replicas ready); blast radius limited to that replica`; affected services empty (the service is not named as the cause) | measured |
| B | SEV-2: the degradation is confined to the canary (4,242 failures in `canary-route`), and there is no page | measured |
| A, D, H | SEV-1: the reason names the tier, both windows and the threshold | measured |

Limitation: the blast radius follows `context.edge_path` callers only. It is never derived from a shared namespace or team.

## R8: 72 h counters

Workload: every Part II scenario and variant (`fixtures/advanced`), run through replay and the pipeline runner.

| Behaviour | Observed | Label |
|---|---|---|
| Counter reset | Detected without knowing where it is (pod series reset at point 3420); the increase after a reset is the new value | measured |
| Scrape gap | Points 3920–3921 are `null`. They are never treated as zero. A no-data alert fires at 3920 and clears at 3922. | measured |
| Latency SLI (timeslices, ≥90% of a minute ≤ 300 ms, objective 0.99) | Pages in N, L, latency-queueing and outlier-partial; no false page in the other 15 files. In latency-queueing the latency page (point 4288) comes before the first UO 503 (4290). | measured |
| Per-merchant SLI | M-1007 pages (burn 1000×) while the aggregate availability stays healthy | measured |
| Low-traffic guard | `/v1/payments/payout` never pages: "insufficient traffic" | measured |
| Internal upstream (payments-api to ledger-service) | SEV-2 in I, K, L, M, O, P, Q, stats-missing, http2, outlier-full and the gitops/authorship variants (burn 64×–249× over 5 m). It does not page in J, N, ambient-waypoint or outlier-partial. | measured |
| Occurrences and timeslices | Both computed side by side for every indicator | implemented |
| Export | `GET /api/slo/export?format=openslo\|prometheus` returns valid YAML with every tier plus a no-data rule | implemented |

The incident opened per file is in the raw output, second table. The most severe anomaly opens the incident; the others are attached as `related`.

Limitations:

- **Upstream denominator:** in these fixtures the source reporter exports only failed upstream attempts, so the upstream indicator takes its denominator from the requests payments-api served. This assumes each payment request makes at least one ledger call. The assumption is written in `config/slo.yaml` and in every reason it produces.
- **Payments-api availability:** in Part II it does not burn. The user-visible 5xx are about 0.03%.

## R7: Prometheus adapter

- **What is implemented:** `adapters/metrics/prometheus_metrics.py`.
  - It sends PromQL `query_range` requests through Sagor's `CircuitBreaker`.
  - During an outage it reports `degraded: collector unavailable` and raises an error instead of returning an empty, falsely healthy answer.
  - Each sample is keyed by series and step, so overlapping queries never double count.
  - A missing step stays `None`.
- **How it is tested:** against a fake Prometheus HTTP API (`httpx.MockTransport`) in `tests/slo/test_prometheus_metrics.py`. The tests cover outage, breaker hold and recovery after the reset period. Label: implemented.
- **Port swap (statement §19):** `config/adapters.yaml: ports.metrics` is read on every call by `SelectedObserveSource` (`adapters/metrics/factory.py`). Collect and Observe read it through `RunCatalogAdapter.observe_source`, and the SLO routers use it too.
  - With `prometheus`, each stored window sample and each 72 h counter series is read from Prometheus for the same window and labels. The sample ids stay the stored ones, so evidence links keep resolving.
  - Run facts and request observations always come from the replayed store, because Prometheus has no per-request records.
  - If Prometheus cannot answer, the store's values are served instead. The report then shows `metrics_served_by: fixture (failover: …)`, and the open breaker shows in `/ready`.
  - Tests: `tests/slo/test_observe_review_fixes.py` (the swap, counters from Prometheus, failover). Label: implemented. Before this fix (issue #21) the setting was accepted but had no effect.
- **Live run against the real stack (5 Dec 2026). Label: measured.**
  - **Environment:** a Windows 11 laptop with Docker Desktop. Only `otel-collector` and `prometheus` from `pset_final/stack` were started, with `docker compose up -d --no-deps otel-collector prometheus`. Loki, Tempo and Grafana were not started because the machine had about 2.7 GB of free RAM.
  - **Data:** scenario I's 72 h counters were converted with the pack's `counters_to_openmetrics.py` and backfilled with `promtool tsdb create-blocks-from openmetrics`. The SLO report used run RUN-0001 (scenario I), with `ports.metrics` switched between `fixture` and `prometheus`.
  - **Swap:** the first live comparison found 477 values that differed between the two adapters. They came from two bugs:
    - The backfill stamps point i at `window.start + i*step`, but the adapter queried from `time_of(0) = start + step`, so every value came back one step late.
    - Prometheus 2.x range selectors include both ends, so `[60s]` reached the previous sample and filled the scrape gaps.
  - **Fix:** query from `timeline.start` with a `[step-1 s]` range. The regression test is `test_backfilled_counters_match_the_store_point_for_point_and_keep_gaps`. After the fix the `payments-api` long-window report shows **0 differences** between the two adapters, including the gaps (`None`).
  - **Fault 3 (`collector_outage.sh 90`):**
    - **Before the outage:** the report returned 200 with `metrics_served_by: prometheus`, and `/ready` showed no `metrics_collector`.
    - **During the outage** (probes at +34 s and +71 s): every request returned 200. The report was labelled `metrics_served_by: prometheus (degraded: collector unavailable)` and `/ready` and `/platform/status` listed `degraded: [..., "metrics_collector"]`. The long-window answer was unchanged.
    - **After the Collector came back** (within about one scrape interval): the label cleared. Four more probes over the next two minutes gave the same answer as before the outage, and the fixture-vs-Prometheus diff stayed at 0 differences, so nothing was double counted.
  - **Found by the live run:** during the outage Prometheus keeps answering with what it already holds, so no read failed and nothing said degraded. The `up{job="otel-collector"}` check (`factory.metrics_status()`) is now surfaced in `/ready`, in `/platform/status` (`metrics_port`) and in the SLO report (`metrics_status`). The test is `test_a_collector_outage_is_labelled_degraded_while_reads_keep_answering`.
  - **Limitations:**
    - The data is a backfill, not live OTLP traffic from a running mesh, so the Collector outage did not drop any new samples here.
    - The UI banner currently names the state `metrics_collector` in its generic "Circuit open" line.
    - The fault was not run on the VPS.

## Simulated post-remediation telemetry

`adapters/metrics/sim_telemetry.py`: `next_window(run, cluster_state)`. The mode is chosen from fixture facts and live cluster values, never from the scenario letter. Label: **simulated**.

| Cluster state | Mode | Observed in tests |
|---|---|---|
| A: fields restored to their previous values | recovered | 14.2% to about 0.1% |
| H: value restored to one already recorded as broken (`remediation_attempt.applied_value`) | down | 100% errors |
| G: out-of-band fix while an Argo CD self-heal controller owns the object | flapping | healthy for 30 s, then 14% again |
| Cause removed, retry policy declared, incident rate ≥ 5%, no load-shedding | storm | errors persist |
| Nothing changed | unchanged | incident rate continues |
| The cluster holds no live value for a faulty field (for example, the ref is spelled differently) | unchanged, reason starts with `gap:` | not counted as recovered (issue #21) |

Limitation: the error rates in the generated window come from the fixture's incident window and from `config/slo.yaml: simulation`. They are not taken from a running mesh.

## Platform's own SLO (R13)

| Route | Workload | Result | Label |
|---|---|---|---|
| `GET /api/incidents` | 102 incidents; concurrency 8; 30 s; client-side wall time | p50 46 ms, p95 75 ms, p99 121 ms; 0 failures | measured |

## Platform reliability (worker, Collector and LLM failure)

| Drill | Test | Label |
|---|---|---|
| Worker SIGKILLed mid-job: the job is taken over after its lease, the side effect exists once | `test_chaos.py::test_worker_killed_mid_job_effect_applies_once` (real processes) | implemented |
| Worker, Collector and LLM adapter all fail during scenario A (statement §19): the model and Prometheus are unreachable, attribution falls back to rules and the SLI to the stored samples, `/ready` lists `llm` and `metrics_collector` as degraded. The worker dies after applying the approved action and before acknowledging the job; the rerun records `action_replayed`, `action_executed` stays at 1, and the job completes | `test_chaos.py::test_worker_collector_and_llm_fail_mid_incident_no_action_lost_or_duplicated` | implemented |
| A long job (an LLM call) does not trip the dead-man's switch: the heartbeat has its own thread, and stops when the main loop makes no progress for one lease, so a hung worker still trips it | `test_worker.py::test_heartbeat_*` | implemented |
| Store write lock taken: reads keep answering, writes refuse with `DEGRADED_READ_ONLY` | `test_chaos.py::test_store_lock_turns_writes_off_reads_on` | implemented |
| Eight processes migrate one new database at once: each file applied once | `test_migrations.py::test_processes_starting_together_apply_each_migration_once` | implemented |

## Not yet covered by Milon's part

- R7 with Loki, Tempo and Grafana, and with live OTLP traffic instead of a backfill. Status: proposed.
- The other owners' lines (attribution, remediation, verify, platform reliability) belong in their own sections of this file.
