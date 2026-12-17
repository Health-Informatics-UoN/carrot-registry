"""
Who uses CR, and who published what.

Account is a person who logs in through Keycloak (realm CARROT-REGISTRY). It
is created or updated from their token on each request (accounts.authentication),
so Keycloak stays the source of truth: CR stores no passwords.

Publisher is who a mapping set, version or import is recorded against. It is
either an Account (an SSSOM upload in CR) or an external user of another
system, e.g. a Mapper user publishing a scan report through Mapper's service
account: Mapper sends its username, and CR records it here, without that user
needing a CR account.
"""

from django.db import models
from django.db.models.functions import Lower


class Account(models.Model):
    # Keycloak's subject id. Null for an account created by the data migration
    # from Mapper (import_from_mapper), until its owner first logs in with the
    # same verified email (accounts.authentication.sync_account).
    sub = models.CharField(max_length=255, unique=True, null=True, blank=True)
    username = models.CharField(max_length=255, blank=True, default="")
    # Only a verified email is stored, as it is used to claim migrated accounts.
    email = models.EmailField(max_length=254, blank=True, default="")
    display_name = models.CharField(max_length=255, blank=True, default="")
    orcid = models.CharField(max_length=64, blank=True, default="")
    # The realm role cr-admin, as of the account's latest token.
    is_registry_admin = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # So DRF and Django treat an Account as request.user.
    is_authenticated = True
    is_anonymous = False

    class Meta:
        constraints = [
            # One unclaimed account per email, so claiming is unambiguous.
            models.UniqueConstraint(
                Lower("email"),
                condition=models.Q(sub__isnull=True) & ~models.Q(email=""),
                name="accounts_account_unclaimed_email_uniq",
            ),
        ]

    def __str__(self):
        return self.username or self.email or f"account {self.pk}"

    @property
    def name(self) -> str:
        return self.display_name or self.username or self.email


class PublisherKind(models.TextChoices):
    ACCOUNT = "ACCOUNT", "CR account"
    EXTERNAL = "EXTERNAL", "User of another system"


class Publisher(models.Model):
    kind = models.CharField(max_length=16, choices=PublisherKind.choices)
    account = models.OneToOneField(
        Account,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="publisher",
    )
    # EXTERNAL only: the Keycloak client id of the system that published for
    # the user (e.g. "mapper-central"), and the user's username there.
    source_system = models.CharField(max_length=255, blank=True, default="")
    external_username = models.CharField(max_length=255, blank=True, default="")
    # Shown as the publisher. For ACCOUNT, copied from the account.
    display_name = models.CharField(max_length=255, blank=True, default="")
    orcid = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        kind=PublisherKind.ACCOUNT,
                        account__isnull=False,
                        source_system="",
                        external_username="",
                    )
                    | models.Q(kind=PublisherKind.EXTERNAL, account__isnull=True)
                    & ~models.Q(source_system="")
                    & ~models.Q(external_username="")
                ),
                name="accounts_publisher_kind_consistent",
            ),
            models.UniqueConstraint(
                fields=["source_system", "external_username"],
                condition=models.Q(kind=PublisherKind.EXTERNAL),
                name="accounts_publisher_external_uniq",
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def name(self) -> str:
        return self.display_name or self.external_username

    @classmethod
    def for_account(cls, account: Account) -> "Publisher":
        """The account's publisher, created on first use, its name kept current."""
        publisher, created = cls.objects.get_or_create(
            account=account,
            defaults={
                "kind": PublisherKind.ACCOUNT,
                "display_name": account.name,
                "orcid": account.orcid,
            },
        )
        if not created and (
            publisher.display_name != account.name or publisher.orcid != account.orcid
        ):
            publisher.display_name = account.name
            publisher.orcid = account.orcid
            publisher.save(update_fields=["display_name", "orcid", "updated_at"])
        return publisher

    @classmethod
    def external(
        cls, source_system: str, username: str, display_name: str = "", orcid: str = ""
    ) -> "Publisher":
        """
        The publisher for ``username`` of ``source_system``, created on first
        use. A display name or ORCID given replaces the stored one; a blank one
        keeps it, so a call that only names the user changes nothing.
        """
        publisher, created = cls.objects.get_or_create(
            kind=PublisherKind.EXTERNAL,
            source_system=source_system,
            external_username=username,
            defaults={"display_name": display_name, "orcid": orcid},
        )
        if not created:
            changed = []
            if display_name and publisher.display_name != display_name:
                publisher.display_name = display_name
                changed.append("display_name")
            if orcid and publisher.orcid != orcid:
                publisher.orcid = orcid
                changed.append("orcid")
            if changed:
                publisher.save(update_fields=[*changed, "updated_at"])
        return publisher
