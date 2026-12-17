"""
Step 2: validate every row of the job's SSSOM file, store the issues on the
ImportJob and, if there are no errors, load it into the registry tables.

The checks are in full_validate_and_load_checks.py (with the parser in
full_validate_and_load_parse.py) and the one-transaction load in
full_validate_and_load_db.py. Validating and loading in one step means the
file is read and checked once.
"""

from __future__ import annotations

import json
import logging
from contextlib import closing
from typing import Any

from azure.core.exceptions import ResourceNotFoundError
from django.conf import settings
from storage.service import StorageService

from importer import db
from importer.steps import queries
from importer.steps.full_validate_and_load_checks import (
    ImportPlan,
    IssueLog,
    LicenseRow,
    SetRecord,
    Vocabulary,
    build_import,
    check_set_uri_not_reserved,
    check_set_version_is_newer,
    match_license,
)
from importer.steps.full_validate_and_load_db import LoadError, load_plan
from importer.steps.full_validate_and_load_parse import decode, parse_sssom
from importer.steps.helpers import ImportFailed, file_overrides

logger = logging.getLogger(__name__)


def full_validate_and_load(params: dict[str, Any]) -> None:
    import_job_id = params["import_job_id"]

    plan = _read_and_check(params, _download(params["file_key"]))
    check_set_uri_not_reserved(plan, params["origin"])
    check_set_version_is_newer(plan, _existing_versions(plan, import_job_id))
    db.run(
        queries.set_import_job_issues_query,
        parameters={
            "import_job_id": import_job_id,
            "issues": json.dumps(plan.issues.as_dicts()),
        },
    )
    if not plan.ok:
        raise ImportFailed(f"SSSOM file failed validation: {plan.summary()}")
    logger.info(
        "SSSOM file of import job %s is valid: %s", import_job_id, plan.summary()
    )

    try:
        with closing(db.connect()) as conn:
            load_plan(
                conn,
                plan,
                import_job_id=import_job_id,
                origin=params["origin"],
                file_key=params["file_key"],
                source=params["source"],
                attempt=params["attempt"],
            )
    except LoadError as e:
        raise ImportFailed(str(e)) from e


def _download(file_key: str) -> bytes:
    """The job's file. The API stores it before the job can be claimed."""
    try:
        return StorageService().get_file(file_key, settings.REGISTRY_SSSOM_CONTAINER)
    except ResourceNotFoundError as e:
        raise ImportFailed("The file to import is missing from storage") from e


def _read_and_check(params: dict[str, Any], data: bytes) -> ImportPlan:
    """Parse, check and normalise all of ``data`` into the rows load_plan inserts."""
    vocab = Vocabulary(
        predicates={r[0] for r in db.get_records(queries.get_predicates_query)},
        justifications={r[0] for r in db.get_records(queries.get_justifications_query)},
        prefixes=dict(db.get_records(queries.get_prefixes_query)),
    )
    max_issues = settings.REGISTRY_IMPORT_MAX_ISSUES

    text, decode_issues = decode(data)
    if text is None:
        log = IssueLog(max_issues)
        for issue in decode_issues:
            log.add(issue)
        return ImportPlan(SetRecord(), [], log)

    parsed = parse_sssom(text)
    parsed.issues[:0] = decode_issues
    file_iri = parsed.metadata.get("license")
    return build_import(
        parsed,
        vocab,
        file_overrides(params),
        # the License id validate_params checked (None if the request had none)
        license_id=params["overrides"].get("license") or None,
        max_issues=max_issues,
        # the set a request adds a version to (validate_params checked it)
        series_set_uri=params.get("series_set_uri"),
        # the License the file's license IRI stands for, compared to the request's
        file_license_id=(
            match_license(str(file_iri), _licenses())
            if file_iri not in (None, "")
            else None
        ),
    )


def _licenses() -> list[LicenseRow]:
    """The Licenses a new import may use: the open allowlist, not retired ones."""
    return [
        LicenseRow(id, iri, tuple(see_also or ()), is_deprecated)
        for id, iri, see_also, is_deprecated in db.get_records(
            queries.get_license_iris_query
        )
    ]


def _existing_versions(plan: ImportPlan, import_job_id: str) -> list[str]:
    """Versions of this file's set_uri from other imports."""
    record = plan.mapping_set
    if not record.set_uri:
        return []
    rows = db.get_records(
        queries.get_set_versions_query,
        parameters={"set_uri": record.set_uri, "import_job_id": import_job_id},
    )
    return [row[0] for row in rows]
