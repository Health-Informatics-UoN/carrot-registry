"""
A failed import: mark the ImportJob FAILED, say why, and remove any mapping
set the job had loaded but not finished.
"""

from __future__ import annotations

import logging
from contextlib import closing

from importer import db
from importer.steps import queries

logger = logging.getLogger(__name__)

# ImportJob.error_message is shown to the submitter by the API.
INTERNAL_ERROR_MESSAGE = (
    "The import failed because of an internal error. Please try again, and "
    "contact an administrator if it keeps failing."
)


def fail_job(import_job_id: str, attempt: int, message: str) -> bool:
    """
    Mark the job FAILED with ``message``, if ``attempt`` still holds it.
    Returns whether it did.

    The load commits before finalize runs, so a job can fail with its set still
    in the tables. That set was never finished: it is deleted, in the same
    transaction, so it doesn't hold the set_version and the import can be
    submitted again. So is its series if this leaves it with no versions, so it
    doesn't keep owning the set_uri. finalize marks a job SUCCEEDED in the
    transaction that sets the final status, so a finished set is never removed.
    """
    with closing(db.connect()) as conn:
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    queries.mark_import_job_failed_query,
                    {
                        "import_job_id": import_job_id,
                        "attempt": attempt,
                        "error_message": message,
                    },
                )
                updated = cursor.fetchone() is not None
                if updated:
                    params = {"import_job_id": import_job_id}
                    cursor.execute(queries.delete_job_mappings_query, params)
                    cursor.execute(queries.delete_failed_job_mapping_sets_query, params)
                    for series_id, set_uri in cursor.fetchall():
                        cursor.execute(queries.lock_set_uri_query, {"set_uri": set_uri})
                        cursor.execute(
                            queries.delete_empty_series_query, {"series_id": series_id}
                        )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    if updated:
        logger.info("Import job %s failed: %s", import_job_id, message)
    return updated
