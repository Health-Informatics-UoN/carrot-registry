"""
The import worker's loop (manage.py run_import_worker).

It runs up to REGISTRY_IMPORT_MAX_ACTIVE_RUNS jobs at once, each in a child
process of its own (runner.child_main), and every second:

- reaps finished children: one that exited without finishing its job (a
  crash, say out of memory) has the job retried or failed (runner.settle);
- stops a child running longer than REGISTRY_IMPORT_TIMEOUT_SECONDS and fails
  its job;
- claims jobs into free slots when NOTIFY cr_import arrives, a slot frees up,
  or REGISTRY_IMPORT_POLL_SECONDS pass.

Every third of a lease it renews its jobs' leases, settles jobs whose lease ran
out (their worker died), and fails jobs whose file was never stored.

On stop (SIGTERM, e.g. an App Service restart or deploy) it stops its children
and gives their jobs back to the queue, without using up an attempt. A load is
one transaction, so a stopped child leaves nothing half-imported.
"""

from __future__ import annotations

import logging
import multiprocessing
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import psycopg
from django.conf import settings
from django.db import connections

from importer import db, queue, runner

logger = logging.getLogger(__name__)

# How long the loop waits for a notification before checking its children.
TICK_SECONDS = 1.0
# Wait before the loop starts again after an error.
RETRY_LOOP_SECONDS = 5.0
# How long a stopped child gets to exit before it is killed.
STOP_GRACE_SECONDS = 5.0
TIMEOUT_MESSAGE = (
    "The import took too long and was stopped. Try a smaller file, or contact "
    "an administrator."
)


@dataclass
class Running:
    import_job_id: str
    attempt: int
    process: multiprocessing.process.BaseProcess
    started: float = field(default_factory=time.monotonic)


def start_child(
    import_job_id: str, attempt: int
) -> multiprocessing.process.BaseProcess:
    """Start a job's child process."""
    process = multiprocessing.get_context("spawn").Process(
        target=runner.child_main,
        args=(import_job_id, attempt, connections["default"].settings_dict["NAME"]),
        name=f"import-{import_job_id}",
    )
    process.start()
    return process


class Worker:
    def __init__(
        self,
        max_runs: int | None = None,
        start: Callable[[str, int], multiprocessing.process.BaseProcess] = start_child,
    ):
        self.max_runs = max_runs or settings.REGISTRY_IMPORT_MAX_ACTIVE_RUNS
        self.start = start
        self.running: dict[str, Running] = {}
        self.maintenance_interval = settings.REGISTRY_IMPORT_LEASE_SECONDS / 3

    # --- the loop -----------------------------------------------------------

    def run(self, stop: threading.Event) -> None:
        """Run until ``stop`` is set, then give back the jobs still running."""
        logger.info("import worker: up to %s imports at once", self.max_runs)
        try:
            while not stop.is_set():
                try:
                    with self._listen() as listener:
                        self._loop(stop, listener)
                except Exception:
                    # E.g. the database went away, or a deploy's new migration
                    # isn't applied yet (the api applies it as it starts). Keep
                    # the children, and try again.
                    logger.exception("import worker: loop failed; retrying shortly")
                    stop.wait(RETRY_LOOP_SECONDS)
        finally:
            self.stop_all()

    def _listen(self) -> psycopg.Connection:
        conn = db.connect()
        conn.autocommit = True
        conn.execute(f"LISTEN {queue.IMPORT_CHANNEL}")
        return conn

    def _loop(self, stop: threading.Event, listener: psycopg.Connection) -> None:
        next_poll = next_maintenance = 0.0
        woken = False
        while not stop.is_set():
            freed = self.reap()
            now = time.monotonic()
            if now >= next_maintenance:
                self.maintain()
                next_maintenance = now + self.maintenance_interval
            if woken or freed or now >= next_poll:
                self.fill()
                next_poll = now + settings.REGISTRY_IMPORT_POLL_SECONDS
            woken = any(
                True for _ in listener.notifies(timeout=TICK_SECONDS, stop_after=1)
            )

    # --- the steps of the loop -------------------------------------------------

    def fill(self) -> None:
        """Claim jobs into the free slots."""
        while len(self.running) < self.max_runs:
            claimed = queue.claim()
            if claimed is None:
                return
            import_job_id, attempt = claimed
            try:
                process = self.start(import_job_id, attempt)
            except Exception:
                logger.exception("import worker: could not start job %s", import_job_id)
                runner.settle(import_job_id, attempt)
                continue
            self.running[import_job_id] = Running(import_job_id, attempt, process)
            logger.info(
                "import worker: started job %s (attempt %s)", import_job_id, attempt
            )

    def reap(self) -> bool:
        """Deal with children that ended or ran too long. True if a slot freed up."""
        freed = False
        for job in list(self.running.values()):
            if job.process.is_alive():
                if (
                    time.monotonic() - job.started
                    > settings.REGISTRY_IMPORT_TIMEOUT_SECONDS
                ):
                    logger.error("import worker: job %s timed out", job.import_job_id)
                    self._stop_process(job.process)
                    self._settled(job, timed_out=True)
                    freed = True
                continue
            job.process.join()
            if job.process.exitcode != 0:
                logger.error(
                    "import worker: job %s's process exited with %s",
                    job.import_job_id,
                    job.process.exitcode,
                )
            # A child that exited cleanly has recorded the outcome; settle
            # does nothing then, as the job is no longer RUNNING.
            self._settled(job)
            freed = True
        return freed

    def maintain(self) -> None:
        """Renew this worker's leases, recover expired ones, fail stale jobs."""
        for job in self.running.values():
            try:
                if not queue.renew(job.import_job_id, job.attempt):
                    logger.warning(
                        "import worker: job %s is no longer held by attempt %s",
                        job.import_job_id,
                        job.attempt,
                    )
            except Exception:
                logger.exception(
                    "import worker: could not renew job %s's lease", job.import_job_id
                )
        try:
            for import_job_id, attempt in queue.expired():
                if import_job_id in self.running:
                    continue  # ours: renewed above, or will be next time
                logger.warning(
                    "import worker: job %s's lease ran out (attempt %s)",
                    import_job_id,
                    attempt,
                )
                runner.settle(import_job_id, attempt)
            for import_job_id in queue.fail_never_available():
                logger.warning(
                    "import worker: job %s never got its file", import_job_id
                )
        except Exception:
            logger.exception("import worker: queue maintenance failed")

    def stop_all(self) -> None:
        """Stop every child and give its job back to the queue."""
        for job in list(self.running.values()):
            self._stop_process(job.process)
            try:
                if queue.release(job.import_job_id, job.attempt):
                    logger.info("import worker: gave job %s back", job.import_job_id)
            except Exception:
                # Its lease runs out, and another worker retries it then.
                logger.exception(
                    "import worker: could not give job %s back", job.import_job_id
                )
        self.running.clear()

    # --- helpers ---------------------------------------------------------------

    def _settled(self, job: Running, timed_out: bool = False) -> None:
        del self.running[job.import_job_id]
        try:
            if timed_out:
                from importer.steps.on_failure import fail_job

                fail_job(job.import_job_id, job.attempt, TIMEOUT_MESSAGE)
            else:
                runner.settle(job.import_job_id, job.attempt)
        except Exception:
            # Its lease runs out, and maintain() settles it then.
            logger.exception(
                "import worker: could not settle job %s", job.import_job_id
            )

    @staticmethod
    def _stop_process(process: multiprocessing.process.BaseProcess) -> None:
        if process.is_alive():
            process.terminate()
            process.join(STOP_GRACE_SECONDS)
        if process.is_alive():
            process.kill()
            process.join()
