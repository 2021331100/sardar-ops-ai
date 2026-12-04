# ADR-0002: Event-sourced incidents, a transactional outbox, and two stateless API instances

- Status: accepted
- Owner: Sagor
- Requirements: R13, R17; statement §8–§9 (history and lifecycle), §14A (reliability), §14C (fail-closed), §14D (concurrency and replay integrity)

## Context

An incident commander is judged on its history as much as its decisions. A reviewer must be able to see who changed what, when, and why: what the model proposed, what a human confirmed, what the system refused. That history has to survive a refresh, a restart, and the loss of one API instance mid-incident (R17).

Four reliability requirements shape the storage:

1. **Nothing is lost or applied twice.** A remediation interrupted halfway is retried without its side effect happening twice. Two identical submissions with the same idempotency key produce one effect and two records.
2. **The API never runs remediation inline.** Analysis and actions run in a separate worker. If the worker stops, the API stays up and queued work resumes when it returns.
3. **Fail closed.** Remediation is refused when the platform cannot write its own state and audit trail. Reads keep working in a clearly labelled read-only mode.
4. **Any instance can serve any request.** Idempotency keys and queued work live in the shared store, not in process memory.

There is no budget for a broker, Postgres or Kubernetes. The statement says none is required, and the demo runs on one laptop or one VPS.

## Decision

**Event sourcing with a CQRS projection, a transactional outbox, and stateless API instances over one SQLite database in WAL mode.**

- **Events are the source of truth.** Every state change is an immutable row in `events` (`domain/events.py` lists the types). Database triggers reject `UPDATE` and `DELETE` on that table. `incidents_view` is a projection, built by `domain/incidents.py: project()` in the same transaction as the event. `rebuild_projections()` can drop it and rebuild it from the stream, and a test does that.
- **One command service.** `IncidentCommandService` is the only path from the API and the worker to incident state:
  - `open`, `transition`, `record`, `change_severity`, `reopen`
  - `domain/lifecycle.py` checks every transition (RESOLVED needs a verification and a closure)
  - concurrent writers are caught with an expected version (`VersionConflict`)
  - a unique index lets only one open incident exist per anomaly signature (dedup)
- **Transactional outbox.** A command that needs follow-up work writes its events and its `outbox` rows in one `BEGIN IMMEDIATE` transaction. The API returns at that point.
  - The worker claims a job with a lease (`claim_next`). On success it completes the job.
  - On failure it retries with backoff up to `worker.max_attempts`, then dead-letters the job. A domain error is dead-lettered at once.
  - If the worker dies, the lease expires and another worker runs the job.
  - Delivery is at-least-once. Handlers make it effectively-once by keying side effects by idempotency key, and the `idempotency_keys` table is Ebratul's.
- **Two instances behind nginx.**
  - `make api` runs `api-8001` and `api-8002` from the same code against the same database, and `infra/nginx.conf` balances between them.
  - nginx retries a request on the other instance when one errors or returns 502/503 (`proxy_next_upstream`, `max_fails=1 fail_timeout=5s`).
  - `/health` reports liveness. `/ready` reports dependency state: 503 only when the instance cannot read its store or has migrations pending.
  - A stopped worker or an open circuit breaker keeps `/ready` at 200 and is listed in `degraded`. Both instances share the worker, so treating it as "not ready" would take the whole API down. That would contradict §14A.
- **Fail closed in one place.** Every state-changing endpoint calls `deps.require_writable()` first. When the store cannot take its write lock, the endpoint answers `503 DEGRADED_READ_ONLY` and the UI shows a read-only banner, while reads keep working.
- **The platform watches itself from the same store (R13).**
  - Heartbeats (`worker`, `api:<instance>`), request samples, spans and alert state are tables too.
  - The worker and every API instance evaluate the three alerts. A compare-and-set in the store means one state change produces one `alert_fired` or `alert_cleared` event.
  - The dead-man's switch still fires when the worker is gone, because the API evaluates it.

## Consequences

- **Restart loses nothing.** The tests cover this: replaying the stream gives the same projection, and the history API returns the full trail for any incident, plan or action.
- **Proven with real processes, not mocks** (`tests/core/test_chaos.py`, `make test-chaos`):
  - A worker is `SIGKILL`ed in the middle of a job. A restarted worker takes the job over after its lease runs out, and the side effect exists once (attempts = 2).
  - While the worker is dead, the API answers and `/ready` is 200.
  - Holding the database write lock turns writes into `DEGRADED_READ_ONLY` while reads succeed.
- **SQLite limits the deployment to one host.** WAL allows many readers and one writer at a time, and `busy_timeout` serialises writers. Our write rate (incident events, a few jobs a second, batched telemetry) fits easily. Running on several hosts would mean moving the store adapter to Postgres. The `AuditStore` port is the only thing that would change.
- **Losing the shared database file loses everything.** Backups are the operator's job (`docs/DEPLOY.md`). This trade-off is accepted for a demo-scale system.
- **Projections are eventually rebuilt, but synchronously maintained.** A reader never sees an event without its projection. A bug in `project()` would fail the write rather than corrupt the view, which is the behaviour we want.
- **A lesson from the build.** Because each owner's migration used `CREATE TABLE IF NOT EXISTS`, two owners picking the same table name (`spans`) produced no error; the second table was silently never created. `tests/core/test_migrations.py` now fails the build when two migration files create the same table or index, and `migrate.py` repairs databases that were migrated before the fix.
