from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "accounts"
    verbose_name = "Accounts and publishers"

    def ready(self):
        # Registers the OpenAPI description of the Keycloak authentication.
        from accounts import schema  # noqa: F401
