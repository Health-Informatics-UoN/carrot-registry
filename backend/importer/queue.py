"""
The import queue is the registry_importjob table. A PENDING job is waiting for
the worker (manage.py run_import_worker) once its available_at has passed: the
API sets it when the job's file is stored, then wakes the worker with NOTIFY on
IMPORT_CHANNEL, so the import starts within about a second. The worker also
polls, in case it missed a notification.

A claimed job is RUNNING with a lease (locked_until) its worker keeps renewing.
Each claim counts an attempt (ImportJob.attempts), and every later write names
it, so an attempt whose lease ran out can't change the job once it has been
claimed again.
"""

from __future__ import annotations

from django.conf import settings
from django.db import connection
from registry.import_helpers import IMPORT_NOT_STARTED

from importer import db

IMPORT_CHANNEL = "cr_import"


def notify_worker(job_id) -> None:
    """
    Tell the worker a job is ready. Call once the job row is committed and its
    file stored: inside a transaction, Postgres sends it on commit.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_notify(%s, %s)", [IMPORT_CHANNEL, str(job_id)])


# Oldest first. SKIP LOCKED: two workers claiming at once take different jobs.
_CLAIM = """
    UPDATE registry_importjob
    SET status = 'RUNNING',
        attempts = attempts + 1,
        locked_until = NOW() + make_interval(secs => %(lease)s),
        started_at = COALESCE(started_at, NOW()),
        finished_at = NULL,
        error_message = ''
    WHERE id = (
        SELECT id FROM registry_importjob
        WHERE status = 'PENDING' AND available_at <= NOW()
        ORDER BY available_at, created_at
        LIMIT 1
        FOR UPDATE SKIP LOCKED
    )
    RETURNING id::text, attempts
"""

_RENEW = """
    UPDATE registry_importjob
    SET locked_until = NOW() + make_interval(secs => %(lease)s)
    WHERE id = %(import_job_id)s AND status = 'RUNNING' AND attempts = %(attempt)s
    RETURNING id
"""

_RETRY_LATER = """
    UPDATE registry_importjob
    SET status = 'PENDING',
        locked_until = NULL,
        available_at = NOW() + make_interval(secs => %(delay)s)
    WHERE id = %(import_job_id)s AND status = 'RUNNING' AND attempts = %(attempt)s
    RETURNING id
"""

# A job given back on shutdown doesn't use up an attempt, and can start at once.
_RELEASE = """
    UPDATE registry_importjob
    SET status = 'PENDING',
        attempts = attempts - 1,
        locked_until = NULL,
        available_at = NOW()
    WHERE id = %(import_job_id)s AND status = 'RUNNING' AND attempts = %(attempt)s
    RETURNING id
"""

_EXPIRED = """
    SELECT id::text, attempts FROM registry_importjob
    WHERE status = 'RUNNING' AND locked_until < NOW()
"""

# Jobs whose file was never stored (the API died in between): they can't run.
_FAIL_NEVER_AVAILABLE = """
    UPDATE registry_importjob
    SET status = 'FAILED', error_message = %(message)s, finished_at = NOW()
    WHERE status = 'PENDING' AND available_at IS NULL
        AND created_at < NOW() - make_interval(secs => %(stale)s)
    RETURNING id::text
"""


def claim() -> tuple[str, int] | None:
    """Claim the next available job: (job id, attempt), or None."""
    rows = db.execute(_CLAIM, {"lease": settings.REGISTRY_IMPORT_LEASE_SECONDS})
    return (rows[0][0], rows[0][1]) if rows else None


def renew(import_job_id: str, attempt: int) -> bool:
    """Extend the lease. False if this attempt no longer holds the job."""
    return bool(
        db.execute(
            _RENEW,
            {
                "import_job_id": import_job_id,
                "attempt": attempt,
                "lease": settings.REGISTRY_IMPORT_LEASE_SECONDS,
            },
        )
    )


def retry_later(import_job_id: str, attempt: int) -> bool:
    """Put the job back in the queue, after REGISTRY_IMPORT_RETRY_DELAY_SECONDS."""
    return bool(
        db.execute(
            _RETRY_LATER,
            {
                "import_job_id": import_job_id,
                "attempt": attempt,
                "delay": settings.REGISTRY_IMPORT_RETRY_DELAY_SECONDS,
            },
        )
    )


def release(import_job_id: str, attempt: int) -> bool:
    """Give the job back unfinished (the worker is stopping), to start again."""
    return bool(
        db.execute(_RELEASE, {"import_job_id": import_job_id, "attempt": attempt})
    )


def expired() -> list[tuple[str, int]]:
    """Running jobs whose lease ran out: (job id, attempt)."""
    return [(row[0], row[1]) for row in db.get_records(_EXPIRED)]


def fail_never_available() -> list[str]:
    """Fail the jobs whose file was never stored. Returns their ids."""
    rows = db.execute(
        _FAIL_NEVER_AVAILABLE,
        {
            "message": IMPORT_NOT_STARTED,
            "stale": settings.REGISTRY_IMPORT_STALE_PENDING_SECONDS,
        },
    )
    return [row[0] for row in rows]
