"""
SQL for the import steps and the worker's queue. Table names are Django's
defaults for app "registry".

Every write to a claimed job names its attempt (ImportJob.attempts, counted
by the claim): a job whose lease expired may have been claimed again, and the
earlier attempt must not then change it.
"""

# --- ImportJob ---------------------------------------------------------------

get_import_job_query = """
    SELECT id::text, status, origin_id, file_key, submitted_by_id, params, attempts
    FROM registry_importjob
    WHERE id = %(import_job_id)s
"""

# The load's publisher, and whether this attempt still holds the job.
get_import_job_submitter_query = """
    SELECT submitted_by_id, status, attempts
    FROM registry_importjob
    WHERE id = %(import_job_id)s
"""

set_import_job_issues_query = """
    UPDATE registry_importjob
    SET validation_issues = %(issues)s::jsonb
    WHERE id = %(import_job_id)s
"""

# Only the attempt running the job may fail it. RETURNING tells the caller
# whether this call did the update, so it cleans up once.
mark_import_job_failed_query = """
    UPDATE registry_importjob
    SET status = 'FAILED',
        error_message = %(error_message)s,
        -- the load's stats describe a set the failure removes
        stats = '{}'::jsonb,
        locked_until = NULL,
        finished_at = NOW()
    WHERE id = %(import_job_id)s AND status = 'RUNNING' AND attempts = %(attempt)s
    RETURNING id
"""

mark_import_job_succeeded_query = """
    UPDATE registry_importjob
    SET status = 'SUCCEEDED',
        error_message = '',
        locked_until = NULL,
        finished_at = NOW()
    WHERE id = %(import_job_id)s AND status = 'RUNNING' AND attempts = %(attempt)s
    RETURNING id
"""

# --- Vocabularies --------------------------------------------------------------

get_predicates_query = "SELECT predicate_id FROM registry_predicate"
get_justifications_query = "SELECT justification_id FROM registry_mappingjustification"
# Origins a job can have (seeded by the registry migrations)
get_origins_query = "SELECT id FROM registry_origin"

# The registry's CURIE prefixes (registry.models.Prefix)
get_prefixes_query = "SELECT prefix, namespace FROM registry_prefix"

# registry_license is the open-licence allowlist seeded by the API migrations
get_license_iri_query = """
    SELECT license_iri FROM registry_license WHERE id = %(license_id)s
"""

# The Licenses a new import may use, with the IRIs they're known by, to match
# a file's license IRI (full_validate_and_load_checks.match_license). Only the
# open allowlist: a retired License (kept, deprecated, because an existing set
# uses it) must not match. The API's upload check (registry.validation
# find_license) uses the same filter.
get_license_iris_query = """
    SELECT id, license_iri, see_also, is_deprecated FROM registry_license
    WHERE is_open AND NOT is_deprecated
"""

# The existing set a request adds a version to (validate_params).
get_series_set_uri_query = """
    SELECT set_uri FROM registry_mappingsetseries WHERE id = %(series_id)s
"""

# A set by its set_uri, with its owner (see
# full_validate_and_load_checks.set_owner_error).
get_series_by_uri_query = """
    SELECT id::text, source_system, source_ref, publisher_id
    FROM registry_mappingsetseries
    WHERE set_uri = %(set_uri)s
"""

# A new set, owned by the import that creates it. Run under lock_set_uri_query,
# so the conflict can only come from a set created outside the import.
insert_series_query = """
    INSERT INTO registry_mappingsetseries (
        id, set_uri, publisher_id, source_system, source_ref, source_url, created_at
    ) VALUES (
        %(id)s, %(set_uri)s, %(publisher_id)s, %(source_system)s, %(source_ref)s,
        %(source_url)s, NOW()
    )
    ON CONFLICT (set_uri) DO NOTHING
"""

# Versions of this set_uri from other imports, any status: a new version must
# be higher than all of them (see set_versions.py).
get_set_versions_query = """
    SELECT ms.set_version
    FROM registry_mappingset ms
    JOIN registry_mappingsetseries series ON series.id = ms.series_id
    WHERE series.set_uri = %(set_uri)s
        AND ms.import_job_id IS DISTINCT FROM %(import_job_id)s
"""

# --- Load (one transaction) ----------------------------------------------------

# Held until the load commits, so two imports of one set_uri can't both pass
# the version and owner checks before either inserts its set.
lock_set_uri_query = "SELECT pg_advisory_xact_lock(hashtextextended(%(set_uri)s, 0))"

# Undo an earlier attempt of this job that committed its load, so retries are
# idempotent. Mapping.mapping_set's CASCADE is Django-side only, so mappings are
# deleted first. Terms are shared between sets and are kept.
delete_job_mappings_query = """
    DELETE FROM registry_mapping
    WHERE mapping_set_id IN (
        SELECT id FROM registry_mappingset WHERE import_job_id = %(import_job_id)s
    )
"""
delete_job_mapping_sets_query = """
    DELETE FROM registry_mappingset WHERE import_job_id = %(import_job_id)s
"""

# The failure's version of delete_job_mapping_sets_query: also returns
# each deleted set's series, which may be left with no versions.
delete_failed_job_mapping_sets_query = """
    DELETE FROM registry_mappingset ms
    USING registry_mappingsetseries series
    WHERE ms.import_job_id = %(import_job_id)s AND series.id = ms.series_id
    RETURNING series.id::text, series.set_uri
"""

# A series the failed import created and left without versions: it would
# otherwise own its set_uri with nothing in it. Run under lock_set_uri_query,
# so an import loading a version into it can't be between its checks and commit.
delete_empty_series_query = """
    DELETE FROM registry_mappingsetseries series
    WHERE series.id = %(series_id)s
        AND NOT EXISTS (
            SELECT 1 FROM registry_mappingset ms WHERE ms.series_id = series.id
        )
"""

insert_mapping_set_query = """
    INSERT INTO registry_mappingset (
        id, series_id, set_version, title, description, license_id, origin_id,
        status_id, import_job_id, publisher_id, source_system, source_ref,
        source_url, sssom_version,
        creator_ids, publication_date, subject_source, subject_source_version,
        object_source, object_source_version, curie_map, extra_metadata,
        file_key, created_at, published_at
    ) VALUES (
        %(id)s, %(series_id)s, %(set_version)s, %(title)s, %(description)s,
        %(license_id)s, %(origin_id)s, 'DRAFT', %(import_job_id)s,
        %(publisher_id)s, %(source_system)s, %(source_ref)s, %(source_url)s,
        %(sssom_version)s, %(creator_ids)s::jsonb,
        %(publication_date)s, %(subject_source)s, %(subject_source_version)s,
        %(object_source)s, %(object_source_version)s, %(curie_map)s::jsonb,
        %(extra_metadata)s::jsonb, %(file_key)s, NOW(), NULL
    )
"""

# Dropped at the end of the load transaction.
create_staging_table_query = """
    CREATE TEMP TABLE registry_import_staging (
        row_no INTEGER NOT NULL,
        subject_iri TEXT NOT NULL,
        subject_label TEXT NOT NULL,
        subject_type TEXT NOT NULL,
        subject_category TEXT NOT NULL,
        subject_prefix TEXT NOT NULL,
        subject_ext_level TEXT NOT NULL,
        subject_ext_field TEXT NOT NULL,
        subject_ext_value TEXT NOT NULL,
        subject_source_version TEXT NOT NULL,
        predicate_id TEXT NOT NULL,
        predicate_modifier TEXT NOT NULL,
        object_iri TEXT NOT NULL,
        object_label TEXT NOT NULL,
        object_type TEXT NOT NULL,
        object_category TEXT NOT NULL,
        object_prefix TEXT NOT NULL,
        object_source_version TEXT NOT NULL,
        mapping_justification TEXT NOT NULL,
        mapping_cardinality TEXT NOT NULL,
        confidence DOUBLE PRECISION,
        author_ids JSONB NOT NULL,
        reviewer_ids JSONB NOT NULL,
        mapping_date DATE,
        comment TEXT NOT NULL,
        other TEXT NOT NULL,
        extra_metadata JSONB NOT NULL
    ) ON COMMIT DROP
"""

copy_staging_query = "COPY registry_import_staging ({columns}) FROM STDIN"

# Registers the prefixes the file's terms use. A name or namespace already
# registered is left alone; get_prefixes_by_name_query then shows whether it is
# bound as the file was validated against (another import may have registered
# it since). Sorted, so concurrent imports lock rows in the same order.
insert_prefixes_query = """
    INSERT INTO registry_prefix (prefix, namespace, created_at)
    SELECT prefix, namespace, NOW()
    FROM unnest(%(prefixes)s::text[], %(namespaces)s::text[]) AS p(prefix, namespace)
    ORDER BY prefix
    ON CONFLICT DO NOTHING
"""

get_prefixes_by_name_query = """
    SELECT prefix, namespace FROM registry_prefix WHERE prefix = ANY(%(prefixes)s)
"""

# New terms only; an existing term (same canonical_iri and kind) is reused as is.
# DISTINCT ON keeps the first row's label etc. for a term repeated in the file.
# Ordered by IRI so concurrent imports take row locks in the same order.
insert_subject_terms_query = """
    INSERT INTO registry_term (
        canonical_iri, label, type, category, prefix, kind, ext_term_level,
        ext_source_field, ext_source_value
    )
    SELECT DISTINCT ON (subject_iri)
        subject_iri, subject_label, subject_type, subject_category,
        subject_prefix, 'SUBJECT', subject_ext_level, subject_ext_field,
        subject_ext_value
    FROM registry_import_staging
    ORDER BY subject_iri, row_no
    ON CONFLICT (canonical_iri, kind) DO NOTHING
"""

insert_object_terms_query = """
    INSERT INTO registry_term (
        canonical_iri, label, type, category, prefix, kind, ext_term_level,
        ext_source_field, ext_source_value
    )
    SELECT DISTINCT ON (object_iri)
        object_iri, object_label, object_type, object_category, object_prefix,
        'OBJECT', '', '', ''
    FROM registry_import_staging
    ORDER BY object_iri, row_no
    ON CONFLICT (canonical_iri, kind) DO NOTHING
"""

insert_mappings_query = """
    INSERT INTO registry_mapping (
        mapping_set_id, subject_id, predicate_id, predicate_modifier, object_id,
        mapping_justification_id, mapping_cardinality, confidence, author_ids,
        reviewer_ids, mapping_date, comment, extra_metadata, other,
        subject_source_version, object_source_version
    )
    SELECT
        %(mapping_set_id)s, subject_term.id, staging.predicate_id,
        staging.predicate_modifier, object_term.id, staging.mapping_justification,
        staging.mapping_cardinality, staging.confidence, staging.author_ids,
        staging.reviewer_ids, staging.mapping_date, staging.comment,
        staging.extra_metadata, staging.other, staging.subject_source_version,
        staging.object_source_version
    FROM registry_import_staging AS staging
    JOIN registry_term AS subject_term
        ON subject_term.canonical_iri = staging.subject_iri
        AND subject_term.kind = 'SUBJECT'
    JOIN registry_term AS object_term
        ON object_term.canonical_iri = staging.object_iri
        AND object_term.kind = 'OBJECT'
    ORDER BY staging.row_no
"""

set_import_job_stats_query = """
    UPDATE registry_importjob SET stats = %(stats)s::jsonb WHERE id = %(import_job_id)s
"""

# --- Finalize -------------------------------------------------------------------

publish_mapping_set_query = """
    UPDATE registry_mappingset
    SET status_id = %(status)s,
        published_at = CASE WHEN %(status)s = 'PUBLISHED' THEN NOW() ELSE NULL END
    WHERE import_job_id = %(import_job_id)s
    RETURNING id::text, series_id::text, title
"""
