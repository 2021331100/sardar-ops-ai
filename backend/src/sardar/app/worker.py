"""Worker process, separate from the API (statement §14A, R17). Owner: Sagor.

- Claims outbox jobs with a lease (at-least-once; a crashed worker's job runs again after the lease).
- Built-in jobs: run_pipeline / resume_pipeline. execute_action and verify come from Ebratul's
  JOB_HANDLERS (deps.JOB_MODULES); a topic with no handler stays queued, it is never dropped.
- Domain errors (unknown run, invalid transition ...) are permanent: the job is dead-lettered at once.
  VersionConflict and unexpected errors are retried up to worker.max_attempts.
- Writes a heartbeat every worker.heartbeat_seconds from its own thread (dead-man's switch, /ready), so a
  long job such as an LLM-backed attribution does not make a live worker look dead. The beat stops when the
  main loop has made no progress for lease_seconds, so a hung worker still trips the switch. Periodic hooks
  run on the main loop.
- Evaluates the three platform alerts every platform.alert_eval_seconds (the API instances do too, so the
  dead-man's switch still fires when this process is gone). Logs are JSON lines with trace ids (R13).
- The API never runs remediation inline; it only enqueues.

Run: make worker   (python -m sardar.app.worker)
"""

from __future__ import annotations

import os
import signal
import socket
import threading
import time
from collections.abc import Callable

from sardar.adapters.store.migrate import migrate
from sardar.app import telemetry
from sardar.app.config import settings
from sardar.app.deps import Services, build_pipeline, extra_job_handlers, services, worker_settings
from sardar.domain.errors import DomainError, NotFound, ValidationFailed, VersionConflict
from sardar.domain.types import PipelineContext

Handler = Callable[[dict, Services], None]


def handle_run_pipeline(payload: dict, svc: Services) -> None:
    """{"run_id"} runs the chain from the start; {"incident_id", "from_stage"?} resumes an incident."""
    pipeline = build_pipeline(svc)  # rebuilt per job: a config change applies to the next run
    if payload.get("incident_id"):
        incident = svc.command.get(payload["incident_id"])
        run = svc.run_catalog.get_run(incident.run_id)
        if run is None:
            raise NotFound(f"Run {incident.run_id} not found", detail=f"incident {incident.id} refers to it")
        ctx = PipelineContext(run=run, incident=incident, anomaly=None)
        start = payload.get("from_stage") or "correlate"
        with svc.span("pipeline.resume", incident_id=incident.id, run_id=run.id, from_stage=start):
            pipeline.run(ctx, start_at=start)
        return
    run_id = payload.get("run_id")
    if not run_id:
        raise ValidationFailed("run_pipeline job needs run_id or incident_id", detail=f"payload: {payload}")
    run = svc.run_catalog.get_run(run_id)
    if run is None:
        raise NotFound(f"Run {run_id} not found", detail="replay the scenario first (POST /api/scenarios/{id}/replay)")
    with svc.span("pipeline.run", run_id=run_id):
        pipeline.run(PipelineContext(run=run, incident=None, anomaly=None))


BUILTIN_HANDLERS: dict[str, Handler] = {
    "run_pipeline": handle_run_pipeline,
    "resume_pipeline": handle_run_pipeline,
}


class Worker:
    def __init__(self, svc: Services, handlers: dict[str, Handler], periodic: list[Callable[[Services], None]],
                 *, owner: str, lease_seconds: float = 60, max_attempts: int = 5) -> None:
        self.svc = svc
        self.handlers = handlers
        self.periodic = periodic
        self.owner = owner
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        self.current: dict | None = None  # the job being handled: {"id", "topic", "started"} (monotonic)
        self.progress_at = time.monotonic()  # the main loop's last sign of life

    def alive(self) -> None:
        self.progress_at = time.monotonic()

    def beat(self) -> None:
        job = self.current
        info: dict = {"pid": os.getpid(), "topics": sorted(self.handlers)}
        if job:
            info["job"] = {"id": job["id"], "topic": job["topic"],
                           "running_seconds": round(time.monotonic() - job["started"], 1)}
        self.svc.store.beat("worker", self.owner, info)

    def process_once(self) -> dict | None:
        """Claim and run at most one job. Returns {"job": id, "result": applied|retry|dead|lost} or None."""
        job = self.svc.store.claim_next(list(self.handlers), self.owner, self.lease_seconds)
        if job is None:
            return None
        handler = self.handlers[job["topic"]]
        self.current = {"id": job["id"], "topic": job["topic"], "started": time.monotonic()}
        try:
            with self.svc.span(f"job.{job['topic']}", job_id=job["id"], attempt=job["attempts"]):
                handler(job["payload"], self.svc)
        except VersionConflict as exc:
            result = self.svc.store.fail_job(job["id"], self.owner, f"{exc.code}: {exc.message}", self.max_attempts)
        except DomainError as exc:  # permanent: retrying cannot help
            result = self.svc.store.fail_job(job["id"], self.owner, f"{exc.code}: {exc.message} ({exc.detail})",
                                             max_attempts=0)
        except Exception as exc:
            telemetry.log.exception("job %s failed: %s", job["id"], exc)
            result = self.svc.store.fail_job(job["id"], self.owner, f"{type(exc).__name__}: {exc}",
                                             self.max_attempts)
        else:
            result = "applied" if self.svc.store.complete_job(job["id"], self.owner) else "lost"
        finally:
            self.current = None
            self.alive()
        telemetry.record_job(job["topic"], result)
        return {"job": job["id"], "topic": job["topic"], "result": result}

    def tick_periodic(self) -> None:
        self.beat()
        self.run_hooks()

    def run_hooks(self) -> None:
        for fn in self.periodic:
            try:
                fn(self.svc)
            except Exception as exc:  # a broken hook must not stop the worker
                telemetry.log.warning("periodic %s failed: %s", getattr(fn, "__name__", fn), exc)


class Heartbeat:
    """Beats for `worker` every `every` seconds from a daemon thread, while the main loop is live.

    Live means the main loop made progress within `stall_after` seconds (the job lease): a job that runs
    longer than its lease is reclaimed by another worker anyway, so this one is reported as stalled.
    """

    def __init__(self, worker: Worker, every: float, stall_after: float) -> None:
        self.worker = worker
        self.every = every
        self.stall_after = stall_after
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="worker-heartbeat", daemon=True)

    def beat_once(self) -> bool:
        """Write one beat if the main loop is live. Returns whether it wrote."""
        if time.monotonic() - self.worker.progress_at > self.stall_after:
            return False
        try:
            self.worker.beat()
        except Exception as exc:  # a locked store must not kill the thread; the next beat tries again
            telemetry.log.warning("heartbeat failed: %s", exc)
            return False
        return True

    def _run(self) -> None:
        while not self._stop.is_set():
            self.beat_once()
            self._stop.wait(self.every)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=self.every + 1)


_running = True


def _stop(*_: object) -> None:
    global _running
    _running = False


def build_worker(owner: str | None = None) -> Worker:
    cfg = worker_settings()
    extra, periodic = extra_job_handlers()
    return Worker(
        services(),
        {**BUILTIN_HANDLERS, **extra},
        periodic,
        owner=owner or f"worker@{socket.gethostname()}:{os.getpid()}",
        lease_seconds=cfg["lease_seconds"],
        max_attempts=int(cfg["max_attempts"]),
    )


def evaluate_platform_alerts(svc: Services) -> None:
    from sardar.app.platform_ops import evaluate_alerts

    for c in evaluate_alerts(svc.store, actor="platform@worker"):
        telemetry.log.info("alert %s %s", c["alert"], c["change"])


def main() -> None:
    migrate(settings().db_path)
    cfg = worker_settings()
    worker = build_worker()
    telemetry.setup(worker.owner)
    from sardar.app.platform_ops import platform_settings

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    telemetry.log.info("worker started: %s topics=%s db=%s", worker.owner, sorted(worker.handlers),
                       settings().db_path)
    heartbeat = Heartbeat(worker, float(cfg["heartbeat_seconds"]), float(cfg["lease_seconds"]))
    heartbeat.start()
    last_hooks = last_eval = 0.0
    while _running:
        worker.alive()
        if time.monotonic() - last_hooks >= cfg["heartbeat_seconds"]:
            worker.run_hooks()
            last_hooks = time.monotonic()
        if time.monotonic() - last_eval >= platform_settings()["alert_eval_seconds"]:
            try:
                evaluate_platform_alerts(worker.svc)
            except Exception as exc:  # alerts must not stop job processing
                telemetry.log.warning("alert evaluation failed: %s", exc)
            last_eval = time.monotonic()
        done = worker.process_once()
        if done:
            telemetry.log.info("%s %s -> %s", done["job"], done["topic"], done["result"])
        else:
            time.sleep(cfg["poll_seconds"])
    heartbeat.stop()
    telemetry.flush()
    telemetry.log.info("worker stopped")


if __name__ == "__main__":
    main()
