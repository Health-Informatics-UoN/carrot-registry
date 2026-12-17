"""
The integration endpoints Mapper publishes scan reports through, with its
Keycloak service account (replacing Mapper's ScanReportRegistryPublishView
tests, carrot-mapper@245a4369 test_registry_publish.py).
"""

import hashlib
import json
import uuid
from unittest.mock import patch

from accounts.models import Publisher, PublisherKind
from accounts.principals import ServiceClient
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from registry.models import (
    CARROT_MAPPING_SET_NAMESPACE,
    REGISTRY_TERMS_VERSION,
    ImportJob,
    ImportJobStatus,
    License,
    MappingSet,
    MappingSetSeries,
    Origin,
    Status,
)
from rest_framework.test import APIClient

from tests.registry.registry_test_helper import make_account, series_id_for

BASE = "/api/v2/registry/integrations/"
SSSOM = b"#mapping_set_id: x\nsubject_id\tpredicate_id\tobject_id\n"
MAPPER = "mapper-central"


def mapper_client(client_id=MAPPER, roles=("publish-on-behalf",)):
    return ServiceClient(client_id, roles)


class IntegrationTestBase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.mapper = mapper_client()
        self.client.force_authenticate(self.mapper)
        self.source_ref = uuid.uuid4()
        self.set_uri = f"{CARROT_MAPPING_SET_NAMESPACE}{self.source_ref}"

        storage = patch("registry.services.StorageService")
        notify = patch("registry.services.notify_worker")
        self.storage = storage.start().return_value
        self.notify = notify.start()
        self.addCleanup(storage.stop)
        self.addCleanup(notify.stop)

    def body(self, content=SSSOM, **overrides):
        body = {
            "file": SimpleUploadedFile("set.sssom.tsv", content),
            "source_ref": str(self.source_ref),
            "source_url": "https://mapper.example.org/scanreports/7/",
            "publisher": json.dumps(
                {
                    "username": "frodo_baggins",
                    "display_name": "Frodo Baggins",
                    "orcid": "0000-0002-1825-0097",
                }
            ),
            "title": "Gender mappings",
            "release_type": "minor",
            "license": "CC0-1.0",
            "description": "Mappings from the test scan report.",
            "accept_terms": "true",
            "terms_version": REGISTRY_TERMS_VERSION,
        }
        body.update(overrides)
        return {k: v for k, v in body.items() if v is not None}

    def publish(self, content=SSSOM, **overrides):
        return self.client.post(
            f"{BASE}imports/", self.body(content, **overrides), format="multipart"
        )

    def series(self, source_system=MAPPER, source_ref=None):
        return MappingSetSeries.objects.create(
            id=series_id_for(self.set_uri),
            set_uri=self.set_uri,
            publisher=Publisher.external(source_system, "frodo_baggins"),
            source_system=source_system,
            source_ref=str(source_ref or self.source_ref),
        )

    def add_version(self, version, status=Status.PUBLISHED, **kwargs):
        series = (
            MappingSetSeries.objects.filter(set_uri=self.set_uri).first()
            or self.series()
        )
        return MappingSet.objects.create(
            series=series,
            set_version=version,
            title="First title",
            description="First description",
            origin_id=Origin.CARROT_DIRECT_PUBLISH,
            status_id=status,
            publisher=series.publisher,
            **kwargs,
        )


class TestIntegrationAccess(IntegrationTestBase):
    def test_needs_a_service_account_with_publish_on_behalf(self):
        url = f"{BASE}series/?source_ref={self.source_ref}"
        for user, expected in (
            (None, 401),
            (make_account("frodo"), 403),
            (make_account("admin", admin=True), 403),
            (mapper_client(roles=()), 403),
            (mapper_client(), 200),
        ):
            with self.subTest(user=user):
                self.client.force_authenticate(user)
                self.assertEqual(self.client.get(url).status_code, expected)


class TestIntegrationPublish(IntegrationTestBase):
    def test_publish_creates_job_stores_file_and_wakes_the_worker(self):
        r = self.publish()

        self.assertEqual(r.status_code, 202, r.data)
        job = ImportJob.objects.get(pk=r.data["import_job_id"])
        self.assertEqual(r.data["status"], ImportJobStatus.PENDING)
        self.assertEqual(r.data["set_uri"], self.set_uri)
        self.assertEqual(r.data["set_version"], "1.0.0")
        self.assertEqual(job.origin_id, Origin.CARROT_DIRECT_PUBLISH)
        self.assertEqual(job.terms_version, REGISTRY_TERMS_VERSION)
        self.assertIsNotNone(job.terms_accepted_at)
        self.assertEqual(job.file_key, f"imports/{job.id}/original.sssom.tsv")

        publisher = job.submitted_by
        self.assertEqual(publisher.kind, PublisherKind.EXTERNAL)
        self.assertEqual(publisher.source_system, MAPPER)
        self.assertEqual(publisher.external_username, "frodo_baggins")
        self.assertEqual(publisher.display_name, "Frodo Baggins")
        self.assertEqual(publisher.orcid, "0000-0002-1825-0097")

        self.assertEqual(
            job.params["overrides"],
            {
                "set_uri": self.set_uri,
                "set_version": "1.0.0",
                "title": "Gender mappings",
                "description": "Mappings from the test scan report.",
                "license": "CC0-1.0",
                "status": Status.PUBLISHED,
            },
        )
        self.assertEqual(
            job.params["source"],
            {
                "system": MAPPER,
                "ref": str(self.source_ref),
                "url": "https://mapper.example.org/scanreports/7/",
            },
        )
        self.assertEqual(job.params["sha256"], hashlib.sha256(SSSOM).hexdigest())
        self.storage.upload_file.assert_called_once_with(
            job.file_key, "registry-sssom", SSSOM, "text/tab-separated-values"
        )
        self.notify.assert_called_once_with(job.id)

    def test_publishing_again_updates_the_users_name_but_keeps_one_publisher(self):
        self.publish(status=Status.DRAFT)
        ImportJob.objects.update(status=ImportJobStatus.SUCCEEDED)
        self.publish(
            publisher=json.dumps({"username": "frodo_baggins", "display_name": "F"})
        )
        publisher = Publisher.objects.get(external_username="frodo_baggins")
        self.assertEqual(publisher.display_name, "F")
        self.assertEqual(publisher.orcid, "0000-0002-1825-0097")

    def test_same_username_of_another_mapper_is_another_publisher(self):
        self.publish()
        self.client.force_authenticate(mapper_client("mapper-local"))
        self.source_ref = uuid.uuid4()
        self.assertEqual(self.publish().status_code, 202)
        self.assertEqual(
            Publisher.objects.filter(external_username="frodo_baggins").count(), 2
        )

    def test_draft_can_be_requested(self):
        r = self.publish(status=Status.DRAFT)
        self.assertEqual(r.status_code, 202)
        job = ImportJob.objects.get()
        self.assertEqual(job.params["overrides"]["status"], Status.DRAFT)

    def test_rejected_without_accepting_terms(self):
        for overrides in ({"accept_terms": "false"}, {"accept_terms": None}):
            with self.subTest(overrides=overrides):
                r = self.publish(**overrides)
                self.assertEqual(r.status_code, 400)
                self.assertIn("accept_terms", r.data)
        self.assertFalse(ImportJob.objects.exists())

    def test_rejected_with_missing_or_stale_terms_version(self):
        for version in (None, "2020-01-old"):
            with self.subTest(version=version):
                r = self.publish(terms_version=version)
                self.assertEqual(r.status_code, 400)
                self.assertIn("terms_version", r.data)

    def test_rejected_with_unknown_or_deprecated_license(self):
        License.objects.filter(pk="PDDL-1.0").update(is_deprecated=True)
        for license_id in ("not-a-license", "PDDL-1.0"):
            with self.subTest(license=license_id):
                r = self.publish(license=license_id)
                self.assertEqual(r.status_code, 400)
                self.assertIn("license", r.data)
        self.assertFalse(ImportJob.objects.exists())

    def test_rejected_with_unknown_release_type(self):
        r = self.publish(release_type="huge")
        self.assertEqual(r.status_code, 400)
        self.assertIn("release_type", r.data)

    def test_rejected_without_a_valid_source_ref(self):
        for ref in (None, "scan-report-7"):
            with self.subTest(ref=ref):
                r = self.publish(source_ref=ref)
                self.assertEqual(r.status_code, 400)
                self.assertIn("source_ref", r.data)

    def test_rejected_without_a_publisher_username(self):
        for publisher in (
            None,
            "not json",
            json.dumps(["frodo"]),
            json.dumps({"display_name": "Frodo"}),
        ):
            with self.subTest(publisher=publisher):
                r = self.publish(publisher=publisher)
                self.assertEqual(r.status_code, 400)
                self.assertIn("publisher", r.data)

    def test_rejected_with_an_empty_file(self):
        r = self.publish(content=b"\n  \n")
        self.assertEqual(r.status_code, 400)
        self.assertIn("file", r.data)
        self.assertFalse(ImportJob.objects.exists())

    @override_settings(REGISTRY_INTEGRATION_UPLOAD_MAX_BYTES=10)
    def test_rejected_when_the_file_is_too_large(self):
        r = self.publish()
        self.assertEqual(r.status_code, 400)
        self.assertIn("file", r.data)

    def test_version_is_bumped_from_the_highest_existing_one(self):
        self.add_version("0.9.0")
        self.add_version("1.4.2", Status.WITHDRAWN)
        for release_type, expected in (
            ("major", "2.0.0"),
            ("minor", "1.5.0"),
            ("patch", "1.4.3"),
        ):
            with self.subTest(release_type=release_type):
                r = self.publish(release_type=release_type)
                self.assertEqual(r.status_code, 202, r.data)
                self.assertEqual(r.data["set_version"], expected)
                ImportJob.objects.update(status=ImportJobStatus.FAILED)

    def test_conflict_when_an_existing_version_is_not_semver(self):
        self.add_version("2024-01-01")
        r = self.publish()
        self.assertEqual(r.status_code, 409)

    def test_blank_metadata_reuses_the_first_versions(self):
        self.add_version("1.0.0")
        r = self.publish(title="", description="")
        self.assertEqual(r.status_code, 202, r.data)
        overrides = ImportJob.objects.get().params["overrides"]
        self.assertEqual(overrides["title"], "First title")
        self.assertEqual(overrides["description"], "First description")

    def test_new_versions_ignore_a_given_title(self):
        self.add_version("1.0.0")
        self.publish(title="Another title", description="Another description")
        overrides = ImportJob.objects.get().params["overrides"]
        self.assertEqual(overrides["title"], "First title")
        self.assertEqual(overrides["description"], "First description")

    def test_title_is_required_for_the_first_publish(self):
        r = self.publish(title="")
        self.assertEqual(r.status_code, 400)
        self.assertIn("title", r.data)

    def test_conflict_when_set_uri_belongs_to_another_system(self):
        self.series(source_system="mapper-other")
        r = self.publish()
        self.assertEqual(r.status_code, 409)
        self.assertFalse(ImportJob.objects.exists())

    def test_conflict_when_set_uri_was_not_published_from_a_record(self):
        MappingSetSeries.objects.create(
            id=series_id_for(self.set_uri), set_uri=self.set_uri
        )
        self.assertEqual(self.publish().status_code, 409)

    def test_identical_in_flight_publish_returns_existing_job(self):
        first = self.publish()
        second = self.publish()
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.data["import_job_id"], first.data["import_job_id"])
        self.assertEqual(ImportJob.objects.count(), 1)
        self.storage.upload_file.assert_called_once()

    def test_different_in_flight_publish_conflicts(self):
        first = self.publish()
        for overrides in ({"content": SSSOM + b"x\ty\tz\n"}, {"status": "DRAFT"}):
            with self.subTest(overrides=overrides):
                r = self.publish(**overrides)
                self.assertEqual(r.status_code, 409)
                self.assertEqual(r.data["import_job_id"], first.data["import_job_id"])

    def test_storage_failure_marks_job_failed_and_allows_a_retry(self):
        self.storage.upload_file.side_effect = ValueError("secret bucket detail")
        r = self.publish()
        self.assertEqual(r.status_code, 503)
        job = ImportJob.objects.get()
        self.assertEqual(job.status, ImportJobStatus.FAILED)
        self.assertNotIn("secret", job.error_message)
        self.notify.assert_not_called()
        self.storage.upload_file.side_effect = None
        self.assertEqual(self.publish().status_code, 202)


class TestIntegrationSeries(IntegrationTestBase):
    def get(self, source_ref=None):
        ref = self.source_ref if source_ref is None else source_ref
        return self.client.get(f"{BASE}series/", {"source_ref": str(ref)})

    def test_returns_latest_and_next_versions(self):
        self.assertEqual(
            self.get().data,
            {
                "series_id": None,
                "latest_version": None,
                "next_versions": {"major": "1.0.0", "minor": "1.0.0", "patch": "1.0.0"},
                "latest_job": None,
            },
        )
        self.add_version("0.9.0")
        self.add_version("1.4.2", Status.WITHDRAWN)
        self.assertEqual(
            self.get().data,
            {
                "series_id": str(self.source_ref),
                "latest_version": "1.4.2",
                "next_versions": {"major": "2.0.0", "minor": "1.5.0", "patch": "1.4.3"},
                "latest_job": None,
            },
        )

    def test_source_ref_must_be_a_uuid(self):
        self.assertEqual(self.client.get(f"{BASE}series/").status_code, 400)
        self.assertEqual(self.get("scan-report-7").status_code, 400)

    def test_returns_latest_publish_job(self):
        job_id = self.publish().data["import_job_id"]
        self.assertEqual(
            self.get().data["latest_job"],
            {
                "import_job_id": str(job_id),
                "status": ImportJobStatus.PENDING,
                "set_version": "1.0.0",
                "series": None,
                "mapping_set": None,
            },
        )
        ImportJob.objects.filter(pk=job_id).update(
            status=ImportJobStatus.FAILED,
            error_message="boom",
            finished_at=timezone.now(),
        )
        latest_job = self.get().data["latest_job"]
        self.assertEqual(latest_job["status"], ImportJobStatus.FAILED)
        self.assertNotIn("error_message", latest_job)

        # Another Mapper's publish of the same uuid isn't this one's.
        self.client.force_authenticate(mapper_client("mapper-local"))
        self.assertIsNone(self.get().data["latest_job"])

    def test_latest_job_identifies_the_version_it_loaded(self):
        job_id = self.publish().data["import_job_id"]
        # What the import does once the file is loaded.
        mapping_set = self.add_version("1.0.0", import_job_id=job_id)
        ImportJob.objects.filter(pk=job_id).update(
            status=ImportJobStatus.SUCCEEDED, finished_at=timezone.now()
        )
        latest_job = self.get().data["latest_job"]
        self.assertEqual(latest_job["series"], str(mapping_set.series_id))
        self.assertEqual(latest_job["mapping_set"], str(mapping_set.id))

    def test_conflict_when_another_system_has_the_set(self):
        self.series(source_system="mapper-other")
        self.assertEqual(self.get().status_code, 409)


class TestIntegrationImportDetail(IntegrationTestBase):
    def test_only_the_publishing_system_sees_its_jobs(self):
        job_id = self.publish().data["import_job_id"]
        url = f"{BASE}imports/{job_id}/"
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["set_uri"], self.set_uri)
        self.assertEqual(r.data["set_version"], "1.0.0")
        self.client.force_authenticate(mapper_client("mapper-local"))
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_account_uploads_are_not_listed(self):
        account = make_account("frodo")
        job = ImportJob.objects.create(
            submitted_by=account.publisher, origin_id=Origin.SSSOM_UPLOAD
        )
        self.assertEqual(self.client.get(f"{BASE}imports/{job.id}/").status_code, 404)


class TestIntegrationVersionStatus(IntegrationTestBase):
    def finished(self, version="1.0.0", status=Status.DRAFT):
        job = ImportJob.objects.create(
            submitted_by=Publisher.external(MAPPER, "frodo_baggins"),
            origin_id=Origin.CARROT_DIRECT_PUBLISH,
            status=ImportJobStatus.SUCCEEDED,
        )
        return self.add_version(version, status, import_job=job)

    def post(self, mapping_set, action, **body):
        return self.client.post(
            f"{BASE}versions/{mapping_set.id}/{action}/", body, format="json"
        )

    def test_publish_a_draft_for_another_mapper_user(self):
        # Mapper checked sam may edit the scan report before calling.
        draft = self.finished()
        r = self.post(draft, "publish", acting_username="sam_gamgee")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["status"], Status.PUBLISHED)
        self.assertEqual(r.data["mapping_count"], 0)

    def test_withdraw_records_the_acting_user(self):
        published = self.finished(status=Status.PUBLISHED)
        r = self.post(
            published, "withdraw", acting_username="sam_gamgee", reason="Wrong"
        )
        self.assertEqual(r.status_code, 200, r.data)
        published.refresh_from_db()
        self.assertEqual(published.status_id, Status.WITHDRAWN)
        self.assertEqual(published.withdrawal_reason, "Wrong")
        self.assertEqual(published.withdrawn_by.external_username, "sam_gamgee")
        self.assertEqual(published.withdrawn_by.source_system, MAPPER)

    def test_acting_username_and_reason_are_required(self):
        published = self.finished(status=Status.PUBLISHED)
        self.assertEqual(self.post(published, "withdraw", reason="x").status_code, 400)
        r = self.post(published, "withdraw", acting_username="sam_gamgee")
        self.assertEqual(r.status_code, 400)
        self.assertIn("reason", r.data)

    def test_other_systems_cannot_change_the_set(self):
        draft = self.finished()
        published = self.finished("2.0.0", Status.PUBLISHED)
        self.client.force_authenticate(mapper_client("mapper-local"))
        self.assertEqual(
            self.post(draft, "publish", acting_username="x").status_code, 404
        )
        r = self.post(published, "withdraw", acting_username="x", reason="Mine")
        self.assertEqual(r.status_code, 403)

    def test_uploaded_sets_cannot_be_changed_through_mapper(self):
        account = make_account("frodo")
        series = MappingSetSeries.objects.create(
            set_uri="https://example.org/sets/a", publisher=account.publisher
        )
        published = MappingSet.objects.create(
            series=series,
            set_version="1.0.0",
            title="Uploaded",
            origin_id=Origin.SSSOM_UPLOAD,
            status_id=Status.PUBLISHED,
            publisher=account.publisher,
        )
        r = self.post(published, "withdraw", acting_username="frodo", reason="Not mine")
        self.assertEqual(r.status_code, 403)

    def test_unfinished_import_is_refused(self):
        draft = self.finished()
        ImportJob.objects.filter(pk=draft.import_job_id).update(
            status=ImportJobStatus.RUNNING
        )
        r = self.post(draft, "publish", acting_username="sam_gamgee")
        self.assertEqual(r.status_code, 409)
