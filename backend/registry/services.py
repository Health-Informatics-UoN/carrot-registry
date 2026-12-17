import hashlib
import logging
import uuid
from typing import Any

from accounts.models import Account, Publisher
from accounts.principals import ServiceClient, acting_publisher
from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.db.models import F, QuerySet
from django.db.models.functions import Now
from django.utils import timezone
from importer.queue import notify_worker
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from storage.service import StorageService

from registry.import_helpers import (
    IMPORT_NOT_STARTED,
    add_in_flight_conflict,
    earlier_upload_with_key,
    fail_unstarted_job,
    is_same_upload,
    lock_set_identity,
)
from registry.models import (
    CARROT_MAPPING_SET_NAMESPACE,
    ImportJob,
    ImportJobStatus,
    MappingSet,
    MappingSetSeries,
    Origin,
    Status,
)
from registry.validation import (
    ValidationReport,
    apply_set_title,
    check_set_identity,
    in_flight_import,
    megabytes,
    validate_upload,
)
from registry.versions import (
    NotSemVer,
    ReleaseType,
    bump,
    latest_semver,
)

logger = logging.getLogger(__name__)

SSSOM_CONTENT_TYPE = "text/tab-separated-values"


class PublishConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "conflict"


class WorkerUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = IMPORT_NOT_STARTED
    default_code = "worker_unavailable"


class UploadRejected(Exception):
    """An uploaded file was refused; ``report`` says why."""

    def __init__(self, report: ValidationReport, status_code: int):
        super().__init__("SSSOM upload rejected")
        self.report = report
        self.status_code = status_code


def import_file_key(job_id) -> str:
    return f"imports/{job_id}/original.sssom.tsv"


def _store_and_start(job: ImportJob, data: bytes) -> None:
    """
    Store a committed job's file, make the job available to the worker and
    wake it. If the file can't be stored, mark the job FAILED and raise
    WorkerUnavailable (503).

    Run after commit, so no transaction is held open across the network, and
    so the worker never sees a job whose file isn't there yet.
    """
    try:
        StorageService().upload_file(
            job.file_key, settings.REGISTRY_SSSOM_CONTAINER, data, SSSOM_CONTENT_TYPE
        )
    except Exception as e:
        logger.exception("Failed to store the SSSOM file of import job %s", job.id)
        fail_unstarted_job(job)
        raise WorkerUnavailable() from e
    # Only now may the worker claim it: it never sees a job without its file.
    ImportJob.objects.filter(pk=job.pk, status=ImportJobStatus.PENDING).update(
        available_at=Now()
    )
    notify_worker(job.id)


# ---------------------------------------------------------------------------
# Publishing from another system (the integration endpoints)
#
# Mapper publishes a scan report through its Keycloak service account: it
# builds the SSSOM file, and CR derives the version, checks it can be taken,
# stores the file and queues the import. The set_uri is the Carrot set id of
# the scan report (source_ref, its uuid), and the Mapper user is recorded as
# an EXTERNAL Publisher.
# ---------------------------------------------------------------------------


def source_set_uri(source_ref) -> str:
    return f"{CARROT_MAPPING_SET_NAMESPACE}{source_ref}"


def _source_series(client: ServiceClient, source_ref) -> MappingSetSeries | None:
    """
    The mapping set published from ``source_ref``, if any. Raises
    PublishConflict if another system, or an upload, already has its set_uri.
    """
    series = MappingSetSeries.objects.filter(set_uri=source_set_uri(source_ref)).first()
    if series is not None and (
        series.source_system != client.client_id or series.source_ref != str(source_ref)
    ):
        raise PublishConflict(
            {
                "detail": "This mapping set's identifier is already used by a "
                "mapping set that was not published from this record."
            }
        )
    return series


def latest_set_version(set_uri: str) -> str | None:
    """
    The highest version of a mapping set, any status (a withdrawn or draft
    version still holds its number). Raises PublishConflict if a version isn't
    SemVer, as the next one can't be derived.
    """
    versions = MappingSet.objects.filter(series__set_uri=set_uri).values_list(
        "set_version", flat=True
    )
    try:
        return latest_semver(versions)
    except NotSemVer as e:
        logger.exception(
            "Non-SemVer mapping set version encountered while deriving next version."
        )
        raise PublishConflict(
            {
                "detail": "This mapping set has a non-SemVer version, so the next version can't be derived."
            }
        ) from e


def _publish_jobs(client: ServiceClient, source_ref) -> QuerySet[ImportJob]:
    return ImportJob.objects.filter(
        origin_id=Origin.CARROT_DIRECT_PUBLISH,
        params__source__system=client.client_id,
        params__source__ref=str(source_ref),
    )


def in_flight_publish_job(client: ServiceClient, source_ref) -> ImportJob | None:
    """The record's PENDING or RUNNING publish, if any (at most one)."""
    return (
        _publish_jobs(client, source_ref)
        .filter(status__in=[ImportJobStatus.PENDING, ImportJobStatus.RUNNING])
        .first()
    )


def latest_publish_job(client: ServiceClient, source_ref) -> ImportJob | None:
    """The in-flight publish, else the one that finished most recently."""
    return in_flight_publish_job(client, source_ref) or (
        _publish_jobs(client, source_ref)
        .order_by(F("finished_at").desc(nulls_last=True))
        .first()
    )


def next_versions(client: ServiceClient, source_ref) -> dict[str, Any]:
    """
    The set's series id (None before the first publish), its latest version,
    the version each release type would publish, and its latest publish job.
    """
    series = _source_series(client, source_ref)
    latest = latest_set_version(source_set_uri(source_ref))
    return {
        "series_id": series.id if series else None,
        "latest_version": latest,
        "next_versions": {
            release_type: bump(latest, release_type)
            for release_type in ReleaseType.values
        },
        "latest_job": latest_publish_job(client, source_ref),
    }


def read_integration_file(upload: UploadedFile) -> bytes:
    """The file another system sent, or ValidationError (400)."""
    limit = settings.REGISTRY_INTEGRATION_UPLOAD_MAX_BYTES
    if upload.size > limit:
        raise ValidationError(
            {
                "file": [
                    f"The file is {megabytes(upload.size)}; the limit is {megabytes(limit)}."
                ]
            }
        )
    data = upload.read()
    if not data.strip():
        raise ValidationError({"file": ["The file is empty."]})
    return data


def submit_direct_publish(
    client: ServiceClient, upload: UploadedFile, metadata: dict[str, Any]
) -> tuple[ImportJob, bool]:
    """
    Queue a file another system built (a Mapper scan report's mappings) for
    import as the next version of its record's mapping set.

    The version is the next SemVer of ``metadata["release_type"]`` after the
    set's highest version (1.0.0 for the first publish). The set's title and
    description, the license and status, and the set_uri and version, are
    passed to the import as overrides of the file's own metadata.

    Returns ``(job, created)``; ``created`` is False when an identical publish
    (the same file and overrides) is already in flight, and that job is
    returned instead.

    Raises ValidationError (400) for a bad request, PublishConflict (409) if
    the set_uri belongs to another set, an existing version isn't SemVer, the
    version exists or a different publish of the record is in flight, and
    WorkerUnavailable (503) if the file can't be stored (the job is then
    marked FAILED).
    """
    source_ref = metadata["source_ref"]
    set_uri = source_set_uri(source_ref)
    data = read_integration_file(upload)
    sha256 = hashlib.sha256(data).hexdigest()
    publisher_info = metadata["publisher"]

    with transaction.atomic():
        # Serialises concurrent publishes of the same set, so two requests
        # can't both pass the checks below.
        lock_set_identity(set_uri)

        # The set's owner decides who may add versions to it (the import
        # checks this again when it loads the file). Checked before deriving
        # the version: another publisher's set may use non-SemVer versions,
        # which would otherwise mask this conflict.
        series = _source_series(client, source_ref)

        # A blank title or description keeps the set's first version's.
        title = metadata.get("title", "")
        description = metadata.get("description", "")
        first = (
            MappingSet.objects.filter(series=series)
            .order_by("created_at")
            .values("title", "description")
            .first()
            if series is not None
            else None
        )
        if first is not None:
            title, description = first["title"], first["description"]
        elif not title:
            raise ValidationError(
                {"title": ["A title is required for the first publish."]}
            )

        set_version = bump(latest_set_version(set_uri), metadata["release_type"])
        overrides = {
            "set_uri": set_uri,
            "set_version": set_version,
            "title": title,
            "description": description,
            "license": metadata["license"].pk,
            "status": metadata["status"],
        }
        if MappingSet.objects.filter(
            series__set_uri=set_uri, set_version=set_version
        ).exists():
            raise PublishConflict(
                {
                    "detail": f"Version '{set_version}' of this mapping set "
                    "already exists. Publish a new version instead."
                }
            )

        # One publish per record at a time: the next version is derived from
        # the loaded ones, so a second publish would get the same number.
        in_flight = in_flight_publish_job(client, source_ref)
        if in_flight:
            if (
                in_flight.params.get("overrides") == overrides
                and in_flight.params.get("sha256") == sha256
            ):
                return in_flight, False
            in_flight_version = in_flight.params.get("overrides", {}).get("set_version")
            raise PublishConflict(
                {
                    "detail": f"Version '{in_flight_version}' of this mapping set "
                    "is already being published. Try again once it has finished.",
                    "import_job_id": str(in_flight.id),
                }
            )

        publisher = Publisher.external(
            client.client_id,
            publisher_info["username"],
            display_name=publisher_info.get("display_name", ""),
            orcid=publisher_info.get("orcid", ""),
        )
        job_id = uuid.uuid4()
        # The serializer only lets a publish through once the user has
        # accepted the terms in the other system.
        job = ImportJob.objects.create(
            id=job_id,
            submitted_by=publisher,
            origin_id=Origin.CARROT_DIRECT_PUBLISH,
            file_key=import_file_key(job_id),
            params={
                "origin": Origin.CARROT_DIRECT_PUBLISH,
                "file_key": import_file_key(job_id),
                "sha256": sha256,
                "overrides": overrides,
                # The import records these on the series and the version.
                "source": {
                    "system": client.client_id,
                    "ref": str(source_ref),
                    "url": metadata.get("source_url", ""),
                },
            },
            terms_version=metadata["terms_version"],
            terms_accepted_at=timezone.now(),
        )

    _store_and_start(job, data)
    logger.info(
        "%s published job %s for %s, version %s",
        client.client_id,
        job.id,
        set_uri,
        set_version,
    )
    return job, True


# ---------------------------------------------------------------------------
# Version lifecycle
# ---------------------------------------------------------------------------


def _lock_finished_mapping_set(mapping_set_id) -> MappingSet:
    """
    Lock a set whose import has finished, for a status change. Call in a
    transaction.

    The import writes the set's status while the job runs, so a set is only
    ours to change once the job has SUCCEEDED. The import updates the set and
    the job in one transaction when it finishes, so the job is read after
    taking the lock, to see the result of an import that held it.
    """
    mapping_set = MappingSet.objects.select_for_update().get(pk=mapping_set_id)
    if mapping_set.import_job_id:
        job_status = (
            ImportJob.objects.filter(pk=mapping_set.import_job_id)
            .values_list("status", flat=True)
            .first()
        )
        if job_status != ImportJobStatus.SUCCEEDED:
            raise PublishConflict(
                {"detail": "This mapping set's import has not finished."}
            )
    return mapping_set


def publish_mapping_set(mapping_set_id, actor: Publisher) -> None:
    """DRAFT -> PUBLISHED. Raises PublishConflict (409) from any other state."""
    with transaction.atomic():
        mapping_set = _lock_finished_mapping_set(mapping_set_id)
        if mapping_set.status_id != Status.DRAFT:
            raise PublishConflict(
                {"detail": "Only a draft mapping set can be published."}
            )
        mapping_set.status_id = Status.PUBLISHED
        mapping_set.published_at = timezone.now()
        mapping_set.save(update_fields=["status", "published_at"])
    logger.info("Publisher %s published mapping set %s", actor.pk, mapping_set_id)


def withdraw_mapping_set(mapping_set_id, actor: Publisher, reason: str) -> None:
    """
    PUBLISHED -> WITHDRAWN. The set stays resolvable by id but leaves search.
    Raises PublishConflict (409) from any other state.
    """
    with transaction.atomic():
        mapping_set = _lock_finished_mapping_set(mapping_set_id)
        if mapping_set.status_id != Status.PUBLISHED:
            raise PublishConflict(
                {"detail": "Only a published mapping set can be withdrawn."}
            )
        mapping_set.status_id = Status.WITHDRAWN
        mapping_set.withdrawn_at = timezone.now()
        mapping_set.withdrawn_by = actor
        mapping_set.withdrawal_reason = reason
        mapping_set.save(
            update_fields=[
                "status",
                "withdrawn_at",
                "withdrawn_by",
                "withdrawal_reason",
            ]
        )
    logger.info("Publisher %s withdrew mapping set %s", actor.pk, mapping_set_id)


# ---------------------------------------------------------------------------
# SSSOM uploads (people)
# ---------------------------------------------------------------------------


def dry_run_upload(upload: UploadedFile, account: Account) -> ValidationReport:
    """Every check POST imports/ makes, without storing or starting anything."""
    report = validate_upload(upload)
    if report.has_content_errors:
        return report
    apply_set_title(report)
    if report.has_content_errors:
        return report
    in_flight = in_flight_import(report.set_uri, report.set_version)
    if in_flight is None:
        check_set_identity(report, account)
    elif (
        in_flight.submitted_by_id == acting_publisher(account).pk
        and in_flight.params.get("sha256") == report.sha256
    ):
        report.warning(
            "import_in_progress",
            f"This file is already being imported (job {in_flight.id})",
        )
    else:
        add_in_flight_conflict(report, in_flight)
    return report


def submit_upload(
    upload: UploadedFile,
    account: Account,
    requested_status: str,
    terms_version: str,
    idempotency_key: str = "",
) -> tuple[ImportJob, ValidationReport, bool]:
    """
    Quick-validate an SSSOM file, store it and queue its import.

    Returns ``(job, report, created)``; ``created`` is False when this is a
    repeat of an import already under way, whose job is returned instead.

    ``terms_version`` is the Registry Terms version the uploader accepted
    (checked by RegistryUploadSerializer); it is recorded on the job.

    Raises UploadRejected (400 for a bad file, 409 when the set version can't
    be taken) and WorkerUnavailable (503) if the file can't be stored (the job
    is then marked FAILED).
    """
    report = validate_upload(upload)
    if not report.valid and not (idempotency_key and report.sha256):
        raise UploadRejected(report, status.HTTP_400_BAD_REQUEST)

    publisher = acting_publisher(account)
    job_id = uuid.uuid4()
    file_key = import_file_key(job_id)
    # The status, and a later version's set title and description (added below,
    # once the set is locked): the import takes everything else from the file,
    # the License included.
    overrides: dict[str, Any] = {"status": requested_status}

    with transaction.atomic():
        if idempotency_key and report.sha256:
            # Under a lock, so two requests with one key can't both pass.
            lock_set_identity(f"idempotency:{publisher.pk}:{idempotency_key}")
            earlier = earlier_upload_with_key(publisher, idempotency_key)
            if earlier is not None:
                if earlier.params.get("sha256") == report.sha256:
                    return earlier, report, False
                report.error(
                    "idempotency_key_reused",
                    "This Idempotency-Key was already used for a different file",
                )
                raise UploadRejected(report, status.HTTP_409_CONFLICT)
        if not report.valid:
            raise UploadRejected(report, status.HTTP_400_BAD_REQUEST)

        lock_set_identity(report.set_uri)
        in_flight = in_flight_import(report.set_uri, report.set_version)
        if in_flight is not None:
            if is_same_upload(in_flight, report, publisher, requested_status):
                return in_flight, report, False
            add_in_flight_conflict(report, in_flight)
            raise UploadRejected(report, status.HTTP_409_CONFLICT)
        apply_set_title(report)
        check_set_identity(report, account)
        if not report.valid:
            raise UploadRejected(
                report,
                status.HTTP_400_BAD_REQUEST
                if report.has_content_errors
                else status.HTTP_409_CONFLICT,
            )
        if report.title_from_set:
            # As direct publish: the import uses these in place of the file's.
            overrides["title"] = report.title
            overrides["description"] = report.description
        job = ImportJob.objects.create(
            id=job_id,
            submitted_by=publisher,
            origin_id=Origin.SSSOM_UPLOAD,
            file_key=file_key,
            params={
                "origin": Origin.SSSOM_UPLOAD,
                "file_key": file_key,
                "overrides": overrides,
                "sha256": report.sha256,
                "set_uri": report.set_uri,
                "set_version": report.set_version,
                "idempotency_key": idempotency_key,
            },
            terms_version=terms_version,
            terms_accepted_at=timezone.now(),
        )

    _store_and_start(job, report.data)
    logger.info("Account %s submitted SSSOM import job %s", account.pk, job.id)
    return job, report, True
