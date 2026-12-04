# infra/mesh (simulated GitOps repository)

Owner: Ebratul. The Git side of R11 remediation.

Each scenario run gets its own real, local Git repository, built when a plan first needs it by
`backend/src/sardar/adapters/remediation/git_pr.py`:

- a baseline commit with every tracked manifest at its value before the run's first recorded change;
- one commit per fixture commit, with the original author, date and message (`fixture-sha:` and
  `change-record:` trailers keep the link to the change event).

Repositories are runtime data and are not committed:
`<directory of SARDAR_DB>/gitops/<database name>/<run id>/infra-mesh`.

A revert PR is a branch `sardar/revert-<sha>-<action id>` with a field-level patch of the causing
commit's own fields. It is never `git revert <sha>` and never a checkout of the previous file
revision, because either would also undo later commits on the same file (the `gitops-revert-conflict`
variant: an `EMERGENCY-1142` commit, change record `CHG-2207`). CI on the branch checks that the YAML
parses, that the manifest schema holds, that the pool values are positive, that only the patched fields
changed, that later commits are kept, and that the branch merges cleanly.

The GitOps controller stand-in (`gitops_controller_sim.py`) syncs the merged revision to the simulated
cluster: Argo-style self-heal syncs at once, Flux-style gets a reconcile request instead of waiting for
its 10-minute interval, and a deny sync window defers the sync until it closes.

Inspect a run's repository:

```bash
git -C data/gitops/sardar/RUN-0001/infra-mesh log --graph --format='%h %an %s'
```
