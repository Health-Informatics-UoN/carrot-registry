from drf_spectacular.extensions import OpenApiAuthenticationExtension


class KeycloakJWTScheme(OpenApiAuthenticationExtension):
    """Documents KeycloakJWTAuthentication as a bearer JWT in the OpenAPI schema."""

    target_class = "accounts.authentication.KeycloakJWTAuthentication"
    name = "keycloak"

    def get_security_definition(self, auto_schema):
        return {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "A Keycloak access token from realm CARROT-REGISTRY "
            "with audience cr-api.",
        }
