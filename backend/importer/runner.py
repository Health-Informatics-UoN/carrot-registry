"""
Run one claimed import job: the steps the Airflow DAG ran, in the same order.

1. validate_params: check the params the API stored on the job;
2. full_validate_and_load: validate every row of the file, store the issues on
   the job, then load it into the registry tables in one transaction (which
   undoes an earlier attempt's load, so a retry is safe);
3. finalize: publish the set (unless a DRAFT was asked for), job SUCCEEDED.

ImportFailed (a bad file or request) fails the job at once, with its message.
Any other error is retried, up to REGISTRY_IMPORT_MAX_ATTEMPTS claims, then
fails the job with a generic message: its own text stays in the log.

The worker runs each job in a child process of its own (child_main), so a
crash or a memory spike ends only that job.
"""

from __future__ import annotations

import logging
import os
import signal

from django.conf import settings

logger = logging.getLogger(__name__)


def run_import(import_job_id: str, attempt: int) -> None:
    """Run the job's steps, then record how it ended."""
    from importer.steps.finalize import finalize
    from importer.steps.full_validate_and_load import full_validate_and_load
    from importer.steps.helpers import ImportFailed, get_job
    from importer.steps.on_failure import fail_job
    from importer.steps.validate_params import validate_params

    logger.info("Import job %s: attempt %s started", import_job_id, attempt)
    try:
        params = validate_params(get_job(import_job_id), attempt)
        full_validate_and_load(params)
        finalize(params)
    except ImportFailed as e:
        fail_job(import_job_id, attempt, str(e))
    except Exception:
        logger.exception("Import job %s: attempt %s failed", import_job_id, attempt)
        settle(import_job_id, attempt)
    else:
        logger.info("Import job %s: attempt %s finished", import_job_id, attempt)


def settle(import_job_id: str, attempt: int) -> None:
    """
    An attempt that ended without finishing the job (an error, a crash, or a
    lease that ran out): retry it later, or fail it once it has had all its
    attempts. Does nothing if the attempt no longer holds the job.
    """
    from importer import queue
    from importer.steps.on_failure import INTERNAL_ERROR_MESSAGE, fail_job

    if attempt < settings.REGISTRY_IMPORT_MAX_ATTEMPTS:
        if queue.retry_later(import_job_id, attempt):
            logger.info(
                "Import job %s: will retry after attempt %s", import_job_id, attempt
            )
    else:
        fail_job(import_job_id, attempt, INTERNAL_ERROR_MESSAGE)


def child_main(import_job_id: str, attempt: int, db_name: str) -> None:
    """
    A job's child process (started with "spawn", so nothing is inherited from
    the worker but its arguments). ``db_name`` is the worker's database, which
    differs from the settings' under tests.
    """
    # The worker decides when a child stops: Ctrl-C in a terminal reaches the
    # whole process group.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from django.db import connections

    connections["default"].settings_dict["NAME"] = db_name
    run_import(import_job_id, attempt)
