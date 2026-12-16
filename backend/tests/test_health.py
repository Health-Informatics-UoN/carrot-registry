import json
import socket
import urllib.request
from unittest import mock

import pytest
from health import checks
from health.server import start_health_server


def test_health_is_ok_without_touching_dependencies(client):
    # Patch where views looks it up: health.views did `from health.checks
    # import run_checks`, so patching checks.run_checks would miss the call.
    with mock.patch("health.views.run_checks") as run_checks:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    run_checks.assert_not_called()


def test_health_reports_version(client, settings):
    settings.APP_VERSION = "1.2.3"
    settings.GIT_SHA = "abc123"
    body = client.get("/health").json()
    assert body["version"] == "1.2.3"
    assert body["commit"] == "abc123"


def _patch_checks(**results):
    """Replace CHECKS with fakes: True = healthy, otherwise the value is raised
    or returned as the failure reason."""

    def fake(outcome):
        def check():
            if outcome is True:
                return None
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        return check

    return mock.patch.dict(
        checks.CHECKS, {name: fake(o) for name, o in results.items()}, clear=True
    )


def test_health_deps_ok_when_all_checks_pass(client):
    with _patch_checks(database=True, storage=True, keycloak=True):
        response = client.get("/health/deps")
    assert response.status_code == 200
    assert response.json()["checks"] == {
        "database": True,
        "storage": True,
        "keycloak": True,
    }


def test_health_deps_503_and_no_details_when_a_check_fails(client):
    secret = "AccountKey=supersecret"
    with _patch_checks(
        database=True, storage=RuntimeError(secret), keycloak="JWKS has no keys"
    ):
        response = client.get("/health/deps")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "fail"
    assert body["checks"] == {"database": True, "storage": False, "keycloak": False}
    assert secret not in response.content.decode()


@pytest.mark.django_db
def test_check_database_runs_against_real_db():
    assert checks.check_database() is None


def test_check_keycloak_needs_issuer(settings):
    settings.KEYCLOAK_ISSUER = ""
    assert checks.check_keycloak() == "KEYCLOAK_ISSUER is not set"


def test_check_keycloak_fetches_realm_jwks(settings):
    settings.KEYCLOAK_ISSUER = "https://kc.example/realms/CARROT-REGISTRY"
    response = mock.Mock(json=lambda: {"keys": [{"kid": "1"}]})
    with mock.patch.object(checks.requests, "get", return_value=response) as get:
        assert checks.check_keycloak() is None
    get.assert_called_once_with(
        "https://kc.example/realms/CARROT-REGISTRY/protocol/openid-connect/certs",
        timeout=checks.TIMEOUT_SECONDS,
    )


def test_check_storage_needs_credentials(settings):
    settings.STORAGE_CONN_STRING = ""
    settings.STORAGE_ACCOUNT_URL = ""
    with pytest.raises(RuntimeError):
        checks.check_storage()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_worker_health_server_answers_health():
    port = _free_port()
    server = start_health_server(port, host="127.0.0.1")
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health") as r:
            assert r.status == 200
            assert json.load(r)["status"] == "ok"
    finally:
        server.shutdown()
