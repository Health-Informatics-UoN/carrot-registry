from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from accounts.models import PublisherKind
from registry.import_helpers import job_set_identity
from registry.models import (
    REGISTRY_TERMS_VERSION,
    ImportJob,
    ImportJobStatus,
    License,
    Mapping,
    MappingJustification,
    MappingSet,
    MappingSetSeries,
    Predicate,
    Status,
    Term,
)
from registry.permissions import can_manage_version, owns_series
from registry.versions import ReleaseType


class LicenseSerializer(serializers.ModelSerializer):
    """
    Expose licence metadata used when
    selecting a registry licence.
    """

    class Meta:
        model = License
        fields = ["id", "license_iri", "label", "is_open", "is_deprecated"]


class RegistryTermsSerializer(serializers.Serializer):
    """
    The publisher's acceptance of the Registry Terms, which every way of
    publishing to the registry requires and records on the ImportJob.
    """

    accept_terms = serializers.BooleanField(
        help_text=(
            "Must be true: the publisher accepts the Carrot Mapping Registry "
            "Terms (/registry/terms). Recorded on the import job."
        ),
    )
    terms_version = serializers.CharField()

    def validate_accept_terms(self, value: bool) -> bool:
        if value is not True:
            raise serializers.ValidationError(
                "You must accept the Carrot Mapping Registry Terms "
                "(/registry/terms) to publish."
            )
        return value

    def validate_terms_version(self, value: str) -> str:
        if value != REGISTRY_TERMS_VERSION:
            raise serializers.ValidationError(
                "The Registry Terms have changed. Reload the page and review them before publishing."
            )
        return value


class ActingPublisherSerializer(serializers.Serializer):
    """The other system's user a service account publishes for."""

    username = serializers.CharField(max_length=255)
    display_name = serializers.CharField(
        max_length=255, required=False, allow_blank=True, default=""
    )
    orcid = serializers.CharField(
        max_length=64, required=False, allow_blank=True, default=""
    )


class IntegrationPublishSerializer(RegistryTermsSerializer):
    """
    A file another system (Mapper) built from one of its records (a scan
    report), to publish as the next version of that record's mapping set.
    Sent as multipart/form-data; ``publisher`` is a JSON-encoded object.
    """

    file = serializers.FileField(help_text="The SSSOM/TSV file to import.")
    source_ref = serializers.UUIDField(
        help_text="The record's uuid (a Mapper scan report's uuid). The set's "
        "id is https://carrot.ac.uk/registry/mapping-sets/{source_ref}."
    )
    source_url = serializers.URLField(
        max_length=1000,
        required=False,
        allow_blank=True,
        default="",
        help_text="Link to the record in the other system.",
    )
    publisher = serializers.JSONField(
        binary=True,
        help_text='JSON: {"username": ..., "display_name": ..., "orcid": ...}, '
        "the user the set is recorded as published by.",
    )
    title = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        default="",
        help_text=(
            "Required for the first publish; when blank, later versions keep "
            "the set's first version's title."
        ),
    )
    release_type = serializers.ChoiceField(
        choices=ReleaseType.choices,
        help_text=(
            "Kind of release; the version is the next SemVer of this kind after "
            "the set's highest version (1.0.0 for the first publish)."
        ),
    )
    license = serializers.PrimaryKeyRelatedField(
        queryset=License.objects.filter(is_deprecated=False)
    )
    description = serializers.CharField(required=False, allow_blank=True, default="")
    status = serializers.ChoiceField(
        choices=[Status.DRAFT, Status.PUBLISHED],
        default=Status.PUBLISHED,
        help_text="Status of the mapping set once the import succeeds.",
    )

    def validate_publisher(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Must be a JSON object.")
        publisher = ActingPublisherSerializer(data=value)
        publisher.is_valid(raise_exception=True)
        return publisher.validated_data


class IntegrationActSerializer(serializers.Serializer):
    """A status change another system makes for one of its users."""

    acting_username = serializers.CharField(
        max_length=255, help_text="The other system's user making the change."
    )


class IntegrationWithdrawSerializer(IntegrationActSerializer):
    reason = serializers.CharField(
        max_length=2000,
        help_text="Why the set is withdrawn; shown with the set.",
    )


class MappingSetWithdrawSerializer(serializers.Serializer):
    reason = serializers.CharField(
        max_length=2000,
        help_text="Why the set is withdrawn; shown with the set.",
    )


UPLOAD_STATUS_CHOICES = [Status.DRAFT, Status.PUBLISHED]


class RegistryUploadCheckSerializer(serializers.Serializer):
    """
    An SSSOM file to check without importing it (POST imports/validate/). The
    file must carry its own metadata: fields here are the only request
    options, and anything else is refused rather than ignored. The terms fields
    of an upload are accepted and ignored, so a client can send the same form.
    """

    file = serializers.FileField(allow_empty_file=True)
    status = serializers.ChoiceField(
        choices=UPLOAD_STATUS_CHOICES,
        default=Status.PUBLISHED,
        help_text="The set's status once the import succeeds.",
    )
    ignored_fields = frozenset({"accept_terms", "terms_version"})

    def validate(self, attrs):
        unsupported = set(self.initial_data) - set(self.fields) - self.ignored_fields
        if unsupported:
            raise serializers.ValidationError(
                {name: "This option is not supported." for name in unsupported}
            )
        return attrs


class RegistryUploadSerializer(RegistryTermsSerializer, RegistryUploadCheckSerializer):
    """
    An SSSOM upload (POST imports/): the file, its status once imported, and
    the uploader's acceptance of the Registry Terms. The terms are the
    uploader's consent, not a description of the set, so they come from the
    request; everything else comes from the file.
    """

    ignored_fields = frozenset()


class ValidationIssueSerializer(serializers.Serializer):
    level = serializers.ChoiceField(choices=["error", "warning"])
    code = serializers.CharField()
    message = serializers.CharField()
    line = serializers.IntegerField(required=False)
    column = serializers.CharField(required=False)


class RegistryUploadValidationSerializer(serializers.Serializer):
    valid = serializers.BooleanField()
    issues = ValidationIssueSerializer(many=True)
    set_uri = serializers.CharField()
    set_version = serializers.CharField()
    title = serializers.CharField()
    license = serializers.CharField(
        allow_null=True,
        help_text="The registry License the file's licence matched; null when "
        "it is missing or matched none (see the license_not_allowed issue).",
    )
    description = serializers.CharField(allow_blank=True)


class RegistryUploadAcceptedSerializer(serializers.Serializer):
    import_job_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=ImportJobStatus.choices)
    set_uri = serializers.CharField(allow_blank=True)
    set_version = serializers.CharField()
    issues = ValidationIssueSerializer(many=True)


class RegistryImportAcceptedSerializer(serializers.Serializer):
    import_job_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=ImportJobStatus.choices)
    set_uri = serializers.CharField()
    set_version = serializers.CharField()


class NextVersionsSerializer(serializers.Serializer):
    major = serializers.CharField()
    minor = serializers.CharField()
    patch = serializers.CharField()


class RegistryPublishJobSerializer(serializers.Serializer):
    """
    A publish job's progress. error_message is omitted: the other system
    polls imports/{id}/ for it.

    series and mapping_set identify the version the job loaded, so a client
    can link to it; both are null until the import has created it.
    """

    import_job_id = serializers.UUIDField(source="id")
    status = serializers.ChoiceField(choices=ImportJobStatus.choices)
    set_version = serializers.CharField(source="params.overrides.set_version")
    series = serializers.SerializerMethodField()
    mapping_set = serializers.SerializerMethodField()

    @staticmethod
    def _loaded_set(job: ImportJob) -> MappingSet | None:
        # Cached on the job, as both fields read it.
        if not hasattr(job, "_loaded_set"):
            job._loaded_set = job.mapping_sets.only("pk", "series_id").first()
        return job._loaded_set

    @extend_schema_field(OpenApiTypes.UUID)
    def get_series(self, obj) -> str | None:
        loaded = self._loaded_set(obj)
        return str(loaded.series_id) if loaded else None

    @extend_schema_field(OpenApiTypes.UUID)
    def get_mapping_set(self, obj) -> str | None:
        loaded = self._loaded_set(obj)
        return str(loaded.pk) if loaded else None


class RegistryPublishVersionsSerializer(serializers.Serializer):
    """
    A record's mapping set's highest version, the next one per release type,
    and its latest publish job (the in-flight one, else the last to finish).
    """

    series_id = serializers.UUIDField(allow_null=True)
    latest_version = serializers.CharField(allow_null=True)
    next_versions = NextVersionsSerializer()
    latest_job = RegistryPublishJobSerializer(allow_null=True)


# ---------------------------------------------------------------------------
# Read: vocabularies
# ---------------------------------------------------------------------------


class PredicateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Predicate
        fields = ["predicate_id", "label", "description", "is_recommended"]


class MappingJustificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = MappingJustification
        fields = ["justification_id", "label", "description"]


# ---------------------------------------------------------------------------
# Read: terms, mapping sets, mappings
# ---------------------------------------------------------------------------


class TermSerializer(serializers.ModelSerializer):
    class Meta:
        model = Term
        fields = [
            "id",
            "canonical_iri",
            "label",
            "kind",
            "prefix",
            "type",
            "category",
            "ext_term_level",
            "ext_source_field",
            "ext_source_value",
        ]


def publisher_name(mapping_set) -> str | None:
    """Display name of who published a set: their name, else username."""
    publisher = mapping_set.publisher
    if publisher is None:
        return None
    return publisher.name


class PublisherDetailSerializer(serializers.Serializer):
    """
    Who published a set, with enough to tell apart two publishers of the same
    name: a CR account and a user of another system (e.g. a Mapper user
    publishing through Mapper) are different publishers, even when their
    names match.
    """

    name = serializers.CharField(read_only=True)
    kind = serializers.ChoiceField(choices=PublisherKind.choices, read_only=True)
    source_system = serializers.CharField(
        read_only=True,
        help_text="EXTERNAL only: the system that published for the user, "
        'e.g. "mapper-central". Blank for a CR account.',
    )
    orcid = serializers.CharField(read_only=True)


def publisher_detail(mapping_set) -> dict | None:
    publisher = mapping_set.publisher
    if publisher is None:
        return None
    return PublisherDetailSerializer(publisher).data


class MappingSetBriefSerializer(serializers.ModelSerializer):
    status = serializers.CharField(source="status_id")
    series = serializers.UUIDField(source="series_id", read_only=True)
    set_uri = serializers.CharField(source="series.set_uri", read_only=True)
    license = serializers.CharField(source="license_id", allow_null=True)
    publisher = serializers.SerializerMethodField()
    publisher_detail = serializers.SerializerMethodField()

    class Meta:
        model = MappingSet
        fields = [
            "id",
            "series",
            "set_uri",
            "set_version",
            "title",
            "status",
            "license",
            "publisher",
            "publisher_detail",
            "subject_source_version",
            "object_source",
            "object_source_version",
            "published_at",
        ]

    def get_publisher(self, obj) -> str | None:
        return publisher_name(obj)

    @extend_schema_field(PublisherDetailSerializer(allow_null=True))
    def get_publisher_detail(self, obj) -> dict | None:
        return publisher_detail(obj)


class MappingSetSeriesSerializer(serializers.ModelSerializer):
    """A mapping set and the versions of it the caller may see, newest first."""

    versions = serializers.SerializerMethodField()
    can_add_version = serializers.SerializerMethodField(
        help_text="Whether the caller owns the set, so may add versions to it. "
        "Registry admins and other versions' publishers may not."
    )

    class Meta:
        model = MappingSetSeries
        fields = [
            "id",
            "set_uri",
            "source_system",
            "source_ref",
            "source_url",
            "created_at",
            "versions",
            "can_add_version",
        ]

    def get_can_add_version(self, obj) -> bool:
        # The rule the upload check's set_uri_not_owned enforces.
        request = self.context.get("request")
        user = getattr(request, "user", None)
        return bool(user and user.is_authenticated and owns_series(user, obj))

    def get_versions(self, obj) -> list[dict]:
        # Set by the view: only the versions the caller may see.
        return MappingSetBriefSerializer(obj.visible_versions, many=True).data


class ImportJobSerializer(serializers.ModelSerializer):
    """A registry import's progress, for its submitter to poll."""

    origin = serializers.CharField(source="origin_id")
    set_uri = serializers.SerializerMethodField(help_text="The set being imported.")
    set_version = serializers.SerializerMethodField()
    mapping_set = serializers.SerializerMethodField()

    class Meta:
        model = ImportJob
        fields = [
            "id",
            "status",
            "origin",
            "set_uri",
            "set_version",
            "validation_issues",
            "error_message",
            "stats",
            "mapping_set",
            "created_at",
            "started_at",
            "finished_at",
        ]

    def _finished_set(self, job):
        if job.status != ImportJobStatus.SUCCEEDED:
            return None
        mapping_sets = job.mapping_sets.all()
        return mapping_sets[0] if mapping_sets else None

    def get_set_uri(self, job) -> str:
        mapping_set = self._finished_set(job)
        if mapping_set is not None:
            return mapping_set.series.set_uri
        return job_set_identity(job)[0]

    def get_set_version(self, job) -> str:
        mapping_set = self._finished_set(job)
        if mapping_set is not None:
            return mapping_set.set_version
        return job_set_identity(job)[1]

    @extend_schema_field(MappingSetBriefSerializer(allow_null=True))
    def get_mapping_set(self, job):
        # Until the job succeeds, any set it has loaded is not finished.
        if job.status != ImportJobStatus.SUCCEEDED:
            return None
        mapping_sets = job.mapping_sets.all()
        if not mapping_sets:
            return None
        return MappingSetBriefSerializer(mapping_sets[0]).data


class MappingSetListSerializer(serializers.ModelSerializer):
    status = serializers.CharField(source="status_id")
    series = serializers.UUIDField(source="series_id", read_only=True)
    set_uri = serializers.CharField(source="series.set_uri", read_only=True)
    origin = serializers.CharField(source="origin_id")
    license = serializers.CharField(source="license_id", allow_null=True)
    publisher = serializers.SerializerMethodField()
    publisher_detail = serializers.SerializerMethodField()
    mapping_count = serializers.IntegerField(read_only=True)
    version_count = serializers.IntegerField(read_only=True, required=False)

    class Meta:
        model = MappingSet
        fields = [
            "id",
            "series",
            "set_uri",
            "set_version",
            "title",
            "description",
            "status",
            "origin",
            "license",
            "subject_source",
            "subject_source_version",
            "object_source",
            "object_source_version",
            "creator_ids",
            "publication_date",
            "created_at",
            "published_at",
            "publisher",
            "publisher_detail",
            "mapping_count",
            "version_count",
        ]

    def get_publisher(self, obj) -> str | None:
        return publisher_name(obj)

    @extend_schema_field(PublisherDetailSerializer(allow_null=True))
    def get_publisher_detail(self, obj) -> dict | None:
        return publisher_detail(obj)


class ImportProvenanceSerializer(serializers.ModelSerializer):
    class Meta:
        model = ImportJob
        fields = ["id", "status", "origin", "started_at", "finished_at", "stats"]


class MappingSetDetailSerializer(MappingSetListSerializer):
    import_job = ImportProvenanceSerializer(allow_null=True)
    subject_count = serializers.IntegerField(read_only=True)
    object_count = serializers.IntegerField(read_only=True)
    has_file = serializers.SerializerMethodField()
    can_manage = serializers.SerializerMethodField(
        help_text="Whether the caller may publish or withdraw this version."
    )

    class Meta(MappingSetListSerializer.Meta):
        fields = MappingSetListSerializer.Meta.fields + [
            "sssom_version",
            "curie_map",
            "extra_metadata",
            "withdrawn_at",
            "withdrawal_reason",
            "import_job",
            "source_system",
            "source_ref",
            "source_url",
            "subject_count",
            "object_count",
            "has_file",
            "can_manage",
        ]

    def get_has_file(self, obj) -> bool:
        return bool(obj.file_key)

    def get_can_manage(self, obj) -> bool:
        request = self.context.get("request")
        return bool(request) and can_manage_version(request.user, obj)


class MappingSerializer(serializers.ModelSerializer):
    subject = TermSerializer()
    predicate = serializers.CharField(source="predicate_id")
    predicate_label = serializers.CharField(source="predicate.label", read_only=True)
    object = TermSerializer()
    mapping_justification = serializers.CharField(source="mapping_justification_id")
    mapping_justification_label = serializers.CharField(
        source="mapping_justification.label", read_only=True
    )
    mapping_set = MappingSetBriefSerializer()

    class Meta:
        model = Mapping
        fields = [
            "id",
            "mapping_set",
            "subject",
            "predicate",
            "predicate_label",
            "predicate_modifier",
            "object",
            "mapping_justification",
            "mapping_justification_label",
            "mapping_cardinality",
            "confidence",
            "author_ids",
            "author_labels",
            "creator_ids",
            "creator_labels",
            "reviewer_ids",
            "mapping_date",
            "publication_date",
            "mapping_source",
            "mapping_provider",
            "subject_source_version",
            "object_source_version",
            "comment",
            "extra_metadata",
            "other",
        ]
