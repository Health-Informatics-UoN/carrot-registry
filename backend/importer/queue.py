"""
The import queue is the registry_importjob table: a PENDING job is waiting
for the worker (manage.py run_import_worker, phase 2).

The API wakes the worker with NOTIFY on IMPORT_CHANNEL once a job's file is
stored, so the import starts within about a second; the worker also polls, in
case it missed a notification.
"""

from django.db import connection

IMPORT_CHANNEL = "cr_import"


def notify_worker(job_id) -> None:
    """
    Tell the worker a job is ready. Call once the job row is committed and its
    file stored: inside a transaction, Postgres sends it on commit.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_notify(%s, %s)", [IMPORT_CHANNEL, str(job_id)])
