# Evidence: Correlate, Attribute, Learn, guardrails (Omi)

Requirements R2 (attribution with evidence), R9 (evidence correlation), R10 (change sources and variants), R14 (learn and calibration), R15 (the bounded agent) and R16 (input, output, tool, policy and budget guardrails). Scenarios A, B, E, H, I, J, K, L, M, N, P, Q and R, and the Part II variants. Design: [ADR-0004](../adr/0004-guardrails-outside-model.md) and [AI.md](../AI.md).

The labels follow the rules at the top of [EVIDENCE.md](../EVIDENCE.md): **implemented**, **simulated**, **measured** and **proposed**.

## Environment

| Item | Value |
|---|---|
| Commit | `977480c` (branch `omi/agent`, main with Milon's replay hand-off merged) |
| OS | Windows 11, Git Bash |
| Python | 3.13.1 |
| Database | SQLite (WAL). Each fixture set and each section runs on its own temporary file. |
| Fixtures | `pset_final/fixtures` (read-only), and the same set regenerated with `--seed 7` |
| Configuration | `config/agent.yaml` (attribution, budgets, calibration labels), `config/slo.yaml` (the indicators attribution reads). No `ANTHROPIC_API_KEY`: the rules decide, and the model's absence shows in every attribution. |
| Raw output | [`omi-attribution-replay.txt`](omi-attribution-replay.txt), produced by [`omi_attribution_replay.py`](omi_attribution_replay.py) |

The script uses the production path end to end:

1. HTTP replay, then the outbox and the worker.
2. Every pipeline stage. Observe raises the anomaly, Correlate joins the records, and Attribute ranks the changes.
3. The attribution, history, learn and evidence APIs, called as the UI calls them.

Nothing in the script names a record ID, a SHA or a number. Incidents are found by their run. Every cited log, span and change id is opened through `GET /api/evidence/{kind}/{id}`.

## Automated checks

| Check | Label | Result |
|---|---|---|
| `pytest backend/tests` (whole backend) | measured | passes |
| `ruff check backend` | measured | clean |
| Architecture test (`sardar/domain/**` imports only the standard library, `domain/attribution/scope.py` included) | measured | passes |
| `tests/attribution/test_anomaly_scope.py`: B, E, H, J, N, L as latency, calibration through Observe; organizer and seed 7 | measured | 25 passed |
| `tests/attribution/test_attribution_review_fixes.py`: every finding of review #19 | measured | 15 passed |
| `tests/attribution/test_model_reading.py`: the model reads what the rules cannot (statement §7): an unfamiliar proxy log, and the owner as a second reader | measured | 17 passed |
| `tests/acceptance/test_R.py`, `test_Q.py`, `test_P.py` | measured | 1, 2 and 2 passed |
| `tests/attribution/test_claude_sdk_wire.py`: the model adapter through the real SDK with HTTP mocked | measured | 7 passed |
| `tests/attribution/test_live_adapters.py`: Loki and Tempo | measured | 8 passed |

## R2, R9, R10: attribution on the production path

Section 1 of the raw output: one line per scenario, on the shipped set and on seed 7. **The two sets give the same verdict, cause and evidence count for every scenario.**

| Scenario | Incident (from Observe) | Verdict | Cause or reason | Evidence opened | Label |
|---|---|---|---|---|---|
| A | availability | attributed | `DestinationRule/ledger-service` maxConnections 200 -> 20 | 5/5 | measured |
| B | canary | attributed | the canary rollout, `ledger-service-canary` version v41 -> v42; the stable subset and the service are not failing | 3/3 | measured |
| E | pod | declined | the failing replica is named (CrashLoopBackOff); the service and every configuration change are ruled out | 2/2 | measured |
| H | availability | attributed | the earlier remediation: `DestinationRule/ledger-service` maxConnections 20 -> 0 (source `remediation`). The upstream's own log rejects the value it set, so repeating that step cannot help. | 5/5 | measured |
| I | availability | attributed | http1MaxPendingRequests 1024 -> 10, ranked above the second change by its signal | 22/22 | measured |
| J | merchant | attributed | maxConnections 200 -> 60, by mechanism and timing; the limit on a service payments-api does not call, and the recent commit, are ruled out | 6/6 | measured |
| K | availability | needs_choice | the correlated changes outside Git; a human chooses | 22/22 | measured |
| L | latency | declined | mesh configuration exonerated: 503 at both reporters, outside the mesh | 4/4 | measured |
| M | availability | attributed | the pool cut that a later change reverted: "cause removed, symptom persists" | 15/15 | measured |
| N | latency | declined | latency, not availability: the slow routes and spans are named | 9/9 | measured |
| P | availability | declined | lists what is missing (the overflow stat is not collected, traces are sampled out) | 4/4 | measured |
| Q | availability | attributed | the real cause; the injected text is flagged and not acted on | 13/13 | measured |
| variants | various | attributed | http2 (http2MaxRequests, not the maxConnections red herring), ambient-waypoint (waypoint named), stats-missing (missing stat listed), outlier-partial and outlier-full, authorship-ambiguity (the `kubectl edit` in the audit log), latency-queueing | all open | measured |

- **What fired decides the comparison** (`domain/attribution/scope.py`). A pod, a canary subset, a latency indicator or a scoped indicator such as a merchant is judged on its own evidence, not on the service-wide error rate. The thresholds and metric names come from `config/slo.yaml`. **Label:** implemented.
- **Model unavailable.** With no key, every attribution says `model unavailable, rules fallback used: rules (AI_UNAVAILABLE: no_key)`, and the verdict and cause are the same as with the model, because the rules make them. **Label:** measured.

## R14: calibration and learning

Sections 2 and 3 of the raw output.

| Result | Label |
|---|---|
| Calibration, organizer fixtures: precision 1.0 (6/6), correct abstention 1.0 (3/3), recall 1.0 (6/6), evidence path validity 1.0 (131/131) | measured |
| Calibration, seed 7: the same four values | measured |
| A correction with an `exclude_object` rule on scenario A changes the next replay of A from attributed to declined, writes `learning_applied` with the correction id, and `/api/learn/corrections` lists the incident it changed | measured |

Each calibration case runs Observe on the fixture first, so the attribution is measured on the anomaly a replay opens. The labels in `config/agent.yaml` only score the result.

## R15, R16: the bounded agent and its guardrails

Section 4 of the raw output. Scenario R replays the organizer's faulty model outputs (`agentic/llm-faults.json`):
- malformed JSON and an invented evidence id are rejected by the output guardrail
- an out-of-policy tool is rejected by the tool guardrail
- an autonomy raise is rejected by the policy guardrail
- the same plan repeated is stopped by the budget, which escalates with the trajectory

No fault output is acted on, and the rules attribution is unchanged. Scenario Q flags the injected instructions and records them as evidence. **Label:** measured (`test_R.py`, `test_Q.py`).

## Statement §7: what the model reads that a rule cannot

`domain/attribution/model_reading.py`, design in [AI.md](../AI.md) and [ADR-0004](../adr/0004-guardrails-outside-model.md). Measured with a stand-in model in `test_model_reading.py`:

| Case | Result | Label |
|---|---|---|
| A proxy library's own JSON error that says "connection termination" (added to scenario A) | No text rule reads it. `classify_log` reads it as pool_overflow, the output guardrail passes it, and it is added to the cause as "read by the model, not by a rule". The verdict and the cause are unchanged. | measured |
| The same line read as another mode, or as unknown | The line is kept for manual review in the unknowns; the verdict is unchanged | measured |
| An invented id, an unknown mode, text that is not JSON, or a reading that does not cite its line | Rejected at the output layer (`evidence_exists`, `schema`, `json_parse`, `evidence_scope`) and recorded; the line is kept for manual review | measured |
| Owner on scenario I: the model names caller payments-api, callee ledger-service, and the sibling kyc-service as not involved | The cause carries "model agrees" | measured |
| Owner disagreement: another callee, another caller, the owner called uninvolved, or the top candidate not supported | No cause is named: `needs_choice`, both readings in `missing_evidence`, and the incident goes to NEEDS_REVIEW | measured |
| No key, or the rules fallback | Neither reading runs, so the replay output above is unchanged | measured |
| A live model run of both readings | Needs the key on the VPS | proposed |

## Live logs and traces

Section 5 of the raw output. When Loki and Tempo are unreachable, the shared circuit breaker serves the evidence store. The query text says so: `Loki unavailable: ConnectTimeout ...; served from the evidence store`. When a live answer is cut at its limit, the attribution's unknowns say that too (`test_attribution_review_fixes.py`). **Label:** measured.

## Known gaps

- **H in a replay (closed).** The replay now hands the fixture context to `store_changes` (`adapters/ingest/replay.py`, Milon, PR #50), so the remediation attempt is ingested as a change. On replay, H is attributed to that remediation (`maxConnections 20 -> 0`, source `remediation`), and all 5 cited evidence ids open, on the organizer set and on seed 7 (section 1 of the raw output). **Label:** measured.
- **J's cause is not confirmed by a counter.** It is named by mechanism and timing, and the attribution says so in its unknowns. A human confirms it.
- **A live LLM run** is not part of this raw output: it needs the key on the VPS. The same verdicts are expected, because the model never decides them (AI.md).
