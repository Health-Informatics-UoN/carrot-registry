from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from health import views

urlpatterns = [
    path("health", views.health, name="health"),
    path("health/deps", views.health_deps, name="health-deps"),
    path("api/v2/registry/", include("registry.urls")),
    path("api/v2/schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "api/v2/swagger-ui/",
        SpectacularSwaggerView.as_view(url_name="schema"),
        name="swagger-ui",
    ),
]
