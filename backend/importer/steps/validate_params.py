"""Step 1: check the job's params (the worker has already marked it RUNNING)."""

from __future__ import annotations

import uuid
from typing import Any

from importer import db
from importer.steps import queries
from importer.steps.full_validate_and_load_checks import (
    IssueLog,
    normalise_overrides,
)
from importer.steps.helpers import (
    CARROT_DIRECT_PUBLISH,
    ImportFailed,
    get_license_iri,
    parse_overrides,
)

# What a direct publish must say about the set (the API sets all of these):
# the set identity comes from the request, not the file.
DIRECT_PUBLISH_REQUIRED_OVERRIDES = {
    "mapping_set_id": "set_uri",
    "mapping_set_version": "set_version",
    "mapping_set_title": "title",
    "license": "license",
}


def validate_params(job: dict[str, Any], attempt: int) -> dict[str, Any]:
    """
    Check the params the API stored on the job (helpers.get_job's dict):

        origin      a registry_origin id: CARROT_DIRECT_PUBLISH | SSSOM_UPLOAD,
                    the same as the job's
        overrides   set_uri, set_version, title, description, license (a
                    License id) and status (DRAFT|PUBLISHED). A direct publish
                    needs set_uri, set_version, title and license; for an
                    upload they're optional and override the file, except
                    set_uri, which must match the file's mapping_set_id (or
                    fill it when the file has none).
        source      CARROT_DIRECT_PUBLISH only: the record it came from,
                    {system (the client id), ref, url}
        series_id   optional: the existing mapping set (MappingSetSeries id)
                    to add a version to; the file's mapping_set_id must be its
                    set_uri, or absent

    The file to import is the job's file_key. Returns what the later steps
    use, with ``license_iri`` added when a license was given and
    ``series_set_uri`` when a series_id was.
    """
    conf = job["params"] or {}
    import_job_id = job["id"]
    origin = conf.get("origin") or ""

    errors = []
    origins = sorted(r[0] for r in db.get_records(queries.get_origins_query))
    if origin not in origins:
        errors.append(f"Invalid origin: {origin}. Must be one of {origins}")
    elif origin != job["origin"]:
        errors.append(f"origin {origin} does not match the ImportJob's {job['origin']}")
    if not job["file_key"]:
        errors.append("the ImportJob has no file_key to import")

    overrides = parse_overrides(conf.get("overrides"))
    source = conf.get("source") or {}
    params: dict[str, Any] = {
        "import_job_id": import_job_id,
        "attempt": attempt,
        "origin": origin,
        "file_key": job["file_key"],
        "overrides": overrides,
        "source": {
            "system": str(source.get("system") or ""),
            "ref": str(source.get("ref") or ""),
            "url": str(source.get("url") or ""),
        },
        "license_iri": None,
        "series_id": None,
        "series_set_uri": None,
    }

    series_id = conf.get("series_id")
    if series_id not in (None, ""):
        try:
            params["series_id"] = str(uuid.UUID(str(series_id)))
        except ValueError:
            errors.append(f"Invalid series_id: {series_id}")
        else:
            row = db.get_first(
                queries.get_series_set_uri_query,
                parameters={"series_id": params["series_id"]},
            )
            if row is None:
                errors.append(f"Unknown series_id: {series_id}")
            else:
                params["series_set_uri"] = row[0]

    if origin == CARROT_DIRECT_PUBLISH:
        slots, _ = normalise_overrides(overrides, IssueLog(0))
        for slot, name in DIRECT_PUBLISH_REQUIRED_OVERRIDES.items():
            if not slots.get(slot):
                errors.append(f"CARROT_DIRECT_PUBLISH needs overrides.{name}")
        for key in ("system", "ref"):
            if not params["source"][key]:
                errors.append(f"CARROT_DIRECT_PUBLISH needs source.{key}")

    license_id = overrides.get("license")
    if license_id:
        params["license_iri"] = get_license_iri(str(license_id))
        if params["license_iri"] is None:
            errors.append(f"Unknown license id: {license_id}")

    if errors:
        raise ImportFailed("Parameter validation failed: " + "; ".join(errors))
    return params
