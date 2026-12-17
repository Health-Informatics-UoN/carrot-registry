"""
DRF authentication with Keycloak access tokens (realm CARROT-REGISTRY).

A request sends ``Authorization: Bearer <access token>``. The token must be
signed by a key in the realm's JWKS, come from KEYCLOAK_ISSUER, be meant for
KEYCLOAK_AUDIENCE (cr-api) and not have expired. Then, by the client that
asked for it (``azp``):

- one of KEYCLOAK_WEB_CLIENTS (cr-web): a person. Their Account is created or
  updated from the token (sync_account), and is request.user.
- a client named KEYCLOAK_SERVICE_CLIENT_PREFIX* (mapper-*): another system's
  service account, request.user is a ServiceClient. It may only use the
  integration endpoints if it has the cr-api client role publish-on-behalf
  (accounts.permissions.IsPublishingClient).

Any other client's token is refused.
"""

import functools
import logging

import jwt
from django.conf import settings
from django.db import IntegrityError, transaction
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from accounts.models import Account, Publisher
from accounts.principals import ServiceClient

logger = logging.getLogger(__name__)

# Clock skew allowed between Keycloak and CR, in seconds.
LEEWAY_SECONDS = 30
REQUIRED_CLAIMS = ["exp", "iat", "iss", "aud", "sub", "azp"]


@functools.cache
def _jwks_client(url: str) -> jwt.PyJWKClient:
    # Caches the key set for 5 minutes, and fetches it again when a token is
    # signed with a key it doesn't know (Keycloak key rotation).
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=300, timeout=5)


def jwks_url() -> str:
    """KEYCLOAK_JWKS_URL, else the issuer's own key set."""
    return (
        settings.KEYCLOAK_JWKS_URL
        or f"{settings.KEYCLOAK_ISSUER}/protocol/openid-connect/certs"
    )


def jwks_client() -> jwt.PyJWKClient:
    return _jwks_client(jwks_url())


def decode_token(token: str) -> dict:
    """The token's claims, or AuthenticationFailed."""
    if not settings.KEYCLOAK_ISSUER:
        logger.error("KEYCLOAK_ISSUER is not set: every token is refused")
        raise AuthenticationFailed("Authentication is not configured.")
    try:
        signing_key = jwks_client().get_signing_key_from_jwt(token)
    except jwt.PyJWKClientConnectionError as e:
        logger.exception("Could not fetch the Keycloak JWKS")
        raise AuthenticationFailed("Could not verify the token.") from e
    except (jwt.PyJWKClientError, jwt.InvalidTokenError) as e:
        raise AuthenticationFailed("Invalid token.") from e
    try:
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.KEYCLOAK_AUDIENCE,
            issuer=settings.KEYCLOAK_ISSUER,
            leeway=LEEWAY_SECONDS,
            options={"require": REQUIRED_CLAIMS},
        )
    except jwt.ExpiredSignatureError as e:
        raise AuthenticationFailed("Token has expired.") from e
    except jwt.InvalidTokenError as e:
        raise AuthenticationFailed("Invalid token.") from e


def _account_fields(claims: dict) -> dict:
    name = claims.get("name") or " ".join(
        part for part in (claims.get("given_name"), claims.get("family_name")) if part
    )
    roles = (claims.get("realm_access") or {}).get("roles") or []
    return {
        "username": claims.get("preferred_username") or "",
        "email": (claims.get("email") or "") if claims.get("email_verified") else "",
        "display_name": name or "",
        "orcid": claims.get("orcid") or "",
        "is_registry_admin": settings.KEYCLOAK_ADMIN_ROLE in roles,
    }


def _update(account: Account, fields: dict) -> bool:
    changed = False
    for name, value in fields.items():
        if getattr(account, name) != value:
            setattr(account, name, value)
            changed = True
    return changed


def sync_account(claims: dict) -> Account:
    """
    The Account of a person's token, created on their first request and kept
    in step with the token. A first login with a verified email claims the
    unclaimed account migrated from Mapper with that email, so the person
    keeps their mapping sets.

    Writes only when something changed, so most requests just read.
    """
    sub = claims["sub"]
    fields = _account_fields(claims)
    account = Account.objects.filter(sub=sub).first()
    if account is not None and not _update(account, fields):
        return account

    try:
        with transaction.atomic():
            account = Account.objects.select_for_update().filter(sub=sub).first()
            if account is None and fields["email"]:
                account = (
                    Account.objects.select_for_update()
                    .filter(sub__isnull=True, email__iexact=fields["email"])
                    .first()
                )
            if account is None:
                account = Account(sub=sub)
            account.sub = sub
            _update(account, fields)
            account.save()
            Publisher.for_account(account)
    except IntegrityError:
        # A concurrent first request created it.
        account = Account.objects.get(sub=sub)
    return account


def principal_for(claims: dict):
    client = claims.get("azp") or ""
    if client.startswith(settings.KEYCLOAK_SERVICE_CLIENT_PREFIX):
        roles = (
            (claims.get("resource_access") or {})
            .get(settings.KEYCLOAK_AUDIENCE, {})
            .get("roles")
        ) or []
        return ServiceClient(client, roles)
    if client in settings.KEYCLOAK_WEB_CLIENTS:
        return sync_account(claims)
    raise AuthenticationFailed("This token was not issued to a Carrot Registry client.")


class KeycloakJWTAuthentication(BaseAuthentication):
    keyword = b"bearer"

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0].lower() != self.keyword:
            return None
        if len(parts) != 2:
            raise AuthenticationFailed("Invalid Authorization header.")
        try:
            token = parts[1].decode()
        except UnicodeDecodeError as e:
            raise AuthenticationFailed("Invalid Authorization header.") from e
        claims = decode_token(token)
        return principal_for(claims), claims

    def authenticate_header(self, request):
        # So unauthenticated requests get 401, not 403.
        return 'Bearer realm="api"'
