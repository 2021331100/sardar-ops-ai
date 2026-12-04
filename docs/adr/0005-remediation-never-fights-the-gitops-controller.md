# ADR-0005: Remediation goes through Git and never fights the GitOps controller

- Status: accepted
- Owner: Ebratul
- Requirements: R4 (ladder), R5 (safety chain, idempotent execute), R11 (Git-first remediation), R12 (verification), R13 (own telemetry), R15 (autonomy). Scenarios G, M, and the Part II variants `gitops-revert-conflict`, `gitops-flux-slow` and `gitops-sync-window`.

## Context

In the Kolapata Pay mesh, `infra/mesh` is owned by a GitOps controller. Argo CD with self-heal puts Git's value back within about 30 s of any out-of-band change. Flux reconciles every 10 minutes and does the same thing later, without saying anything. Everything in Git is what the cluster *will* look like, whatever anyone types into it.

If an automated fix ignores that, three failures follow. All three are in the fixtures:

1. **The fix flaps (G).** A `roll_back` written straight to the cluster is reverted by the controller. The error rate drops and then comes back. If the agent sees the bad value again, it reverts again, and the agent and the controller end up in a loop that never shows in Git.
2. **The fix silently expires (`gitops-flux-slow`).** Under Flux, the same out-of-band write seems to work and passes a short verification. Then the next reconcile puts the bad value back. An operator who closed the incident finds out from the next page.
3. **The "revert" undoes someone else's fix (`gitops-revert-conflict`).** `git revert <sha>`, or checking out the file's previous revision, also removes a later commit to the same file. Here that commit is `EMERGENCY-1142` (CHG-2207), a deliberate emergency cap on the ledger queue.

There are two more constraints:

- **Sync windows.** A deny window means the controller will not apply anything for a while, not even a correct fix.
- **Metastable recovery (M).** A revert can remove the cause while retries keep the upstream overloaded. Repeating the revert changes nothing, and verifying it again forever is a loop.

## Decision

**Git is the only way the agent changes controller-owned config. A change to Git is a saga with compensations, and the safety chain refuses anything that would compete with the controller.**

1. **The safety chain refuses the out-of-band path** (`domain/safety/guards.py`).
   - The `self_heal_ownership` guard reads the run's controllers (`context.controllers`, else `config/safety.yaml`). It refuses a direct `roll_back` on an object that a self-healing controller owns, with `CONTROLLER_CONFLICT`. The refusal names the controller, its path, its revert interval and any earlier revert.
   - The `sync_window` guard holds a change while a deny window is active.
   - The same guards allow `open_revert_pr`, because a PR does not compete with the controller: the controller is the one that applies it.
2. **The ladder always offers the Git path next to the direct one** (`domain/remediation/ladder.py`). `open_revert_pr` carries the same field-level change as `roll_back`. `config/adapters.yaml ports.remediation` chooses the primary step:
   - `git_pr` makes the Git step primary.
   - `simulated` keeps the direct step primary. Then G is refused and escalated, and the operator can choose **Resume through Git**.
   - The value is read on every plan, so it can be switched live.
3. **The PR is a field-level patch, never `git revert`** (`adapters/remediation/git_pr.py`).
   - Only the attributed field (and other fields of the same commit) is written back.
   - Later commits to the file are listed in the PR body as kept.
   - CI checks that the YAML parses, that the schema is intact and the values are valid, that the patch touches only the intended fields, that later commits are kept, and that the branch merges cleanly (`git merge-tree`).
4. **The saga** (`domain/remediation/saga.py`) runs:

   ```
   safety_chain → open_pr → ci → approval → merge → sync → verify
   ```

   - Everything up to CI is only a proposal, so it runs as soon as the chain does not refuse.
   - Merging always needs a named human. The approval is checked against the action's argument digest, so changed arguments need a new approval.
   - `sync` waits for the controller and confirms the live value against Git:
     - Argo CD self-heal: applied at once.
     - Flux: reconcile requested. The record says that an out-of-band fix would have been reverted at the next interval.
     - Deny window: the merged PR waits (`waiting_sync`) and nothing is compensated, because main already holds the fix. The incident stays EXECUTING. A worker tick moves the run's clock on from the merge and retries the sync. Once the window has closed, the sync is confirmed and the incident moves to VERIFYING.
   - Each step is a `saga_step` event and a `saga.<step>` span.
5. **Compensations run in reverse order** on any failure, rejection, escalation or approval timeout:
   - `sync → resync`
   - `merge → revert_merge`: a revert commit on main. History is never rewritten.
   - `open_pr → close_pr`: the PR is closed and the branch deleted.

   - `resync` runs after `revert_merge`, so the controller applies the reverted Git. It also runs when a sync failed part-way after the merge.
   - A CI or sync step that raises is compensated like one that fails.
   - Git sequences on one run's repository hold a per-run lock, because two API instances and the worker share it.

   `saga_compensated` lists what ran. A compensation that fails is recorded, and the rest still run.
6. **A metastable state is answered by shedding load, not by the same revert.**
   - The run's counters can show that the cause's change was already reverted, the cause's own Envoy flag (UO) stopped, and the upstream kept answering 5xx. A failed verification can show the same thing ("cause removed, symptom persists"). Either way, the ladder does not offer the revert again.
   - The plan gets a `load_shed` step instead. Its blast radius is `multi_service`, because it rejects traffic on purpose, so it is always held for a human.
   - Verification then checks that the cause is still removed and that the symptom stays resolved for the hold windows.

## Consequences

- **G, flux-slow and sync-window resolve the same way an SRE would resolve them.** Nothing reaches the cluster except through the controller, so the controller never fights the fix, and the fix never expires at the next reconcile.
- **The emergency mitigation survives.** The revert-conflict PR keeps CHG-2207, and CI fails the PR if it does not.
- **Every change is reviewable afterwards.** The PR, its CI checks, the approver and rationale, the merge commit, what the controller did, and any compensation are in the incident history. They are on the Plan tab's Git remediation panel and on `/platform` as spans.
- **Cost: the Git path is slower than a direct write.** It needs a human merge (L1 for every Git remediation), and under Flux it waits for a reconcile. That is deliberate: a slower fix that stays fixed beats a fast one that flaps.
- **Cost: the Git repository and the controllers are simulated.** The repo is a real local repo per run, built from the fixture's commits with their authors and messages. The controllers are a state machine, not real Argo CD or Flux.
  - What would change with real ones: the `GitPort` adapter would call the forge's API for PRs and checks, and the `SyncPort` adapter would read the controller's Application or Kustomization status.
  - The domain saga, the guards and the ladder would not change.
- **The one out-of-band write that is allowed is also the one the controller undoes.**
  - While a deny sync window pauses the controller, the safety chain lets a human approve a direct `roll_back`. That fix holds only until the window closes.
  - A worker tick (`domain/remediation/drift.py`, `check_controller_reverts`) follows the run's clock from the write onward.
  - Once the controller may sync again, the tick writes Git's value back as the controller's own change. It records `action_failed` with reason `controller_revert` once per action and escalates the open incident: Git still holds the bad value, and the follow-up is the revert PR.
  - Platform alert #3 (Sagor's `domain/alerts.py`) fires on that reason, so no new event type was needed.
