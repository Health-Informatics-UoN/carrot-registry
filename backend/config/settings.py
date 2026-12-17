"""Django settings for Carrot Registry (CR).

Every setting comes from the environment. On Azure these are the App Service
app settings listed in infra/README.md; locally they come from .env.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR.parent / ".env")


def env_list(name: str, default: str = "") -> list[str]:
    return [
        item.strip() for item in os.getenv(name, default).split(",") if item.strip()
    ]


SECRET_KEY = os.environ["SECRET_KEY"]
DEBUG = os.getenv("DEBUG", "false").lower() == "true"
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

# Set by CI at image build time (see backend/Dockerfile) and shown on /health,
# so you can tell which commit an environment is running.
APP_VERSION = os.getenv("APP_VERSION") or "dev"
GIT_SHA = os.getenv("GIT_SHA", "")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    # Not used for logins (Keycloak is), but DRF needs its AnonymousUser.
    "django.contrib.auth",
    "django.contrib.postgres",
    "rest_framework",
    "django_filters",
    "drf_spectacular",
    "health",
    "accounts",
    "registry",
    "importer",
    "storage",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": os.getenv("DB_HOST", "localhost"),
        "PORT": os.getenv("DB_PORT", "5432"),
        "NAME": os.getenv("DB_NAME", "cr"),
        "USER": os.getenv("DB_USER", "postgres"),
        "PASSWORD": os.getenv("DB_PASSWORD", ""),
        # Azure PG flexible server requires TLS; local Postgres usually has none.
        "OPTIONS": {"sslmode": os.getenv("DB_SSLMODE", "prefer")},
        "CONN_HEALTH_CHECKS": True,
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"

# App Service terminates TLS in front of the container.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Storage. Two ways to authenticate on Azure (see infra/README.md, step 3):
#   - STORAGE_CONN_STRING (Key Vault reference), or
#   - STORAGE_ACCOUNT_URL plus the app's managed identity.
# Locally, STORAGE_CONN_STRING points at Azurite.
STORAGE_CONN_STRING = os.getenv("STORAGE_CONN_STRING", "")
STORAGE_ACCOUNT_URL = os.getenv("STORAGE_ACCOUNT_URL", "")
REGISTRY_SSSOM_CONTAINER = os.getenv("REGISTRY_SSSOM_CONTAINER", "registry-sssom")

# Keycloak, realm CARROT-REGISTRY. The issuer is the realm URL, e.g.
# https://auth.example.org/realms/CARROT-REGISTRY
# See accounts/authentication.py for how tokens are checked.
KEYCLOAK_ISSUER = os.getenv("KEYCLOAK_ISSUER", "").rstrip("/")
KEYCLOAK_AUDIENCE = os.getenv("KEYCLOAK_AUDIENCE", "cr-api")
# Clients whose tokens are people logged in to CR.
KEYCLOAK_WEB_CLIENTS = env_list("KEYCLOAK_WEB_CLIENTS", "cr-web")
# Clients named like this are other systems' service accounts (one per Mapper
# deployment, e.g. mapper-central), which publish for their users.
KEYCLOAK_SERVICE_CLIENT_PREFIX = os.getenv("KEYCLOAK_SERVICE_CLIENT_PREFIX", "mapper-")
# cr-api client role a service account needs for the integration endpoints.
KEYCLOAK_PUBLISH_ROLE = os.getenv("KEYCLOAK_PUBLISH_ROLE", "publish-on-behalf")
# Realm role of registry administrators.
KEYCLOAK_ADMIN_ROLE = os.getenv("KEYCLOAK_ADMIN_ROLE", "cr-admin")

# CR has no sessions (the API takes bearer tokens). Django's test client still
# opens one on logout; this engine needs no sessions app or table.
SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "accounts.authentication.KeycloakJWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Carrot Registry API",
    "VERSION": APP_VERSION,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
    "ENUM_NAME_OVERRIDES": {
        "RegistryImportJobStatusEnum": "registry.models.ImportJobStatus",
        "RegistryUploadStatusEnum": "registry.serializers.UPLOAD_STATUS_CHOICES",
    },
}

# ---- Registry
# Largest SSSOM file a person may upload (POST imports/).
REGISTRY_UPLOAD_MAX_BYTES = int(
    os.getenv("REGISTRY_UPLOAD_MAX_BYTES", str(30 * 1024 * 1024))
)
# Largest file another system may send (POST integrations/imports/). Larger,
# as Mapper publishes whole scan reports.
REGISTRY_INTEGRATION_UPLOAD_MAX_BYTES = int(
    os.getenv("REGISTRY_INTEGRATION_UPLOAD_MAX_BYTES", str(200 * 1024 * 1024))
)
# A PENDING import older than this no longer blocks its set version, so a job
# the worker never picks up can't hold the version forever.
REGISTRY_IMPORT_STALE_PENDING_SECONDS = int(
    os.getenv("REGISTRY_IMPORT_STALE_PENDING_SECONDS", str(60 * 60))
)
# pg_trgm word-similarity cut-off for fuzzy search (registry/search.py).
REGISTRY_TRIGRAM_THRESHOLD = float(os.getenv("REGISTRY_TRIGRAM_THRESHOLD", "0.5"))

# Port the import worker's /health server listens on. App Service sends its
# health checks to WEBSITES_PORT, so keep the two the same.
WORKER_HEALTH_PORT = int(
    os.getenv("WORKER_HEALTH_PORT", os.getenv("WEBSITES_PORT", "8000"))
)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.getenv("LOG_LEVEL", "INFO")},
}
