"""Step 3: publish the set (unless a DRAFT was asked for), mark the job SUCCEEDED."""

from __future__ import annotations

import logging
from contextlib import closing
from typing import Any

from importer import db
from importer.steps import queries
from importer.steps.full_validate_and_load_checks import (
    PUBLISHED,
    IssueLog,
    normalise_overrides,
)
from importer.steps.helpers import ImportFailed

logger = logging.getLogger(__name__)


def finalize(params: dict[str, Any]) -> None:
    """
    Set the loaded set's final status and mark the job SUCCEEDED, in one
    transaction, so a finished set is never removed by a later failure. Does
    nothing if this attempt no longer holds the job.
    """
    import_job_id = params["import_job_id"]
    _, status = normalise_overrides(params["overrides"], IssueLog(0))
    with closing(db.connect()) as conn:
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    queries.mark_import_job_succeeded_query,
                    {"import_job_id": import_job_id, "attempt": params["attempt"]},
                )
                if cursor.fetchone() is None:
                    conn.rollback()
                    logger.warning(
                        "Import job %s is no longer held by attempt %s; not finalizing",
                        import_job_id,
                        params["attempt"],
                    )
                    return
                cursor.execute(
                    queries.publish_mapping_set_query,
                    {"status": status, "import_job_id": import_job_id},
                )
                row = cursor.fetchone()
                if not row:
                    raise ImportFailed(
                        f"No mapping set was loaded for ImportJob {import_job_id}"
                    )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    mapping_set_id, _series_id, title = row
    done = "published" if status == PUBLISHED else "saved as a draft"
    logger.info(
        "Import job %s %s '%s' (mapping set %s)",
        import_job_id,
        done,
        title,
        mapping_set_id,
    )
