"""
Small helpers shared by the import steps: constants, the permanent-failure
exception, and reading the ImportJob and run settings.
"""

from __future__ import annotations

from typing import Any

from importer import db
from importer.steps import queries

# The ids seeded in registry_origin, which validate_params checks against.
CARROT_DIRECT_PUBLISH = "CARROT_DIRECT_PUBLISH"
SSSOM_UPLOAD = "SSSOM_UPLOAD"


class ImportFailed(Exception):
    """
    The import can't succeed, and retrying won't change that (a bad file or
    request). The message is written for the submitter: it becomes the job's
    error_message. Any other exception is retried, and its text stays in the
    log, as it may hold connection details or SQL.
    """


def get_job(import_job_id: str) -> dict[str, Any]:
    row = db.get_first(
        queries.get_import_job_query, parameters={"import_job_id": import_job_id}
    )
    if not row:
        raise ImportFailed(f"ImportJob {import_job_id} does not exist")
    return dict(
        zip(
            (
                "id",
                "status",
                "origin",
                "file_key",
                "submitted_by_id",
                "params",
                "attempts",
            ),
            row,
        )
    )


def parse_overrides(value: Any) -> dict[str, Any]:
    """The job's overrides, as a dict."""
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise ImportFailed("overrides must be an object")
    return value


def get_license_iri(license_id: str) -> str | None:
    """The license_iri of a registry_license row, None if there is no such id."""
    row = db.get_first(
        queries.get_license_iri_query, parameters={"license_id": license_id}
    )
    return row[0] if row else None


def file_overrides(params: dict[str, Any]) -> dict[str, Any]:
    """
    The overrides as SSSOM metadata: the request names the license by its
    License id, which the file needs as an IRI (validate_params looked it up).
    """
    overrides = dict(params["overrides"])
    if params.get("license_iri"):
        overrides["license"] = params["license_iri"]
    return overrides
