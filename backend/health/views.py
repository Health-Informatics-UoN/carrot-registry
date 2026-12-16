from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from health.checks import run_checks


def version_info() -> dict[str, str]:
    return {"version": settings.APP_VERSION, "commit": settings.GIT_SHA}


@require_GET
def health(request):
    """Liveness: the process is up. App Service polls this, so it must not
    depend on anything else, or a database blip would restart every instance."""
    return JsonResponse({"status": "ok", **version_info()})


@require_GET
def health_deps(request):
    """Readiness: CR can reach Postgres, blob storage and the Keycloak JWKS.
    Returns 503 if any of them fails; the reason is in the logs."""
    checks = run_checks()
    healthy = all(checks.values())
    return JsonResponse(
        {"status": "ok" if healthy else "fail", "checks": checks, **version_info()},
        status=200 if healthy else 503,
    )
