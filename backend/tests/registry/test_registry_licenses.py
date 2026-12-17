"""The registry's licence allowlist and the migration that seeds it."""

import importlib

from django.apps import apps as django_apps
from django.test import TestCase
from registry.models import (
    License,
    MappingSet,
    MappingSetSeries,
    Origin,
    Status,
)
from rest_framework.test import APIClient

from tests.registry.registry_test_helper import make_account, series_id_for

OPEN_LICENSE_IDS = {
    "CC0-1.0",
    "PDDL-1.0",
}

seed_migration = importlib.import_module("registry.migrations.0002_seed_reference_data")


def reseed():
    seed_migration.seed_open_licenses(django_apps, None)


class TestRegistryLicenses(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.url = "/api/v2/registry/licenses/"

    def test_lists_seeded_allowlist(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual({lic["id"] for lic in response.data}, OPEN_LICENSE_IDS)
        self.assertIn(
            {
                "id": "CC0-1.0",
                "license_iri": "https://spdx.org/licenses/CC0-1.0",
                "label": "Creative Commons Zero v1.0 Universal",
                "is_open": True,
                "is_deprecated": False,
            },
            response.data,
        )

    def test_hides_deprecated_licenses(self):
        License.objects.create(
            id="deprecated-license",
            license_iri="https://example.com/licenses/deprecated",
            label="Deprecated license",
            is_deprecated=True,
        )

        response = self.client.get(self.url)

        self.assertEqual({lic["id"] for lic in response.data}, OPEN_LICENSE_IDS)

    def test_public_and_read_only(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.client.force_authenticate(make_account("license_user"))
        self.assertEqual(self.client.post(self.url, {}, format="json").status_code, 405)


class TestSeedOpenLicensesMigration(TestCase):
    def test_seeds_exactly_the_allowlist(self):
        self.assertEqual(
            set(License.objects.values_list("id", flat=True)), OPEN_LICENSE_IDS
        )
        for lic in License.objects.all():
            self.assertTrue(lic.is_open)
            self.assertFalse(lic.is_deprecated)
            self.assertEqual(lic.spdx_id, lic.id)
            self.assertEqual(lic.license_iri, f"https://spdx.org/licenses/{lic.id}")
            self.assertTrue(lic.see_also)

    def test_is_idempotent(self):
        before = list(License.objects.order_by("id").values())
        reseed()
        self.assertEqual(list(License.objects.order_by("id").values()), before)

    def test_restores_edited_allowlisted_rows(self):
        License.objects.filter(id="CC0-1.0").update(
            license_iri="https://creativecommons.org/publicdomain/zero/1.0/",
            is_deprecated=True,
            see_also=[],
        )
        reseed()
        lic = License.objects.get(id="CC0-1.0")
        self.assertEqual(lic.license_iri, "https://spdx.org/licenses/CC0-1.0")
        self.assertFalse(lic.is_deprecated)
        self.assertIn(
            "https://creativecommons.org/publicdomain/zero/1.0/", lic.see_also
        )

    def test_deletes_unused_and_deprecates_referenced_other_licenses(self):
        License.objects.create(
            id="MIT", license_iri="https://spdx.org/licenses/MIT", label="MIT"
        )
        apache = License.objects.create(
            id="Apache-2.0",
            license_iri="https://spdx.org/licenses/Apache-2.0",
            label="Apache License 2.0",
        )
        set_uri = "https://x/apache"
        series = MappingSetSeries.objects.create(
            id=series_id_for(set_uri), set_uri=set_uri
        )
        MappingSet.objects.create(
            series=series,
            set_version="1.0.0",
            title="Apache set",
            origin_id=Origin.SSSOM_UPLOAD,
            status_id=Status.PUBLISHED,
            license=apache,
            object_source="OMOP",
        )
        # a set without a licence must not stop unused licences being deleted
        MappingSet.objects.create(
            series=series,
            set_version="0.1.0",
            title="Unlicensed set",
            origin_id=Origin.SSSOM_UPLOAD,
            status_id=Status.DRAFT,
            object_source="OMOP",
        )

        reseed()

        self.assertFalse(License.objects.filter(id="MIT").exists())
        self.assertTrue(License.objects.get(id="Apache-2.0").is_deprecated)
        self.assertEqual(
            set(
                License.objects.filter(is_deprecated=False).values_list("id", flat=True)
            ),
            OPEN_LICENSE_IDS,
        )
