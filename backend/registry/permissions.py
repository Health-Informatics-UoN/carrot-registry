"""
Who may see, and change the status of, registry content.

Reads are public. What a caller may see depends on the set's status:

- PUBLISHED: everyone, and listed/searched by default.
- WITHDRAWN: everyone, by id or with an explicit ``status`` filter; hidden
  from default listings and from cross-set search.
- DRAFT: its publisher (who submitted the import), the owner of its mapping
  set (MappingSetSeries.publisher), and registry admins (realm role cr-admin).

Callers own publishers as accounts.principals.owned_publishers says: a person
their own, a Mapper service account those of its users.

Cross-set endpoints (``mappings/``, ``terms/``) only ever cover PUBLISHED
sets, so search results never point at withdrawn or draft content.

The status of a version (publish, withdraw) can be changed by the same users
who may see its drafts: CanManageMappingSetVersion.
"""

from accounts.principals import is_registry_admin, owned_publishers
from django.db.models import Exists, OuterRef, Q, QuerySet
from rest_framework.permissions import BasePermission

from registry.models import (
    ImportJob,
    Mapping,
    MappingSet,
    MappingSetSeries,
    Status,
    Term,
)


def owns_set_or_version(user) -> Q:
    """MappingSets ``user`` published, submitted or whose mapping set they own."""
    owned = owned_publishers(user)
    return (
        Q(import_job__submitted_by__in=owned)
        | Q(publisher__in=owned)
        | Q(series__publisher__in=owned)
    )


def can_manage_version(user, mapping_set: MappingSet) -> bool:
    """A registry admin, the version's publisher, or its mapping set's owner."""
    if is_registry_admin(user):
        return True
    if not (user and user.is_authenticated):
        return False
    return (
        owned_publishers(user)
        .filter(pk__in=[mapping_set.publisher_id, mapping_set.series.publisher_id])
        .exists()
    )


def owns_series(user, series: MappingSetSeries) -> bool:
    """Whether ``user`` owns the mapping set, so may add versions to it."""
    return (
        series.publisher_id is not None
        and owned_publishers(user).filter(pk=series.publisher_id).exists()
    )


class CanManageMappingSetVersion(BasePermission):
    """For a MappingSet (one version): see can_manage_version."""

    def has_object_permission(self, request, view, obj) -> bool:
        return can_manage_version(request.user, obj)


def visible_mapping_sets(user) -> QuerySet[MappingSet]:
    """Every set ``user`` may resolve by id (any status they are allowed)."""
    qs = MappingSet.objects.all()
    if is_registry_admin(user):
        return qs

    visible = Q(status_id__in=[Status.PUBLISHED, Status.WITHDRAWN])
    if user and user.is_authenticated:
        # The publisher is the import's submitter, copied so it outlives the job.
        visible |= owns_set_or_version(user)
    return qs.filter(visible)


def visible_import_jobs(user) -> QuerySet[ImportJob]:
    """The import jobs ``user`` may read: their own, or any for registry admins."""
    qs = ImportJob.objects.all()
    if is_registry_admin(user):
        return qs
    if user and user.is_authenticated:
        return qs.filter(submitted_by__in=owned_publishers(user))
    return qs.none()


def visible_series(user) -> QuerySet[MappingSetSeries]:
    """Every series with at least one version ``user`` may see."""
    return MappingSetSeries.objects.filter(
        Exists(visible_mapping_sets(user).filter(series=OuterRef("pk")))
    )


def published_mappings() -> QuerySet[Mapping]:
    return Mapping.objects.filter(mapping_set__status_id=Status.PUBLISHED)


def published_terms() -> QuerySet[Term]:
    """Terms used by at least one mapping in a PUBLISHED set."""
    published = published_mappings()
    return Term.objects.filter(
        Exists(published.filter(subject=OuterRef("pk")))
        | Exists(published.filter(object=OuterRef("pk")))
    )
