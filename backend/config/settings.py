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
    "django.contrib.auth",
    "health",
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
KEYCLOAK_ISSUER = os.getenv("KEYCLOAK_ISSUER", "").rstrip("/")
KEYCLOAK_AUDIENCE = os.getenv("KEYCLOAK_AUDIENCE", "cr-api")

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
