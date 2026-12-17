from accounts.models import Account, Publisher, PublisherKind
from accounts.principals import ServiceClient, owned_publishers
from django.db import IntegrityError, transaction
from django.test import TestCase


class TestPublisher(TestCase):
    def test_an_account_has_one_publisher_named_after_it(self):
        account = Account.objects.create(sub="s", username="frodo")
        publisher = Publisher.for_account(account)
        self.assertEqual(Publisher.for_account(account), publisher)
        self.assertEqual(publisher.name, "frodo")
        account.display_name = "Frodo Baggins"
        account.save()
        self.assertEqual(Publisher.for_account(account).name, "Frodo Baggins")

    def test_external_publisher_is_one_per_system_and_username(self):
        first = Publisher.external("mapper-central", "frodo", "Frodo", "0000-1")
        again = Publisher.external("mapper-central", "frodo")
        self.assertEqual(first, again)
        again.refresh_from_db()
        # A blank name or ORCID keeps the stored one.
        self.assertEqual((again.display_name, again.orcid), ("Frodo", "0000-1"))
        other = Publisher.external("mapper-local", "frodo")
        self.assertNotEqual(first, other)

    def test_kind_must_match_its_fields(self):
        account = Account.objects.create(sub="s")
        for fields in (
            {"kind": PublisherKind.ACCOUNT},
            {"kind": PublisherKind.ACCOUNT, "account": account, "source_system": "x"},
            {"kind": PublisherKind.EXTERNAL, "source_system": "mapper-central"},
            {
                "kind": PublisherKind.EXTERNAL,
                "account": account,
                "source_system": "mapper-central",
                "external_username": "frodo",
            },
        ):
            with (
                self.subTest(fields=fields),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                Publisher.objects.create(**fields)

    def test_one_unclaimed_account_per_email(self):
        Account.objects.create(email="frodo@shire.example")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Account.objects.create(email="FRODO@shire.example")
        # Claimed accounts may share an email (Keycloak decides).
        Account.objects.create(sub="a", email="frodo@shire.example")


class TestOwnership(TestCase):
    def test_service_account_owns_its_systems_external_publishers(self):
        account = Account.objects.create(sub="s")
        own = Publisher.for_account(account)
        frodo = Publisher.external("mapper-central", "frodo")
        sam = Publisher.external("mapper-central", "sam")
        Publisher.external("mapper-local", "frodo")
        self.assertEqual(list(owned_publishers(account)), [own])
        self.assertCountEqual(
            owned_publishers(ServiceClient("mapper-central")), [frodo, sam]
        )
        self.assertFalse(owned_publishers(None).exists())
