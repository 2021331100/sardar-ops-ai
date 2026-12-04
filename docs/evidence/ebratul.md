# Evidence: Decide, Remediate, Verify, Autonomy (Ebratul)

Requirements R4 (ladder and safety classification), R5 (safety chain, idempotent execute), R6 (approval and closure), R11 (Git-first remediation), R12 (verification) and R15 (autonomy, kill switch, budgets). Scenarios A, F, G, H and M, and the Part II variants `gitops-revert-conflict`, `gitops-sync-window` and `gitops-flux-slow`. Design: [ADR-0005](../adr/0005-remediation-never-fights-the-gitops-controller.md).

The labels follow the rules at the top of [EVIDENCE.md](../EVIDENCE.md): **implemented**, **simulated**, **measured** and **proposed**.

## Environment

| Item | Value |
|---|---|
| Commit | `84b34af` (branch `ebratul/remediate`) |
| OS | Linux 7.0 (Ubuntu). Windows needs `tzdata` for the sync-window time zone (`test_environment.py` fails first, with the fix) |
| Python | 3.13.12 |
| Database | SQLite (WAL). The script gives each section its own temporary file. |
| Fixtures | `pset_final/fixtures` (read-only), and the same set regenerated with `--seed 7` |
| Configuration | `config/safety.yaml`: hold 30 min after a human change, `max_actions_per_hour: 3`, approval timeout 10 min, `max_identical_plans: 2`. `config/adapters.yaml`: `remediation: simulated`, `reasoning: rules` |
| Raw output | [`ebratul-remediation-replay.txt`](ebratul-remediation-replay.txt), produced by [`ebratul_remediation_replay.py`](ebratul_remediation_replay.py) |

The script uses the production path end to end:

1. HTTP replay, then outbox, then worker, then every pipeline stage, using the real attribution with no stand-in.
2. The plan and the safety chain.
3. Each human step through the HTTP API, in the same form the UI sends it.

Nothing in the script names a record ID, a SHA or a number. Incidents are found by their run and actions by their kind.

## Automated checks

| Check | Label | Result |
|---|---|---|
| `pytest backend/tests/remediation` | measured | 139 passed |
| `pytest backend/tests` (whole backend) | measured | 707 passed |
| `ruff check backend` | measured | clean |
| `vitest` (frontend: design system, style guard, Plan, Verify, Controls) | measured | 21 passed |
| F, G, H and M on a fixture set regenerated with seed 7 (`test_fresh_seed.py`, `test_api_flow.test_flow_on_a_fresh_seed`) | measured | pass |
| Concurrent requests with one idempotency key (`test_api_flow.test_concurrent_requests_with_one_key_have_one_effect`) | measured | pass: exactly one `applied` and one `action_executed` event |

## R4 and R5: ladder, classification and safety chain

Section 1 of the raw output: the live plan for each scenario, on the shipped set and on seed 7. The two sets give the same decision for every scenario.

| Scenario | Primary step | Safety chain | Status | Label |
|---|---|---|---|---|
| A | `roll_back` of the causing fields | held by `human_recency` (a human changed the object 10 min earlier), `autonomy` and `approval` | AWAITING_APPROVAL | measured |
| F | `roll_back` | held by `human_recency`, `emergency` (EMERGENCY- change), `autonomy` and `approval` | AWAITING_APPROVAL | measured |
| G | `roll_back` | refused by `self_heal_ownership` (`CONTROLLER_CONFLICT`: argocd reverts within 30 s); `open_revert_pr` offered next to it | ESCALATED | measured |
| M | `load_shed`, blast radius `multi_service` | held by `blast_radius`, `autonomy` and `approval`; the same revert is not offered again | AWAITING_APPROVAL | measured |
| gitops-revert-conflict | `roll_back` | refused by `self_heal_ownership`, also held by `emergency` | ESCALATED | measured |
| gitops-sync-window | `roll_back` | held by `sync_window` (argocd deny window active), `autonomy` and `approval` | AWAITING_APPROVAL | measured |
| gitops-flux-slow | `roll_back` | refused by `self_heal_ownership` (flux reverts at its next reconcile, every 10 min) | ESCALATED | measured |

- **Guard order.** The chain runs every guard in a fixed order:
  1. `human_recency`
  2. `emergency`
  3. `self_heal_ownership`
  4. `sync_window`
  5. `idempotency`
  6. `blast_radius`
  7. `autonomy`
  8. `action_budget`
  9. `approval`

  Each step stores the verdict and reason of every guard, and the Plan tab shows them in that order (`domain/safety/`). **Label:** implemented.
- **Safety classification.** Every step carries an idempotency class, reversibility with an undo, a blast radius and the autonomy level it needs. The "Not in this plan" list gives the reason for each rung the ladder skipped (`domain/remediation/ladder.py`). **Label:** implemented.

## R5 and R6: execute once, approval and closure

Sections 2 and 3 of the raw output.

| Step | Observed | Label |
|---|---|---|
| The agent executes A's held step | `409 RECENT_HUMAN_CHANGE`, with the author, commit, field and the 30 min rule | measured |
| An SRE approves, then executes with key `evidence-a` | `applied` | measured |
| The same key again | `replayed`. 1 `action_executed` and 1 `action_replayed` event: the record is kept, with no second effect | measured |
| Merge of a revert PR before approval | `409 APPROVAL_MISSING` | measured |
| An approved step with the kill switch on | `409 KILL_SWITCH_ON` | measured |
| The agent closes the incident | `403 FORBIDDEN_ROLE`: closure is a human decision | measured |
| An SRE closes an incident with no recorded verification | `409 VERIFICATION_MISSING`, and a `closure_refused` event is recorded | measured |
| An SRE closes after a recovered verification | `200`, RESOLVED | measured |

The three refusals named in ebratul.md (`RECENT_HUMAN_CHANGE`, `APPROVAL_MISSING`, `KILL_SWITCH_ON`) each have their own code and message. **Label:** implemented.

## R11: Git remediation saga

Section 4 of the raw output.

The operator picks the revert PR, and the saga runs to the end. Each scenario runs on its own database.

| Scenario | PR | Merge before approval | After approval | Same key | CI checks | Live value equals Git | Label |
|---|---|---|---|---|---|---|---|
| G | opened | `APPROVAL_MISSING` | applied: merge, sync and verify done | replayed | yaml, schema, values, patch, later_commits_kept, mergeable: all ok | yes | measured |
| gitops-revert-conflict | opened | `APPROVAL_MISSING` | applied | replayed | all ok; `later_commits_kept` keeps the EMERGENCY- commit | yes | measured |
| gitops-flux-slow | opened | `APPROVAL_MISSING` | applied (flux reconcile requested) | replayed | all ok | yes | measured |
| gitops-sync-window | opened | `APPROVAL_MISSING` | `waiting_sync`: merged, waiting for the deny window to close; nothing compensated | replayed | all ok | waits for the controller | measured |

- **The patch is field-level, never `git revert`.** A later commit to the same file is kept. In `test_saga.py` the PR diff touches only `maxConnections`, and the EMERGENCY- field keeps its value. **Label:** implemented.
- **Compensations run in reverse order.** On a failure, rejection, escalation or approval timeout: `revert_merge` first, then `resync`, then `close_pr`. A CI or sync step that raises is compensated the same way as one that fails (`test_saga.py`, `test_remediation_review_fixes.py`). **Label:** implemented.
- **The waiting sync is retried by the worker.** It uses the run's clock from the merge onward and moves the incident to VERIFYING once the window closes (`test_saga.test_sync_window_holds_the_merged_pr_and_the_worker_syncs_when_it_closes`). **Label:** implemented.
- **Out-of-band writes during a deny window.** An approved direct `roll_back` made while the controller is paused is written back to Git's value by the controller once the window closes. This is recorded as `action_failed` with reason `controller_revert`, which fires platform alert #3 (`test_controller_revert.py`). **Label:** implemented.
- **Git and the controller are simulated.** The repository is a real local Git repository, rebuilt per run from the fixture's own commits with their authors and messages. Argo CD and Flux are a state machine. **Label:** simulated.

## R12: verification

Sections 2 and 5 of the raw output.

| Case | Observed | Label |
|---|---|---|
| A after the roll back | `recovered`: cause removed (both fields restored to Git's previous values) and symptom resolved (error rate 0.095% over 2 hold windows, burn 0.9×, limit 2×) | measured, on simulated post-remediation telemetry |
| M | The ladder state is `cause_removed_symptom_persists`. The plan is `load_shed` plus `escalate`. After approval, verification shows the cause still removed and the symptom resolved over 2 windows. One plan was proposed, so there is no loop. | measured, on simulated telemetry |
| A plan that keeps failing verification | Escalates after `max_identical_plans` with the full evidence bundle: attribution, plan, actions, verifications and trajectory (`test_api_flow.test_H_no_endless_retry_escalates_with_the_bundle`) | implemented |
| H, cause is a remediation that already ran (attribution's `source: remediation`, or a roll_back in the history that set the value the cause is now at) | Ladder state `remediation_caused`: rolling it back would restore the value it was reverting, so both revisions are broken. The plan is a single `escalate` and the incident escalates at once with the bundle. Nothing runs. Tested on the shipped set and seed 7, with the cause read from the fixture through attribution's own ingest (`test_remediation_caused.py`). The Plan tab shows the reason in a banner. | implemented |

Cause removed and symptom resolved are checked and reported separately, both in the API and on the Verify tab. **Label:** implemented.

## R15: autonomy, kill switch and budgets

Section 3 of the raw output.

| Step | Observed | Label |
|---|---|---|
| The agent turns the kill switch on | `200`: the agent may stop itself | measured |
| Pressed again while on | `200`, and only 1 toggle recorded | measured |
| An approved step with the switch on | `409 KILL_SWITCH_ON` | measured |
| The agent turns the switch off | `403 FORBIDDEN_ROLE` | measured |
| The agent raises autonomy to L3 | `403 FORBIDDEN_ROLE`. Model output can never raise autonomy. | measured |
| The same approved step after an SRE turns the switch off | `applied` | measured |
| Five approved steps in a row (limit 3 per hour, platform-wide) | applied, applied, applied, then `ACTION_BUDGET_EXHAUSTED` twice | measured |

- **L2 against L3.** The same step is held at L2 and runs on its own at L3 (`test_policy.test_same_action_is_held_at_l2_and_runs_at_l3`). **Label:** implemented.

## Known gaps

- **H on the live path stops at NEEDS_REVIEW.**
  - What happens: the attribution declines host_ejection ("no change on ledger-service touches a field that can cause host_ejection"), so no plan is made. History stays readable.
  - What is tested: the remediation half of H, with a plan that fails verification, escalating after `max_identical_plans` with the bundle and no endless retry, is tested with an attributed cause.
  - Where it is tracked: the attribution side is in [#19](https://github.com/2021331100/sardar-ops-ai/issues/19). Omi's attribution names the earlier remediation as the cause once Milon's ingest of `context.remediation_attempt` is on main. The ladder already handles that cause (`remediation_caused`, above).
  - **Label:** implemented for the remediation half; the live end-to-end path is open.
- **The sync-window case waits in `waiting_sync`** until the run's clock passes the window's end. The script stops there; the worker retry is covered by the test above.
- **Revert PRs go to a local Git repository, not to GitHub.** With a real forge, the `GitPort` adapter would call its API. The domain saga, the guards and the ladder would not change (ADR-0005).
