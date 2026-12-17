"""
The callers of the API (``request.user``) and what they own.

- An Account: a person logged in to CR.
- A ServiceClient: another system's Keycloak service account, e.g. Mapper's
  ``mapper-central`` client, acting for its own users.

Ownership is through Publisher. An Account owns its own publisher. A service
client owns every EXTERNAL publisher of its system: Mapper decides which of
its users may change a scan report's mapping set (CanEditOrAdmin) before it
calls CR, so CR lets the client manage any set it published, whichever of its
users is acting.
"""

from django.conf import settings
from django.db.models import QuerySet

from accounts.models import Account, Publisher, PublisherKind


class ServiceClient:
    is_authenticated = True
    is_anonymous = False
    is_registry_admin = False
    pk = None

    def __init__(self, client_id: str, roles=()):
        self.client_id = client_id
        self.roles = frozenset(roles)

    def __repr__(self):
        return f"ServiceClient({self.client_id!r})"

    @property
    def username(self) -> str:
        return self.client_id

    @property
    def can_publish_on_behalf(self) -> bool:
        return settings.KEYCLOAK_PUBLISH_ROLE in self.roles


def is_account(principal) -> bool:
    return isinstance(principal, Account)


def is_registry_admin(principal) -> bool:
    return is_account(principal) and principal.is_registry_admin


def owned_publishers(principal) -> QuerySet[Publisher]:
    """The publishers whose sets, versions and imports ``principal`` owns."""
    if is_account(principal):
        return Publisher.objects.filter(account=principal)
    if isinstance(principal, ServiceClient):
        return Publisher.objects.filter(
            kind=PublisherKind.EXTERNAL, source_system=principal.client_id
        )
    return Publisher.objects.none()


def acting_publisher(principal, acting_username: str = "") -> Publisher:
    """
    Who an action is recorded against: an Account's own publisher, or a
    service client's user ``acting_username``.
    """
    if is_account(principal):
        return Publisher.for_account(principal)
    if isinstance(principal, ServiceClient):
        if not acting_username:
            raise ValueError("a service client must name the user it acts for")
        return Publisher.external(principal.client_id, acting_username)
    raise ValueError(f"{principal!r} cannot publish")
