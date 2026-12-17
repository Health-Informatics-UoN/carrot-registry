from django.urls import path

from registry import integration_views, views

urlpatterns = [
    # Read: discovery, search, filter
    path("licenses/", views.LicenseListView.as_view(), name="registry-license-list"),
    path(
        "mapping-sets/",
        views.MappingSetListView.as_view(),
        name="registry-mapping-set-list",
    ),
    # A mapping set (series) and its versions. The series id is the uuid of a
    # Carrot set_uri, so {CARROT_MAPPING_SET_NAMESPACE}{uuid} resolves here.
    path(
        "mapping-sets/<uuid:series_pk>/",
        views.MappingSetSeriesDetailView.as_view(),
        name="registry-mapping-set-series-detail",
    ),
    path(
        "mapping-sets/<uuid:series_pk>/versions/<uuid:pk>/",
        views.MappingSetDetailView.as_view(),
        name="registry-mapping-set-detail",
    ),
    path(
        "mapping-sets/<uuid:series_pk>/versions/<uuid:pk>/download/",
        views.MappingSetDownloadView.as_view(),
        name="registry-mapping-set-download",
    ),
    path(
        "mapping-sets/<uuid:series_pk>/versions/<uuid:pk>/mappings/",
        views.MappingSetMappingsView.as_view(),
        name="registry-mapping-set-mappings",
    ),
    path("mappings/", views.MappingListView.as_view(), name="registry-mapping-list"),
    path(
        "mappings/<int:pk>/",
        views.MappingDetailView.as_view(),
        name="registry-mapping-detail",
    ),
    path("terms/", views.TermListView.as_view(), name="registry-term-list"),
    path(
        "terms/<int:pk>/", views.TermDetailView.as_view(), name="registry-term-detail"
    ),
    path(
        "terms/<int:pk>/mappings/",
        views.TermMappingsView.as_view(),
        name="registry-term-mappings",
    ),
    path(
        "predicates/",
        views.PredicateListView.as_view(),
        name="registry-predicate-list",
    ),
    path(
        "justifications/",
        views.MappingJustificationListView.as_view(),
        name="registry-justification-list",
    ),
    # Write
    path("imports/", views.SSSOMImportView.as_view(), name="registry-import-list"),
    path(
        "imports/validate/",
        views.ImportValidateView.as_view(),
        name="registry-import-validate",
    ),
    path(
        "imports/<uuid:pk>/",
        views.ImportJobDetailView.as_view(),
        name="registry-import-detail",
    ),
    path(
        "mapping-sets/<uuid:series_pk>/versions/<uuid:pk>/publish/",
        views.MappingSetPublishView.as_view(),
        name="registry-mapping-set-publish",
    ),
    path(
        "mapping-sets/<uuid:series_pk>/versions/<uuid:pk>/withdraw/",
        views.MappingSetWithdrawView.as_view(),
        name="registry-mapping-set-withdraw",
    ),
    # For other systems' service accounts (Mapper): see integration_views.
    path(
        "integrations/series/",
        integration_views.IntegrationSeriesView.as_view(),
        name="registry-integration-series",
    ),
    path(
        "integrations/imports/",
        integration_views.IntegrationImportView.as_view(),
        name="registry-integration-import-list",
    ),
    path(
        "integrations/imports/<uuid:pk>/",
        integration_views.IntegrationImportDetailView.as_view(),
        name="registry-integration-import-detail",
    ),
    path(
        "integrations/versions/<uuid:pk>/publish/",
        integration_views.IntegrationVersionPublishView.as_view(),
        name="registry-integration-version-publish",
    ),
    path(
        "integrations/versions/<uuid:pk>/withdraw/",
        integration_views.IntegrationVersionWithdrawView.as_view(),
        name="registry-integration-version-withdraw",
    ),
]
