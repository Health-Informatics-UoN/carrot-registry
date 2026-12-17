"""KeycloakJWTAuthentication: tokens signed with a test key, no Keycloak needed."""

import time
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from accounts.models import Account, Publisher, PublisherKind
from cryptography.hazmat.primitives.asymmetric import rsa
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

ISSUER = "https://keycloak.test/realms/CARROT-REGISTRY"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)

# Needs an Account, and tells people from service accounts.
IMPORTS = "/api/v2/registry/imports/"
# Needs a service account with publish-on-behalf.
SERIES = "/api/v2/registry/integrations/series/?source_ref=6f1c0c3e-0000-4000-8000-000000000001"


def token(key=KEY, **claims) -> str:
    now = int(time.time())
    payload = {
        "iss": ISSUER,
        "aud": ["cr-api", "account"],
        "azp": "cr-web",
        "sub": "user-1",
        "iat": now,
        "exp": now + 300,
        "preferred_username": "frodo",
        "email": "frodo@shire.example",
        "email_verified": True,
        "name": "Frodo Baggins",
        "realm_access": {"roles": ["default-roles-carrot-registry"]},
    }
    payload.update(claims)
    payload = {k: v for k, v in payload.items() if v is not None}
    return jwt.encode(payload, key, algorithm="RS256", headers={"kid": "test"})


def service_token(roles=("publish-on-behalf",), **claims) -> str:
    return token(
        azp="mapper-central",
        sub="service-account-mapper-central",
        preferred_username="service-account-mapper-central",
        email=None,
        name=None,
        resource_access={"cr-api": {"roles": list(roles)}},
        **claims,
    )


class FakeJWKSClient:
    def get_signing_key_from_jwt(self, token):
        return SimpleNamespace(key=KEY.public_key())


@override_settings(KEYCLOAK_ISSUER=ISSUER, KEYCLOAK_AUDIENCE="cr-api")
class AuthTestBase(TestCase):
    def setUp(self):
        jwks = patch(
            "accounts.authentication.jwks_client", return_value=FakeJWKSClient()
        )
        jwks.start()
        self.addCleanup(jwks.stop)
        self.client = APIClient()

    def get(self, url, bearer=None, header=None):
        if header is None and bearer is not None:
            header = f"Bearer {bearer}"
        headers = {"Authorization": header} if header else {}
        return self.client.get(url, headers=headers)


class TestHumanTokens(AuthTestBase):
    def test_valid_token_creates_the_account_and_its_publisher(self):
        r = self.get(IMPORTS, token())
        self.assertEqual(r.status_code, 200)
        account = Account.objects.get()
        self.assertEqual(account.sub, "user-1")
        self.assertEqual(account.username, "frodo")
        self.assertEqual(account.email, "frodo@shire.example")
        self.assertEqual(account.display_name, "Frodo Baggins")
        self.assertFalse(account.is_registry_admin)
        self.assertEqual(account.publisher.kind, PublisherKind.ACCOUNT)
        self.assertEqual(account.publisher.display_name, "Frodo Baggins")

    def test_later_tokens_update_the_account_not_duplicate_it(self):
        self.get(IMPORTS, token())
        self.get(IMPORTS, token(name="Mr Underhill", orcid="0000-0002-1825-0097"))
        account = Account.objects.get()
        self.assertEqual(account.display_name, "Mr Underhill")
        self.assertEqual(account.orcid, "0000-0002-1825-0097")
        self.assertEqual(account.publisher.display_name, "Mr Underhill")
        self.assertEqual(Publisher.objects.count(), 1)

    def test_admin_role_follows_the_token(self):
        self.get(IMPORTS, token(realm_access={"roles": ["cr-admin"]}))
        self.assertTrue(Account.objects.get().is_registry_admin)
        self.get(IMPORTS, token())
        self.assertFalse(Account.objects.get().is_registry_admin)

    def test_name_falls_back_to_given_and_family_name(self):
        self.get(IMPORTS, token(name=None, given_name="Sam", family_name="Gamgee"))
        self.assertEqual(Account.objects.get().display_name, "Sam Gamgee")

    def test_first_login_claims_the_migrated_account_by_verified_email(self):
        migrated = Account.objects.create(email="Frodo@Shire.example")
        Publisher.for_account(migrated)
        self.get(IMPORTS, token())
        account = Account.objects.get()
        self.assertEqual(account.pk, migrated.pk)
        self.assertEqual(account.sub, "user-1")

    def test_unverified_email_claims_nothing(self):
        migrated = Account.objects.create(email="frodo@shire.example")
        self.get(IMPORTS, token(email_verified=False))
        self.assertEqual(Account.objects.count(), 2)
        migrated.refresh_from_db()
        self.assertIsNone(migrated.sub)
        self.assertEqual(Account.objects.get(sub="user-1").email, "")


class TestRejectedTokens(AuthTestBase):
    def assert_rejected(self, response):
        self.assertEqual(response.status_code, 401)
        self.assertTrue(response["WWW-Authenticate"].startswith("Bearer"))
        self.assertFalse(Account.objects.exists())

    def test_no_token(self):
        self.assert_rejected(self.get(IMPORTS))

    def test_other_auth_scheme_is_not_a_token(self):
        self.assert_rejected(self.get(IMPORTS, header="Basic ZnJvZG86cmluZw=="))

    def test_malformed_header(self):
        self.assert_rejected(self.get(IMPORTS, header="Bearer a b"))
        self.assert_rejected(self.get(IMPORTS, bearer="not-a-jwt"))

    def test_wrong_audience(self):
        self.assert_rejected(self.get(IMPORTS, token(aud="account")))

    def test_wrong_issuer(self):
        self.assert_rejected(
            self.get(IMPORTS, token(iss="https://keycloak.test/realms/OTHER"))
        )

    def test_expired(self):
        past = int(time.time()) - 3600
        self.assert_rejected(self.get(IMPORTS, token(iat=past - 300, exp=past)))

    def test_signed_with_another_key(self):
        self.assert_rejected(self.get(IMPORTS, token(key=OTHER_KEY)))

    def test_missing_required_claim(self):
        self.assert_rejected(self.get(IMPORTS, token(azp=None)))

    def test_token_of_another_client(self):
        self.assert_rejected(self.get(IMPORTS, token(azp="some-other-app")))

    @override_settings(KEYCLOAK_ISSUER="")
    def test_refused_when_keycloak_is_not_configured(self):
        self.assert_rejected(self.get(IMPORTS, token()))

    def test_refused_when_the_jwks_cannot_be_fetched(self):
        class Down:
            def get_signing_key_from_jwt(self, token):
                raise jwt.PyJWKClientConnectionError("down")

        with patch("accounts.authentication.jwks_client", return_value=Down()):
            self.assert_rejected(self.get(IMPORTS, token()))


class TestServiceTokens(AuthTestBase):
    def test_service_account_with_publish_on_behalf(self):
        self.assertEqual(self.get(SERIES, service_token()).status_code, 200)
        # A service account is not a person: no Account is created for it.
        self.assertFalse(Account.objects.exists())

    def test_service_account_without_the_role(self):
        self.assertEqual(self.get(SERIES, service_token(roles=())).status_code, 403)

    def test_service_account_cannot_use_peoples_endpoints(self):
        self.assertEqual(self.get(IMPORTS, service_token()).status_code, 403)

    def test_people_cannot_use_the_integration_endpoints(self):
        self.assertEqual(self.get(SERIES, token()).status_code, 403)
        admin = token(realm_access={"roles": ["cr-admin"]})
        self.assertEqual(self.get(SERIES, admin).status_code, 403)

    def test_service_token_needs_the_cr_api_audience(self):
        r = self.get(SERIES, service_token(aud="account"))
        self.assertEqual(r.status_code, 401)


class TestJWKSURL(TestCase):
    @override_settings(KEYCLOAK_ISSUER=ISSUER, KEYCLOAK_JWKS_URL="")
    def test_defaults_to_the_issuers_keys(self):
        from accounts.authentication import jwks_url

        self.assertEqual(jwks_url(), f"{ISSUER}/protocol/openid-connect/certs")

    @override_settings(
        KEYCLOAK_ISSUER=ISSUER,
        KEYCLOAK_JWKS_URL="http://keycloak:8080/realms/CARROT-REGISTRY/protocol/openid-connect/certs",
    )
    def test_override_for_an_internal_keycloak_url(self):
        from accounts.authentication import jwks_url

        self.assertEqual(
            jwks_url(),
            "http://keycloak:8080/realms/CARROT-REGISTRY/protocol/openid-connect/certs",
        )
