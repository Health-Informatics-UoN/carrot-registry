from rest_framework.permissions import BasePermission

from accounts.principals import ServiceClient, is_account


class IsAccount(BasePermission):
    """A person logged in to CR, not another system's service account."""

    def has_permission(self, request, view) -> bool:
        return is_account(request.user)


class IsPublishingClient(BasePermission):
    """
    Another system's service account with the cr-api client role
    publish-on-behalf (the integration endpoints).
    """

    def has_permission(self, request, view) -> bool:
        user = request.user
        return isinstance(user, ServiceClient) and user.can_publish_on_behalf
