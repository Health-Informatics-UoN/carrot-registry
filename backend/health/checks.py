"""Checks that CR can reach the services it depends on.

Each check returns None when healthy, or a short reason when not. Reasons are
logged but not returned to the caller, so /health/deps never leaks hostnames,
connection strings or stack traces.
"""

import logging

import requests
from django.conf import settings
from django.db import connection

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 5


def check_database() -> str | None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()
    return None


def blob_service_client():
    from azure.storage.blob import BlobServiceClient

    if settings.STORAGE_CONN_STRING:
        return BlobServiceClient.from_connection_string(settings.STORAGE_CONN_STRING)
    if settings.STORAGE_ACCOUNT_URL:
        from azure.identity import DefaultAzureCredential

        return BlobServiceClient(
            settings.STORAGE_ACCOUNT_URL, credential=DefaultAzureCredential()
        )
    raise RuntimeError("neither STORAGE_CONN_STRING nor STORAGE_ACCOUNT_URL is set")


def check_storage() -> str | None:
    container = blob_service_client().get_container_client(
        settings.REGISTRY_SSSOM_CONTAINER
    )
    if not container.exists(timeout=TIMEOUT_SECONDS):
        return f"container {settings.REGISTRY_SSSOM_CONTAINER!r} does not exist"
    return None


def jwks_url() -> str:
    return f"{settings.KEYCLOAK_ISSUER}/protocol/openid-connect/certs"


def check_keycloak() -> str | None:
    if not settings.KEYCLOAK_ISSUER:
        return "KEYCLOAK_ISSUER is not set"
    response = requests.get(jwks_url(), timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    if not response.json().get("keys"):
        return "JWKS has no keys"
    return None


CHECKS = {
    "database": check_database,
    "storage": check_storage,
    "keycloak": check_keycloak,
}


def run_checks() -> dict[str, bool]:
    results = {}
    for name, check in CHECKS.items():
        try:
            problem = check()
        except Exception as exc:  # noqa: BLE001 - any failure means "not reachable"
            problem = f"{type(exc).__name__}: {exc}"
        if problem:
            logger.warning("health check %s failed: %s", name, problem)
        results[name] = problem is None
    return results
