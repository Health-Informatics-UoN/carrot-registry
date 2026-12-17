"""
Endpoints for other systems' service accounts (integrations/).

Mapper publishes its scan reports here with its Keycloak service account
(mapper-<instance>, with the cr-api client role publish-on-behalf), naming the
Mapper user it acts for. Mapper checks that user may change the scan report
before it calls; CR records the user as an EXTERNAL Publisher and lets the
service account manage every set it published (accounts.principals).
"""

from accounts.permissions import IsPublishingClient
from accounts.principals import acting_publisher
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.generics import GenericAPIView, RetrieveAPIView
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from registry.models import ImportJob
from registry.permissions import CanManageMappingSetVersion, visible_mapping_sets
from registry.serializers import (
    ImportJobSerializer,
    IntegrationActSerializer,
    IntegrationPublishSerializer,
    IntegrationWithdrawSerializer,
    MappingSetDetailSerializer,
    RegistryImportAcceptedSerializer,
    RegistryPublishVersionsSerializer,
)
from registry.services import (
    next_versions,
    publish_mapping_set,
    submit_direct_publish,
    withdraw_mapping_set,
)
from registry.views import _count_mappings


class IntegrationView(GenericAPIView):
    permission_classes = [IsPublishingClient]


class _SourceRefSerializer(serializers.Serializer):
    source_ref = serializers.UUIDField()


class IntegrationSeriesView(IntegrationView):
    """
    The mapping set published from a record (?source_ref=<scan report uuid>):
    its latest version, the version each release type would publish, and the
    record's latest publish job.
    """

    http_method_names = ["get"]

    @extend_schema(
        parameters=[
            OpenApiParameter("source_ref", str, required=True, description="uuid")
        ],
        responses={200: RegistryPublishVersionsSerializer},
    )
    def get(self, request, *args, **kwargs):
        query = _SourceRefSerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        return Response(
            RegistryPublishVersionsSerializer(
                next_versions(request.user, query.validated_data["source_ref"])
            ).data
        )


class IntegrationImportView(IntegrationView):
    """
    Publish a file built from a record as the next version of its mapping set.

    Returns 202 with the job to poll at integrations/imports/{id}/, or 200 with
    the job already under way when this exact publish is repeated.
    """

    serializer_class = IntegrationPublishSerializer
    parser_classes = [MultiPartParser]
    http_method_names = ["post"]

    @extend_schema(
        request={"multipart/form-data": IntegrationPublishSerializer},
        responses={
            200: RegistryImportAcceptedSerializer,
            202: RegistryImportAcceptedSerializer,
            409: OpenApiResponse(description="The version can't be published."),
            503: OpenApiResponse(description="The import could not be started."),
        },
    )
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        job, created = submit_direct_publish(request.user, data["file"], data)
        overrides = job.params["overrides"]
        return Response(
            RegistryImportAcceptedSerializer(
                {
                    "import_job_id": job.id,
                    "status": job.status,
                    "set_uri": overrides["set_uri"],
                    "set_version": overrides["set_version"],
                }
            ).data,
            status=status.HTTP_202_ACCEPTED if created else status.HTTP_200_OK,
        )


class IntegrationImportDetailView(RetrieveAPIView):
    """One of the service account's imports, for polling after a publish."""

    serializer_class = ImportJobSerializer
    permission_classes = [IsPublishingClient]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return ImportJob.objects.none()
        return ImportJob.objects.filter(
            submitted_by__source_system=self.request.user.client_id
        ).prefetch_related("mapping_sets__series")


class IntegrationVersionStatusView(IntegrationView):
    """
    Base for publishing or withdrawing a version of a set the service account
    published. 404 if it can't see the version, 403 if it can't manage it.
    """

    permission_classes = [IsPublishingClient, CanManageMappingSetVersion]
    serializer_class = MappingSetDetailSerializer
    http_method_names = ["post"]

    def get_queryset(self):
        return (
            visible_mapping_sets(self.request.user)
            .select_related("series", "publisher", "import_job")
            .annotate(
                mapping_count=_count_mappings(),
                subject_count=_count_mappings("subject", distinct=True),
                object_count=_count_mappings("object", distinct=True),
            )
        )

    def updated_response(self) -> Response:
        return Response(
            self.get_serializer(self.get_queryset().get(pk=self.kwargs["pk"])).data
        )


class IntegrationVersionPublishView(IntegrationVersionStatusView):
    """Publish a draft version."""

    @extend_schema(
        request=IntegrationActSerializer,
        responses={
            200: MappingSetDetailSerializer,
            409: OpenApiResponse(
                description="Not a draft, or its import has not finished."
            ),
        },
    )
    def post(self, request, *args, **kwargs):
        mapping_set = self.get_object()
        body = IntegrationActSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        actor = acting_publisher(request.user, body.validated_data["acting_username"])
        publish_mapping_set(mapping_set.pk, actor)
        return self.updated_response()


class IntegrationVersionWithdrawView(IntegrationVersionStatusView):
    """Withdraw a published version, recording the acting user."""

    @extend_schema(
        request=IntegrationWithdrawSerializer,
        responses={
            200: MappingSetDetailSerializer,
            409: OpenApiResponse(
                description="Not published, or its import has not finished."
            ),
        },
    )
    def post(self, request, *args, **kwargs):
        mapping_set = self.get_object()
        body = IntegrationWithdrawSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        actor = acting_publisher(request.user, body.validated_data["acting_username"])
        withdraw_mapping_set(mapping_set.pk, actor, body.validated_data["reason"])
        return self.updated_response()
