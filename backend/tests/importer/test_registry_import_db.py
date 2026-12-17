"""
The import steps, the worker and its queue against the test database (the
registry's migrations applied), with fake storage.

The steps and the queue use connections of their own (importer.db), so these
tests commit rather than run inside Django's per-test transaction. Each test
creates its own rows (with unique ids and CURIE prefixes) and deletes them
afterwards; nothing else in the database is touched.
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from contextlib import closing
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest
from azure.core.exceptions import ResourceNotFoundError
from importer import db, queue, runner
from importer.steps import full_validate_and_load, queries
from importer.steps.finalize import finalize
from importer.steps.full_validate_and_load_checks import (
    CARROT_MAPPING_SET_NAMESPACE,
    LicenseRow,
    Vocabulary,
    build_import,
    match_license,
)
from importer.steps.full_validate_and_load_db import LoadError, load_plan
from importer.steps.full_validate_and_load_parse import parse_sssom
from importer.steps.helpers import ImportFailed
from importer.steps.on_failure import INTERNAL_ERROR_MESSAGE, fail_job
from importer.steps.validate_params import validate_params
from importer.worker import TIMEOUT_MESSAGE, Running, Worker, start_child
from psycopg.types.json import Jsonb
from registry.import_helpers import IMPORT_NOT_STARTED

# What SSSOM files usually cite, and how the registry stores it. CC-BY-4.0 isn't
# on the seeded allowlist; the cc_by_license fixture adds it for these tests.
CC_BY = "https://creativecommons.org/licenses/by/4.0/"
SPDX_CC_BY = "https://spdx.org/licenses/CC-BY-4.0"

DIRECT = "CARROT_DIRECT_PUBLISH"
# A Mapper service client (the source_system of its publishes)
MAPPER = "mapper-test"


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


# Sets up the test database. Each test also runs in a transaction on Django's
# connection, but nothing here writes through it.
pytestmark = pytest.mark.django_db


@pytest.fixture
def conn():
    """A connection to the test database, committing like the importer does."""
    with closing(db.connect()) as connection:
        assert connection.info.dbname.startswith("test_"), connection.info.dbname
        yield connection


def _dummy(data_type: str):
    if "timestamp" in data_type:
        return datetime.now(UTC)
    if data_type == "date":
        return date(1970, 1, 1)
    if data_type == "boolean":
        return False
    if data_type in ("integer", "bigint", "smallint"):
        return 0
    if data_type == "uuid":
        return uuid.uuid4()
    return "x"


def insert(cursor, table_name: str, /, returning: str | None = "id", **values):
    """
    Insert a row, filling other required columns with dummy values. Returns
    the ``returning`` column. ``table_name`` may be schema-qualified.
    """
    schema, _, table = table_name.rpartition(".")
    cursor.execute(
        """
        SELECT column_name, data_type FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s AND is_nullable = 'NO'
            AND column_default IS NULL AND is_identity = 'NO'
        """,
        (schema or "public", table),
    )
    for column, data_type in cursor.fetchall():
        values.setdefault(column, _dummy(data_type))
    columns = ", ".join(f'"{c}"' for c in values)
    placeholders = ", ".join(["%s"] * len(values))
    sql = f"INSERT INTO {table_name} ({columns}) VALUES ({placeholders})"
    cursor.execute(
        sql + (f" RETURNING {returning}" if returning else ""), list(values.values())
    )
    return cursor.fetchone()[0] if returning else None


class Cleanup:
    """Rows a test created, deleted in a safe order afterwards."""

    def __init__(self, connection):
        self.conn = connection
        self.jobs: list[str] = []
        self.prefixes: list[str] = []
        self.terms: set[str] = set()
        self.publishers: list[int] = []
        self.accounts: list[int] = []

    def run(self):
        self.conn.rollback()
        with self.conn.cursor() as cursor:
            for job in self.jobs:
                cursor.execute(
                    queries.delete_job_mappings_query, {"import_job_id": job}
                )
                cursor.execute(
                    queries.delete_job_mapping_sets_query, {"import_job_id": job}
                )
                cursor.execute("DELETE FROM registry_importjob WHERE id = %s", (job,))
            # The series the tests' publishers created, now empty
            cursor.execute(
                """
                DELETE FROM registry_mappingsetseries s
                WHERE s.publisher_id = ANY(%s)
                    AND NOT EXISTS (
                        SELECT 1 FROM registry_mappingset ms WHERE ms.series_id = s.id
                    )
                """,
                (self.publishers,),
            )
            cursor.execute(
                "DELETE FROM registry_term WHERE canonical_iri = ANY(%s)",
                (list(self.terms),),
            )
            for prefix in self.prefixes:
                cursor.execute(
                    "DELETE FROM registry_term WHERE canonical_iri LIKE %s",
                    (f"{prefix}:%",),
                )
            cursor.execute(
                "DELETE FROM registry_prefix WHERE prefix = ANY(%s)",
                (self.prefixes,),
            )
            cursor.execute(
                "DELETE FROM accounts_publisher WHERE id = ANY(%s)", (self.publishers,)
            )
            cursor.execute(
                "DELETE FROM accounts_account WHERE id = ANY(%s)", (self.accounts,)
            )
        self.conn.commit()


@pytest.fixture
def cleanup(conn):
    c = Cleanup(conn)
    yield c
    c.run()


@pytest.fixture(autouse=True)
def cc_by_license(conn):
    """
    CC-BY-4.0, the license these tests publish with, stored as SPDX's IRI.
    It isn't on the registry's seeded allowlist, so it's inserted when missing
    and then removed afterwards.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO registry_license
                (id, license_iri, spdx_id, label, is_open, is_deprecated, see_also)
            VALUES ('CC-BY-4.0', %s, 'CC-BY-4.0',
                'Creative Commons Attribution 4.0 International', true, false,
                '["https://creativecommons.org/licenses/by/4.0/legalcode"]')
            ON CONFLICT (id) DO NOTHING
            RETURNING id
            """,
            (SPDX_CC_BY,),
        )
        inserted = cursor.fetchone() is not None
    conn.commit()
    yield
    if inserted:
        conn.rollback()
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM registry_license WHERE id = 'CC-BY-4.0'")
        conn.commit()


def account_publisher(conn, cleanup) -> int:
    """A person's Publisher (an Account's), by id."""
    with conn.cursor() as cursor:
        account = insert(
            cursor, "accounts_account", username=f"jane_doe_{uuid.uuid4().hex[:6]}",
            email="",
        )  # fmt: skip
        publisher = insert(
            cursor, "accounts_publisher", kind="ACCOUNT", account_id=account,
            source_system="", external_username="",
        )  # fmt: skip
    conn.commit()
    cleanup.accounts.append(account)
    cleanup.publishers.append(publisher)
    return publisher


def external_publisher(conn, cleanup, system: str = MAPPER) -> int:
    """A user of another system (e.g. Mapper) who published through it."""
    with conn.cursor() as cursor:
        publisher = insert(
            cursor, "accounts_publisher", kind="EXTERNAL",
            source_system=system, external_username=f"mapper_{uuid.uuid4().hex[:6]}",
        )  # fmt: skip
    conn.commit()
    cleanup.publishers.append(publisher)
    return publisher


@pytest.fixture
def user(conn, cleanup) -> int:
    """A person's Publisher id: an upload's submitter."""
    return account_publisher(conn, cleanup)


@pytest.fixture
def mapper(conn, cleanup) -> int:
    """A Mapper user's Publisher id: a direct publish's submitter."""
    return external_publisher(conn, cleanup)


def record() -> dict[str, str]:
    """The record of another system a direct publish comes from (params.source)."""
    ref = str(uuid.uuid4())
    return {"system": MAPPER, "ref": ref, "url": f"https://mapper.example.org/{ref}/"}


def make_job(
    conn,
    cleanup,
    publisher_id,
    origin="SSSOM_UPLOAD",
    file_key="",
    params: dict | None = None,
    job_id: str | None = None,
) -> str:
    """A PENDING job, not yet available to the worker (its file isn't stored)."""
    job_id = job_id or str(uuid.uuid4())
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO registry_importjob (id, submitted_by_id, status, origin_id,
                file_key, validation_issues, error_message, params, stats)
            VALUES (%s, %s, 'PENDING', %s, %s, '[]', '', %s, '{}')
            """,
            (job_id, publisher_id, origin, file_key, Jsonb(params or {})),
        )
    conn.commit()
    cleanup.jobs.append(job_id)
    return job_id


class SQL(str):
    """A set_job value that is SQL, not a literal."""


def set_job(conn, job: str, **values) -> None:
    """Change a job's columns (a value may be SQL, e.g. NOW())."""
    with conn.cursor() as cursor:
        for column, value in values.items():
            if isinstance(value, SQL):
                cursor.execute(
                    f"UPDATE registry_importjob SET {column} = {value} WHERE id = %s",
                    (job,),
                )
            else:
                cursor.execute(
                    f"UPDATE registry_importjob SET {column} = %s WHERE id = %s",
                    (value, job),
                )
    conn.commit()


def file_key_for(job: str) -> str:
    return f"imports/{job}/original.sssom.tsv"


def upload_job(conn, cleanup, publisher_id, storage, text, overrides=None) -> str:
    """A person's upload of ``text``, as the API queues it (file stored)."""
    job = str(uuid.uuid4())
    key = file_key_for(job)
    storage.blobs[key] = text.encode()
    return make_job(
        conn,
        cleanup,
        publisher_id,
        file_key=key,
        params={
            "origin": "SSSOM_UPLOAD",
            "file_key": key,
            # the License id the upload endpoint has checked
            "overrides": {"license": "CC-BY-4.0"} if overrides is None else overrides,
        },
        job_id=job,
    )


def publish_job(
    conn, cleanup, publisher_id, storage, text, source, version="1.0.0", **overrides
) -> str:
    """Another system's direct publish of ``text``, as the API queues it."""
    job = str(uuid.uuid4())
    key = file_key_for(job)
    storage.blobs[key] = text.encode()
    return make_job(
        conn,
        cleanup,
        publisher_id,
        origin=DIRECT,
        file_key=key,
        params={
            "origin": DIRECT,
            "file_key": key,
            "overrides": {
                "set_uri": f"{CARROT_MAPPING_SET_NAMESPACE}{source['ref']}",
                "set_version": version,
                "title": "Published title",
                "license": "CC-BY-4.0",
                "status": "PUBLISHED",
                **overrides,
            },
            "source": source,
        },
        job_id=job,
    )


def unique_prefixes(cleanup) -> tuple[str, str]:
    tag = uuid.uuid4().hex[:8].upper()
    subject, obj = f"S{tag}", f"O{tag}"
    cleanup.prefixes += [subject, obj]
    return subject, obj


def sssom(
    subject: str, obj: str, version: str = "1.0.0", rows: int = 3, set_uri=None
) -> str:
    set_uri = set_uri or f"https://example.org/sets/{subject.lower()}"
    lines = [
        "#curie_map:",
        f"#  {subject}: http://example.org/{subject}/",
        f"#  {obj}: http://example.org/{obj}/",
        f"#mapping_set_id: {set_uri}",
        f'#mapping_set_version: "{version}"',
        "#mapping_set_title: Test set",
        f"#license: {CC_BY}",
        "#mapping_date: 2026-11-01",
        "subject_id\tsubject_label\tpredicate_id\tobject_id\tobject_label\tmapping_justification\tconfidence\tcomment",
    ]
    for i in range(rows):
        lines.append(
            f"{subject}:{i}\tsubject {i}\tskos:exactMatch\t{obj}:{i % 2}\tobject {i % 2}"
            f"\tsemapv:ManualMappingCuration\t0.{i + 1}\tnote {i}"
        )
    return "\n".join(lines) + "\n"


def plan_for(conn, text: str):
    """build_import with the database's vocabularies, licensed CC-BY-4.0."""
    with conn.cursor() as cursor:
        cursor.execute(queries.get_predicates_query)
        predicates = {r[0] for r in cursor.fetchall()}
        cursor.execute(queries.get_justifications_query)
        justifications = {r[0] for r in cursor.fetchall()}
    conn.rollback()
    parsed = parse_sssom(text)
    return build_import(
        parsed,
        Vocabulary(predicates, justifications),
        license_id="CC-BY-4.0",
        file_license_id=file_license_id(conn, parsed),
    )


def registry_plan(conn, text: str):
    """plan_for, also with the database's registered prefixes."""
    with conn.cursor() as cursor:
        cursor.execute(queries.get_predicates_query)
        predicates = {r[0] for r in cursor.fetchall()}
        cursor.execute(queries.get_justifications_query)
        justifications = {r[0] for r in cursor.fetchall()}
        cursor.execute(queries.get_prefixes_query)
        prefixes = dict(cursor.fetchall())
    conn.rollback()
    parsed = parse_sssom(text)
    return build_import(
        parsed,
        Vocabulary(predicates, justifications, prefixes),
        license_id="CC-BY-4.0",
        file_license_id=file_license_id(conn, parsed),
    )


def file_license_id(conn, parsed):
    """The License the file's license IRI stands for, as the DAG matches it."""
    with conn.cursor() as cursor:
        cursor.execute(queries.get_license_iris_query)
        licenses = [
            LicenseRow(id, iri, tuple(see_also or ()), deprecated)
            for id, iri, see_also, deprecated in cursor.fetchall()
        ]
    conn.rollback()
    return match_license(str(parsed.metadata.get("license") or ""), licenses)


def fetch(conn, query, *params):
    with conn.cursor() as cursor:
        cursor.execute(query, params)
        result = cursor.fetchall()
    conn.rollback()
    return result


# ---------------------------------------------------------------------------
# The seeded licence allowlist (registry migration 0002_seed_reference_data):
# CC0-1.0 and PDDL-1.0 for now.
# CC-BY-4.0 is left out: the cc_by_license fixture adds it for every test.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "iri, license_id",
    [
        # SSSOM files usually cite the deed or the legal code, not SPDX's page
        ("https://creativecommons.org/publicdomain/zero/1.0/", "CC0-1.0"),
        ("http://creativecommons.org/publicdomain/zero/1.0/legalcode", "CC0-1.0"),
        ("https://spdx.org/licenses/CC0-1.0", "CC0-1.0"),
        ("http://opendatacommons.org/licenses/pddl/1.0/", "PDDL-1.0"),
        ("https://www.opendatacommons.org/licenses/pddl/1-0/", "PDDL-1.0"),
        ("https://spdx.org/licenses/PDDL-1.0", "PDDL-1.0"),
        # open, but not on the first launch's allowlist
        ("https://creativecommons.org/licenses/by-sa/4.0/", None),
        ("http://www.opendatacommons.org/licenses/odbl/1.0/", None),
        ("https://opendatacommons.org/licenses/by/1-0/", None),
        ("https://opensource.org/licenses/MIT", None),
        ("https://www.apache.org/licenses/LICENSE-2.0", None),
    ],
)
def test_seeded_licenses_match_common_iris(conn, iri, license_id):
    parsed = SimpleNamespace(metadata={"license": iri})
    assert file_license_id(conn, parsed) == license_id


RETIRED_IRI = "https://example.org/licenses/retired-test/1.0"


@pytest.fixture(params=[(False, True), (True, True), (False, False)])
def retired_license(request, conn):
    """
    A License new imports may not use: retired (kept, not open, and
    deprecated, because an existing set uses it), deprecated by SPDX, or not
    open.
    """
    is_open, is_deprecated = request.param
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO registry_license
                (id, license_iri, spdx_id, label, is_open, is_deprecated, see_also)
            VALUES ('RETIRED-TEST-1.0', %s, 'RETIRED-TEST-1.0', 'Retired', %s, %s,
                '[]')
            """,
            (RETIRED_IRI, is_open, is_deprecated),
        )
    conn.commit()
    yield
    conn.rollback()
    with conn.cursor() as cursor:
        cursor.execute("DELETE FROM registry_license WHERE id = 'RETIRED-TEST-1.0'")
    conn.commit()


def test_a_retired_license_does_not_match(conn, retired_license):
    parsed = SimpleNamespace(metadata={"license": RETIRED_IRI})
    assert file_license_id(conn, parsed) is None


def test_import_rejects_an_upload_with_a_retired_license(
    conn, cleanup, user, storage, retired_license
):
    subject, obj = unique_prefixes(cleanup)
    retired = sssom(subject, obj).replace(CC_BY, RETIRED_IRI)
    job = upload_job(conn, cleanup, user, storage, retired, {"status": "PUBLISHED"})

    run_job(job)

    row = job_row(conn, job)
    assert row["status"] == "FAILED"
    assert "failed validation" in row["error"]
    assert {i["code"] for i in row["issues"] if i["level"] == "error"} == {
        "license_not_allowed"
    }


# ---------------------------------------------------------------------------
# load_plan
# ---------------------------------------------------------------------------


def test_load_inserts_set_terms_and_mappings(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    job = make_job(conn, cleanup, user)
    plan = plan_for(conn, sssom(subject, obj))
    assert plan.ok, plan.issues.as_dicts()

    stats = load_plan(
        conn, plan, import_job_id=job, origin="SSSOM_UPLOAD", file_key="k"
    )

    assert stats["rows"] == 3 and stats["mappings_created"] == 3
    assert (stats["subject_terms_created"], stats["object_terms_created"]) == (3, 2)
    [(set_id, status, title, license_id, file_key, curie_map, extra)] = fetch(
        conn,
        "SELECT id::text, status_id, title, license_id, file_key, curie_map, extra_metadata "
        "FROM registry_mappingset WHERE import_job_id = %s",
        job,
    )
    assert (status, title, license_id, file_key) == (
        "DRAFT",
        "Test set",
        "CC-BY-4.0",
        "k",
    )
    assert subject in curie_map
    assert extra == {"mapping_date": "2026-11-01"}
    mappings = fetch(
        conn,
        "SELECT s.canonical_iri, o.canonical_iri, m.confidence, m.mapping_date::text, m.comment "
        "FROM registry_mapping m JOIN registry_term s ON s.id = m.subject_id "
        "JOIN registry_term o ON o.id = m.object_id WHERE m.mapping_set_id = %s ORDER BY m.id",
        set_id,
    )
    assert mappings[0] == (f"{subject}:0", f"{obj}:0", 0.1, "2026-11-01", "note 0")
    [(job_stats,)] = fetch(
        conn, "SELECT stats FROM registry_importjob WHERE id = %s", job
    )
    assert job_stats == stats


def test_reloading_the_same_job_is_idempotent(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    job = make_job(conn, cleanup, user)
    plan = plan_for(conn, sssom(subject, obj))
    load_plan(conn, plan, import_job_id=job, origin="SSSOM_UPLOAD", file_key="k")
    again = load_plan(
        conn, plan, import_job_id=job, origin="SSSOM_UPLOAD", file_key="k"
    )

    assert again["terms_created"] == 0
    assert fetch(
        conn, "SELECT count(*) FROM registry_mappingset WHERE import_job_id = %s", job
    ) == [(1,)]
    assert fetch(
        conn,
        "SELECT count(*) FROM registry_mapping m JOIN registry_mappingset s "
        "ON s.id = m.mapping_set_id WHERE s.import_job_id = %s",
        job,
    ) == [(3,)]


def test_new_version_reuses_terms(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    first, second = make_job(conn, cleanup, user), make_job(conn, cleanup, user)
    load_plan(
        conn,
        plan_for(conn, sssom(subject, obj, "1.0.0")),
        import_job_id=first,
        origin="SSSOM_UPLOAD",
        file_key="a",
    )
    stats = load_plan(
        conn,
        plan_for(conn, sssom(subject, obj, "2.0.0")),
        import_job_id=second,
        origin="SSSOM_UPLOAD",
        file_key="b",
    )
    assert stats["terms_created"] == 0 and stats["mappings_created"] == 3


def test_source_versions_are_kept_per_mapping(conn, cleanup, user):
    """
    Two sets map the same codes using different versions of their
    vocabularies. The terms are shared, so each mapping keeps its own versions.
    """
    subject, obj = unique_prefixes(cleanup)

    def with_version(set_uri: str, version: str) -> str:
        """sssom() with subject_ and object_source_version columns."""
        lines = sssom(subject, obj, set_uri=set_uri).splitlines()
        header = next(i for i, line in enumerate(lines) if not line.startswith("#"))
        lines[header] += "\tsubject_source_version\tobject_source_version"
        for i in range(header + 1, len(lines)):
            lines[i] += f"\t{version}\tOMOP {version}"
        return "\n".join(lines) + "\n"

    for i, version in enumerate(["2019 Release", "2021 Release"]):
        job = make_job(conn, cleanup, user)
        load_plan(
            conn,
            plan_for(conn, with_version(f"https://example.org/sets/v{i}{subject}", version)),
            import_job_id=job,
            origin="SSSOM_UPLOAD",
            file_key=str(i),
        )  # fmt: skip

    rows = fetch(
        conn,
        "SELECT m.subject_source_version, m.object_source_version, s.id, o.id, "
        "m.extra_metadata FROM registry_mapping m "
        "JOIN registry_term s ON s.id = m.subject_id "
        "JOIN registry_term o ON o.id = m.object_id "
        "JOIN registry_mappingset ms ON ms.id = m.mapping_set_id "
        "WHERE s.canonical_iri = %s ORDER BY ms.created_at",
        f"{subject}:0",
    )
    assert [r[:2] for r in rows] == [
        ("2019 Release", "OMOP 2019 Release"),
        ("2021 Release", "OMOP 2021 Release"),
    ]
    # one shared subject term and object term
    assert len({r[2] for r in rows}) == len({r[3] for r in rows}) == 1
    # in their columns, not in extra_metadata
    assert [r[4] for r in rows] == [{}, {}]


def test_set_source_versions_are_propagated_to_mappings(conn, cleanup, user):
    """A set-level subject/object_source_version applies to each of its mappings."""
    subject, obj = unique_prefixes(cleanup)
    text = sssom(subject, obj).replace(
        "#mapping_date:",
        "#subject_source_version: 2021 Release\n"
        "#object_source_version: v5.0\n#mapping_date:",
    )
    job = make_job(conn, cleanup, user)
    load_plan(
        conn, plan_for(conn, text), import_job_id=job, origin="SSSOM_UPLOAD",
        file_key="k",
    )  # fmt: skip
    assert fetch(
        conn,
        "SELECT DISTINCT m.subject_source_version, m.object_source_version, "
        "ms.subject_source_version, ms.object_source_version "
        "FROM registry_mapping m "
        "JOIN registry_mappingset ms ON ms.id = m.mapping_set_id "
        "WHERE ms.import_job_id = %s",
        job,
    ) == [("2021 Release", "v5.0", "2021 Release", "v5.0")]


def test_existing_set_version_is_refused(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    plan = plan_for(conn, sssom(subject, obj))
    first, second = make_job(conn, cleanup, user), make_job(conn, cleanup, user)
    load_plan(conn, plan, import_job_id=first, origin="SSSOM_UPLOAD", file_key="a")
    with pytest.raises(LoadError, match="already exists"):
        load_plan(conn, plan, import_job_id=second, origin="SSSOM_UPLOAD", file_key="b")
    assert fetch(
        conn,
        "SELECT count(*) FROM registry_mappingset WHERE import_job_id = %s",
        second,
    ) == [(0,)]


def test_lower_set_version_is_refused(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    first, second = make_job(conn, cleanup, user), make_job(conn, cleanup, user)
    load_plan(
        conn,
        plan_for(conn, sssom(subject, obj, "2.0.0")),
        import_job_id=first,
        origin="SSSOM_UPLOAD",
        file_key="a",
    )
    with pytest.raises(LoadError, match="not higher than the latest version 2.0.0"):
        load_plan(
            conn,
            plan_for(conn, sssom(subject, obj, "1.1.0")),
            import_job_id=second,
            origin="SSSOM_UPLOAD",
            file_key="b",
        )


def test_failure_mid_load_leaves_nothing_behind(conn, cleanup, user, monkeypatch):
    subject, obj = unique_prefixes(cleanup)
    job = make_job(conn, cleanup, user)
    plan = plan_for(conn, sssom(subject, obj))
    # The set and terms are inserted, then the mappings insert fails
    monkeypatch.setattr(queries, "insert_mappings_query", "SELECT 1 / 0")

    with pytest.raises(psycopg.errors.DivisionByZero):
        load_plan(conn, plan, import_job_id=job, origin="SSSOM_UPLOAD", file_key="k")

    assert fetch(
        conn, "SELECT count(*) FROM registry_mappingset WHERE import_job_id = %s", job
    ) == [(0,)]
    assert fetch(
        conn,
        "SELECT count(*) FROM registry_term WHERE canonical_iri LIKE %s",
        f"{subject}:%",
    ) == [(0,)]
    assert fetch(conn, "SELECT stats FROM registry_importjob WHERE id = %s", job) == [
        ({},)
    ]


def test_invalid_plan_is_never_loaded(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    job = make_job(conn, cleanup, user)
    bad = sssom(subject, obj).replace("skos:exactMatch", "skos:madeUp")
    with pytest.raises(LoadError, match="invalid"):
        load_plan(
            conn,
            plan_for(conn, bad),
            import_job_id=job,
            origin="SSSOM_UPLOAD",
            file_key="k",
        )


def test_load_registers_the_terms_prefixes(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    job = make_job(conn, cleanup, user)
    load_plan(
        conn,
        plan_for(conn, sssom(subject, obj)),
        import_job_id=job,
        origin="SSSOM_UPLOAD",
        file_key="k",
    )

    assert sorted(
        fetch(
            conn,
            "SELECT prefix, namespace FROM registry_prefix WHERE prefix = ANY(%s)",
            [subject, obj],
        )
    ) == sorted(
        [
            (subject, f"http://example.org/{subject}/"),
            (obj, f"http://example.org/{obj}/"),
        ]
    )


def test_registered_prefix_is_reused_and_cannot_be_rebound(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    load_plan(
        conn,
        plan_for(conn, sssom(subject, obj)),
        import_job_id=make_job(conn, cleanup, user),
        origin="SSSOM_UPLOAD",
        file_key="a",
    )

    # Another file (say, another TRE's) uses the same name for its own namespace
    other_tre = sssom(subject, obj, set_uri="https://example.org/sets/other").replace(
        f"{subject}: http://example.org/{subject}/",
        f"{subject}: http://example.org/other-tre/",
    )
    plan = registry_plan(conn, other_tre)
    assert "prefix_conflict" in [i.code for i in plan.issues.items]

    # The same namespace under another name is stored with the registry's name
    renamed = sssom(subject, obj, set_uri="https://example.org/sets/renamed").replace(
        f"{subject}:", f"{subject}x:"
    )
    plan = registry_plan(conn, renamed)
    assert plan.ok, plan.issues.as_dicts()
    stats = load_plan(
        conn,
        plan,
        import_job_id=make_job(conn, cleanup, user),
        origin="SSSOM_UPLOAD",
        file_key="b",
    )
    assert stats["subject_terms_created"] == 0


def test_prefix_registered_during_the_import_fails_the_load(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    plan = plan_for(conn, sssom(subject, obj))
    # Registered by another import after this file was validated
    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO registry_prefix (prefix, namespace, created_at) "
            "VALUES (%s, 'http://example.org/someone-else/', NOW())",
            (subject,),
        )
    conn.commit()

    job = make_job(conn, cleanup, user)
    with pytest.raises(LoadError, match="registered for other namespaces"):
        load_plan(conn, plan, import_job_id=job, origin="SSSOM_UPLOAD", file_key="k")
    assert fetch(
        conn, "SELECT count(*) FROM registry_mappingset WHERE import_job_id = %s", job
    ) == [(0,)]


def test_load_records_the_publisher(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    job = make_job(conn, cleanup, user)
    load_plan(
        conn,
        plan_for(conn, sssom(subject, obj)),
        import_job_id=job,
        origin="SSSOM_UPLOAD",
        file_key="k",
    )
    assert fetch(
        conn,
        "SELECT publisher_id FROM registry_mappingset WHERE import_job_id = %s",
        job,
    ) == [(user,)]


def test_another_users_upload_cannot_add_a_version(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    load_plan(
        conn,
        plan_for(conn, sssom(subject, obj, "1.0.0")),
        import_job_id=make_job(conn, cleanup, user),
        origin="SSSOM_UPLOAD",
        file_key="a",
    )
    intruder = account_publisher(conn, cleanup)

    job = make_job(conn, cleanup, intruder)
    with pytest.raises(LoadError, match="published by another user"):
        load_plan(
            conn,
            plan_for(conn, sssom(subject, obj, "2.0.0")),
            import_job_id=job,
            origin="SSSOM_UPLOAD",
            file_key="b",
        )


def test_direct_publish_cannot_add_to_another_records_set(conn, cleanup, mapper):
    subject, obj = unique_prefixes(cleanup)
    first, second = record(), record()

    def publish(version, source, key):
        load_plan(
            conn,
            plan_for(conn, sssom(subject, obj, version)),
            import_job_id=make_job(conn, cleanup, mapper, origin=DIRECT),
            origin=DIRECT,
            file_key=key,
            source=source,
        )

    publish("1.0.0", first, "a")
    with pytest.raises(LoadError, match="not published from this record"):
        publish("2.0.0", second, "b")
    with pytest.raises(LoadError, match="not published from this record"):
        publish("2.0.0", {**first, "system": "mapper-other"}, "b")
    # The same record of the same system may, whoever its user is
    other_user = external_publisher(conn, cleanup)
    load_plan(
        conn,
        plan_for(conn, sssom(subject, obj, "2.0.0")),
        import_job_id=make_job(conn, cleanup, other_user, origin=DIRECT),
        origin=DIRECT,
        file_key="c",
        source=first,
    )


def test_load_records_the_source_on_the_series_and_version(conn, cleanup, mapper):
    subject, obj = unique_prefixes(cleanup)
    source = record()
    job = make_job(conn, cleanup, mapper, origin=DIRECT)
    load_plan(
        conn,
        plan_for(conn, sssom(subject, obj)),
        import_job_id=job,
        origin=DIRECT,
        file_key="k",
        source=source,
    )
    expected = (source["system"], source["ref"], source["url"], mapper)
    assert fetch(
        conn,
        "SELECT ms.source_system, ms.source_ref, ms.source_url, ms.publisher_id, "
        "s.source_system, s.source_ref, s.source_url, s.publisher_id "
        "FROM registry_mappingset ms "
        "JOIN registry_mappingsetseries s ON s.id = ms.series_id "
        "WHERE ms.import_job_id = %s",
        job,
    ) == [expected + expected]


def test_load_refuses_an_attempt_that_no_longer_holds_the_job(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    job = make_job(conn, cleanup, user)
    set_job(conn, job, status="RUNNING", attempts=2)
    plan = plan_for(conn, sssom(subject, obj))
    with pytest.raises(LoadError, match="no longer held by attempt 1"):
        load_plan(
            conn,
            plan,
            import_job_id=job,
            origin="SSSOM_UPLOAD",
            file_key="k",
            attempt=1,
        )
    load_plan(
        conn, plan, import_job_id=job, origin="SSSOM_UPLOAD", file_key="k", attempt=2
    )


def test_versions_share_one_series_owned_by_the_first_import(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    set_uri = f"{CARROT_MAPPING_SET_NAMESPACE}{uuid.uuid4()}"
    jobs = []
    for version in ("1.0.0", "1.1.0"):
        jobs.append(make_job(conn, cleanup, user))
        load_plan(
            conn,
            plan_for(conn, sssom(subject, obj, version, set_uri=set_uri)),
            import_job_id=jobs[-1],
            origin="SSSOM_UPLOAD",
            file_key=version,
        )
    # A Carrot set id: the series id is its uuid, so the set_uri is its page.
    assert fetch(
        conn,
        "SELECT id::text, publisher_id, source_system, source_ref "
        "FROM registry_mappingsetseries WHERE set_uri = %s",
        set_uri,
    ) == [(set_uri.rsplit("/", 1)[-1], user, "", "")]
    assert fetch(
        conn,
        "SELECT count(DISTINCT series_id), count(*) FROM registry_mappingset "
        "WHERE import_job_id = ANY(%s)",
        jobs,
    ) == [(1, 2)]


def test_reloading_a_job_keeps_its_series(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    job = make_job(conn, cleanup, user)
    for _ in range(2):
        load_plan(
            conn,
            plan_for(conn, sssom(subject, obj)),
            import_job_id=job,
            origin="SSSOM_UPLOAD",
            file_key="k",
        )
    assert fetch(
        conn,
        "SELECT count(*) FROM registry_mappingsetseries WHERE set_uri = %s",
        f"https://example.org/sets/{subject.lower()}",
    ) == [(1,)]


def test_a_failed_load_leaves_no_series(conn, cleanup, user):
    subject, obj = unique_prefixes(cleanup)
    set_uri = f"https://example.org/sets/{subject.lower()}"
    plan = plan_for(conn, sssom(subject, obj, set_uri=set_uri))
    # fails after the series insert, in the same transaction
    plan.prefixes[subject] = "http://example.org/changed/"
    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO registry_prefix (prefix, namespace, created_at) "
            "VALUES (%s, %s, NOW())",
            (subject, f"http://example.org/{subject}/"),
        )
    conn.commit()
    with pytest.raises(LoadError):
        load_plan(
            conn,
            plan,
            import_job_id=make_job(conn, cleanup, user),
            origin="SSSOM_UPLOAD",
            file_key="k",
        )
    assert fetch(
        conn,
        "SELECT count(*) FROM registry_mappingsetseries WHERE set_uri = %s",
        set_uri,
    ) == [(0,)]


# ---------------------------------------------------------------------------
# A job run as the worker runs it (runner.run_import), with fake storage
# ---------------------------------------------------------------------------


class FakeStorage:
    def __init__(self):
        self.blobs: dict[str, bytes] = {}

    def get_file(self, key: str, container: str) -> bytes:
        try:
            return self.blobs[key]
        except KeyError:
            raise ResourceNotFoundError(f"{container}/{key}") from None


@pytest.fixture
def storage(monkeypatch):
    fake = FakeStorage()
    monkeypatch.setattr(full_validate_and_load, "StorageService", lambda: fake)
    return fake


def run_job(job: str) -> int:
    """Make the job available, claim it as the worker does, and run it."""
    db.execute(
        "UPDATE registry_importjob SET available_at = NOW() WHERE id = %(id)s",
        {"id": job},
    )
    claimed = queue.claim()
    assert claimed is not None and claimed[0] == job, claimed
    runner.run_import(*claimed)
    return claimed[1]


def job_row(conn, job):
    [row] = fetch(
        conn,
        "SELECT status, error_message, validation_issues, stats, attempts, "
        "locked_until, available_at > NOW() FROM registry_importjob WHERE id = %s",
        job,
    )
    keys = ("status", "error", "issues", "stats", "attempts", "locked_until", "later")
    return dict(zip(keys, row))


def sets_of(conn, job) -> int:
    [(count,)] = fetch(
        conn, "SELECT count(*) FROM registry_mappingset WHERE import_job_id = %s", job
    )
    return count


def test_import_runs_an_upload(conn, cleanup, user, storage):
    subject, obj = unique_prefixes(cleanup)
    job = upload_job(conn, cleanup, user, storage, sssom(subject, obj))

    assert run_job(job) == 1

    row = job_row(conn, job)
    assert (row["status"], row["error"], row["locked_until"]) == ("SUCCEEDED", "", None)
    assert row["stats"]["mappings_created"] == 3
    [(license_id, status, published, publisher, source)] = fetch(
        conn,
        "SELECT license_id, status_id, published_at IS NOT NULL, publisher_id, "
        "source_system FROM registry_mappingset WHERE import_job_id = %s",
        job,
    )
    assert (license_id, status, published, publisher, source) == (
        "CC-BY-4.0",
        "PUBLISHED",
        True,
        user,
        "",
    )


def test_import_saves_a_draft(conn, cleanup, user, storage):
    subject, obj = unique_prefixes(cleanup)
    overrides = {"license": "CC-BY-4.0", "status": "DRAFT"}
    job = upload_job(conn, cleanup, user, storage, sssom(subject, obj), overrides)
    run_job(job)
    assert job_row(conn, job)["status"] == "SUCCEEDED"
    assert fetch(
        conn,
        "SELECT status_id, published_at FROM registry_mappingset "
        "WHERE import_job_id = %s",
        job,
    ) == [("DRAFT", None)]


def test_import_runs_a_direct_publish(conn, cleanup, mapper, storage):
    subject, obj = unique_prefixes(cleanup)
    source = record()
    set_uri = f"{CARROT_MAPPING_SET_NAMESPACE}{source['ref']}"
    job = publish_job(
        conn, cleanup, mapper, storage, sssom(subject, obj, set_uri=set_uri), source
    )

    run_job(job)

    assert job_row(conn, job)["status"] == "SUCCEEDED"
    expected = (source["system"], source["ref"], source["url"], mapper)
    assert fetch(
        conn,
        "SELECT s.id::text, ms.title, ms.set_version, ms.source_system, "
        "ms.source_ref, ms.source_url, ms.publisher_id, s.source_system, "
        "s.source_ref, s.source_url, s.publisher_id "
        "FROM registry_mappingset ms "
        "JOIN registry_mappingsetseries s ON s.id = ms.series_id "
        "WHERE ms.import_job_id = %s",
        job,
    ) == [(source["ref"], "Published title", "1.0.0") + expected + expected]


def test_import_rejects_an_upload_whose_license_is_not_the_requests(
    conn, cleanup, user, storage
):
    subject, obj = unique_prefixes(cleanup)
    other = sssom(subject, obj).replace(CC_BY, "https://example.org/my-licence")
    job = upload_job(conn, cleanup, user, storage, other)

    run_job(job)

    row = job_row(conn, job)
    assert row["status"] == "FAILED"
    assert {i["code"] for i in row["issues"] if i["level"] == "error"} == {
        "license_mismatch"
    }
    assert sets_of(conn, job) == 0


def test_import_rejects_an_upload_of_a_carrot_set_id(conn, cleanup, user, storage):
    # e.g. a scan report's own SSSOM export: only Mapper may publish it
    subject, obj = unique_prefixes(cleanup)
    set_uri = f"{CARROT_MAPPING_SET_NAMESPACE}{uuid.uuid4()}"
    job = upload_job(conn, cleanup, user, storage, sssom(subject, obj, set_uri=set_uri))

    run_job(job)

    row = job_row(conn, job)
    assert row["status"] == "FAILED"
    assert {i["code"] for i in row["issues"] if i["level"] == "error"} == {
        "set_uri_reserved"
    }
    assert sets_of(conn, job) == 0


def test_import_records_validation_failure_without_retrying(
    conn, cleanup, user, storage
):
    subject, obj = unique_prefixes(cleanup)
    bad = sssom(subject, obj).replace("skos:exactMatch", "skos:madeUp")
    job = upload_job(conn, cleanup, user, storage, bad)

    run_job(job)

    row = job_row(conn, job)
    assert (row["status"], row["attempts"], row["locked_until"]) == ("FAILED", 1, None)
    assert "failed validation" in row["error"] and "unknown_predicate" in row["error"]
    errors = [i for i in row["issues"] if i["level"] == "error"]
    assert {i["code"] for i in errors} == {"unknown_predicate"}
    assert [i["line"] for i in errors] == [10, 11, 12]
    assert sets_of(conn, job) == 0


def test_import_fails_when_its_file_is_missing(conn, cleanup, user, storage):
    subject, obj = unique_prefixes(cleanup)
    job = upload_job(conn, cleanup, user, storage, sssom(subject, obj))
    storage.blobs.clear()
    run_job(job)
    row = job_row(conn, job)
    assert (row["status"], row["error"]) == (
        "FAILED",
        "The file to import is missing from storage",
    )


def test_bad_parameters_fail_without_retrying(conn, cleanup, user, storage):
    subject, obj = unique_prefixes(cleanup)
    job = upload_job(conn, cleanup, user, storage, sssom(subject, obj))
    set_job(conn, job, params=Jsonb({"origin": DIRECT}))
    run_job(job)
    row = job_row(conn, job)
    assert (row["status"], row["attempts"]) == ("FAILED", 1)
    assert row["error"].startswith("Parameter validation failed: origin")


def job_dict(**fields) -> dict[str, Any]:
    """helpers.get_job's dict, for validate_params."""
    return {
        "id": str(uuid.uuid4()),
        "status": "RUNNING",
        "origin": "SSSOM_UPLOAD",
        "file_key": "k",
        "submitted_by_id": 1,
        "params": {"origin": "SSSOM_UPLOAD"},
        "attempts": 1,
        **fields,
    }


@pytest.mark.parametrize(
    "job, message",
    [
        (job_dict(params={"origin": "FAX"}), "Invalid origin: FAX"),
        (
            job_dict(origin=DIRECT),
            f"origin SSSOM_UPLOAD does not match the ImportJob's {DIRECT}",
        ),
        (job_dict(file_key=""), "the ImportJob has no file_key to import"),
        (
            job_dict(
                origin=DIRECT,
                params={"origin": DIRECT, "overrides": {"set_uri": "https://x.org/s"}},
            ),
            "needs overrides.set_version; CARROT_DIRECT_PUBLISH needs overrides.title; "
            "CARROT_DIRECT_PUBLISH needs overrides.license; CARROT_DIRECT_PUBLISH "
            "needs source.system; CARROT_DIRECT_PUBLISH needs source.ref",
        ),
        (
            job_dict(
                params={"origin": "SSSOM_UPLOAD", "overrides": {"license": "NOPE-1.0"}}
            ),
            "Unknown license id: NOPE-1.0",
        ),
        (
            job_dict(params={"origin": "SSSOM_UPLOAD", "series_id": "nope"}),
            "Invalid series_id: nope",
        ),
        (
            job_dict(params={"origin": "SSSOM_UPLOAD", "overrides": "x"}),
            "overrides must be an object",
        ),
    ],
)
def test_bad_parameters(conn, job, message):
    with pytest.raises(ImportFailed, match=re.escape(message)):
        validate_params(job, 1)


def test_an_unexpected_error_is_retried(
    conn, cleanup, user, storage, monkeypatch, settings
):
    settings.REGISTRY_IMPORT_MAX_ATTEMPTS = 2
    subject, obj = unique_prefixes(cleanup)
    job = upload_job(conn, cleanup, user, storage, sssom(subject, obj))

    with monkeypatch.context() as patch:
        patch.setattr(queries, "publish_mapping_set_query", "SELECT 1 / 0")
        run_job(job)

    # Back in the queue, after the retry delay; the error stays in the log
    row = job_row(conn, job)
    assert (row["status"], row["error"], row["later"]) == ("PENDING", "", True)
    assert row["locked_until"] is None

    assert run_job(job) == 2
    row = job_row(conn, job)
    assert (row["status"], row["attempts"]) == ("SUCCEEDED", 2)
    # the retry's load replaced the first attempt's
    assert sets_of(conn, job) == 1


def test_failed_finalize_removes_the_set_and_allows_a_resubmit(
    conn, cleanup, user, storage, monkeypatch, settings
):
    settings.REGISTRY_IMPORT_MAX_ATTEMPTS = 1
    subject, obj = unique_prefixes(cleanup)
    set_uri = f"https://example.org/sets/{subject.lower()}"
    first = upload_job(conn, cleanup, user, storage, sssom(subject, obj))

    with monkeypatch.context() as patch:
        patch.setattr(queries, "publish_mapping_set_query", "SELECT 1 / 0")
        run_job(first)

    row = job_row(conn, first)
    assert row["status"] == "FAILED"
    assert row["stats"] == {}
    # the internal error stays in the log
    assert row["error"] == INTERNAL_ERROR_MESSAGE
    assert sets_of(conn, first) == 0
    # the series it created would otherwise own the set_uri with no versions
    assert fetch(
        conn,
        "SELECT count(*) FROM registry_mappingsetseries WHERE set_uri = %s",
        set_uri,
    ) == [(0,)]

    second = upload_job(conn, cleanup, user, storage, sssom(subject, obj))
    run_job(second)
    assert job_row(conn, second)["status"] == "SUCCEEDED"


def test_failed_finalize_keeps_a_series_with_other_versions(
    conn, cleanup, user, storage, monkeypatch, settings
):
    settings.REGISTRY_IMPORT_MAX_ATTEMPTS = 1
    subject, obj = unique_prefixes(cleanup)
    set_uri = f"https://example.org/sets/{subject.lower()}"
    run_job(upload_job(conn, cleanup, user, storage, sssom(subject, obj, "1.0.0")))
    with monkeypatch.context() as patch:
        patch.setattr(queries, "publish_mapping_set_query", "SELECT 1 / 0")
        run_job(upload_job(conn, cleanup, user, storage, sssom(subject, obj, "1.1.0")))

    assert fetch(
        conn,
        "SELECT ms.set_version FROM registry_mappingset ms "
        "JOIN registry_mappingsetseries s ON s.id = ms.series_id WHERE s.set_uri = %s",
        set_uri,
    ) == [("1.0.0",)]


def test_a_finished_job_is_never_changed_or_claimed_again(conn, cleanup, user, storage):
    subject, obj = unique_prefixes(cleanup)
    job = upload_job(conn, cleanup, user, storage, sssom(subject, obj))
    attempt = run_job(job)

    assert not fail_job(job, attempt, "late failure")
    set_job(conn, job, available_at=SQL("NOW()"))
    assert queue.claim() is None
    assert job_row(conn, job)["status"] == "SUCCEEDED"
    assert sets_of(conn, job) == 1


def test_import_refuses_an_existing_set_version(conn, cleanup, user, storage):
    subject, obj = unique_prefixes(cleanup)
    jobs = [
        upload_job(conn, cleanup, user, storage, sssom(subject, obj)) for _ in range(2)
    ]
    run_job(jobs[0])
    run_job(jobs[1])

    row = job_row(conn, jobs[1])
    assert row["status"] == "FAILED"
    assert "set_version_exists" in row["error"]
    assert "set_version_exists" in {i["code"] for i in row["issues"]}
    assert sets_of(conn, jobs[1]) == 0


# ---------------------------------------------------------------------------
# The queue and the worker
# ---------------------------------------------------------------------------


def available_job(conn, cleanup, publisher_id) -> str:
    job = make_job(conn, cleanup, publisher_id, file_key="k")
    set_job(conn, job, available_at=SQL("NOW()"))
    return job


def test_two_workers_never_claim_the_same_job(conn, cleanup, user):
    jobs = {available_job(conn, cleanup, user) for _ in range(20)}
    claimed: list[str] = []
    start = threading.Barrier(8)

    def worker():
        start.wait()
        while (job := queue.claim()) is not None:
            claimed.append(job[0])

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(claimed) == sorted(jobs)
    assert {job_row(conn, job)["status"] for job in jobs} == {"RUNNING"}


def test_only_available_jobs_are_claimed(conn, cleanup, user):
    # its file isn't stored yet
    make_job(conn, cleanup, user, file_key="k")
    # a retry, waiting for its delay
    later = available_job(conn, cleanup, user)
    set_job(conn, later, available_at=SQL("NOW() + interval '1 minute'"))
    assert queue.claim() is None

    ready = available_job(conn, cleanup, user)
    assert queue.claim() == (ready, 1)
    row = job_row(conn, ready)
    assert (row["status"], row["attempts"]) == ("RUNNING", 1)
    assert row["locked_until"] is not None


def test_an_expired_lease_puts_the_job_back_in_the_queue(conn, cleanup, user):
    job = available_job(conn, cleanup, user)
    assert queue.claim() == (job, 1)
    # its worker died: nobody renews the lease
    set_job(conn, job, locked_until=SQL("NOW() - interval '1 second'"))

    Worker().maintain()

    row = job_row(conn, job)
    assert (row["status"], row["attempts"], row["later"]) == ("PENDING", 1, True)
    set_job(conn, job, available_at=SQL("NOW()"))
    assert queue.claim() == (job, 2)


def test_an_expired_lease_on_the_last_attempt_fails_the_job(
    conn, cleanup, user, settings
):
    settings.REGISTRY_IMPORT_MAX_ATTEMPTS = 1
    job = available_job(conn, cleanup, user)
    queue.claim()
    set_job(conn, job, locked_until=SQL("NOW() - interval '1 second'"))

    Worker().maintain()

    row = job_row(conn, job)
    assert (row["status"], row["error"]) == ("FAILED", INTERNAL_ERROR_MESSAGE)


def test_the_worker_renews_its_own_leases(conn, cleanup, user):
    job = available_job(conn, cleanup, user)
    _, attempt = queue.claim()
    set_job(conn, job, locked_until=SQL("NOW() + interval '1 second'"))
    worker = Worker()
    worker.running[job] = Running(job, attempt, FakeProcess(alive=True))

    worker.maintain()

    [(renewed,)] = fetch(
        conn,
        "SELECT locked_until > NOW() + interval '200 seconds' "
        "FROM registry_importjob WHERE id = %s",
        job,
    )
    assert renewed


def test_an_earlier_attempt_cannot_change_the_job(conn, cleanup, user):
    job = available_job(conn, cleanup, user)
    queue.claim()
    set_job(conn, job, locked_until=SQL("NOW() - interval '1 second'"))
    Worker().maintain()
    set_job(conn, job, available_at=SQL("NOW()"))
    assert queue.claim() == (job, 2)

    # attempt 1's worker comes back to life
    assert not queue.renew(job, 1)
    assert not queue.retry_later(job, 1)
    assert not queue.release(job, 1)
    assert not fail_job(job, 1, "late failure")
    finalize({"import_job_id": job, "attempt": 1, "overrides": {}})

    row = job_row(conn, job)
    assert (row["status"], row["attempts"], row["error"]) == ("RUNNING", 2, "")
    assert queue.renew(job, 2)


def test_jobs_whose_file_was_never_stored_fail(conn, cleanup, user):
    stale = make_job(conn, cleanup, user)
    set_job(conn, stale, created_at=SQL("NOW() - interval '2 hours'"))
    recent = make_job(conn, cleanup, user)

    Worker().maintain()

    assert (job_row(conn, stale)["status"], job_row(conn, stale)["error"]) == (
        "FAILED",
        IMPORT_NOT_STARTED,
    )
    assert job_row(conn, recent)["status"] == "PENDING"


class FakeProcess:
    """Stands in for a job's child process."""

    def __init__(self, alive=False, exitcode=0):
        self.alive = alive
        self.exitcode = None if alive else exitcode
        self.terminated = False

    def is_alive(self):
        return self.alive

    def join(self, timeout=None):
        pass

    def terminate(self):
        self.alive, self.exitcode, self.terminated = False, -15, True

    def kill(self):
        self.alive, self.exitcode = False, -9


def test_a_crashed_child_has_its_job_retried(conn, cleanup, user):
    job = available_job(conn, cleanup, user)
    _, attempt = queue.claim()
    worker = Worker()
    # e.g. killed for using too much memory
    worker.running[job] = Running(job, attempt, FakeProcess(exitcode=-9))

    assert worker.reap()

    assert not worker.running
    row = job_row(conn, job)
    assert (row["status"], row["later"]) == ("PENDING", True)


def test_a_job_that_runs_too_long_is_stopped_and_fails(conn, cleanup, user, settings):
    settings.REGISTRY_IMPORT_TIMEOUT_SECONDS = 10
    job = available_job(conn, cleanup, user)
    _, attempt = queue.claim()
    process = FakeProcess(alive=True)
    worker = Worker()
    worker.running[job] = Running(job, attempt, process, started=time.monotonic() - 60)

    assert worker.reap()

    assert process.terminated
    row = job_row(conn, job)
    assert (row["status"], row["error"]) == ("FAILED", TIMEOUT_MESSAGE)


def test_stopping_gives_running_jobs_back(conn, cleanup, user):
    job = available_job(conn, cleanup, user)
    _, attempt = queue.claim()
    process = FakeProcess(alive=True)
    worker = Worker()
    worker.running[job] = Running(job, attempt, process)

    worker.stop_all()

    assert process.terminated and not worker.running
    row = job_row(conn, job)
    # it can start again at once, and didn't use up an attempt
    assert (row["status"], row["attempts"], row["later"]) == ("PENDING", 0, False)


def test_the_worker_wakes_on_notify_and_runs_the_job(
    conn, cleanup, user, storage, settings
):
    # so only the notification can make it claim the job in time
    settings.REGISTRY_IMPORT_POLL_SECONDS = 3600
    subject, obj = unique_prefixes(cleanup)
    job = upload_job(conn, cleanup, user, storage, sssom(subject, obj))

    def start(import_job_id, attempt):
        runner.run_import(import_job_id, attempt)
        return FakeProcess()

    worker = Worker(start=start)
    polled = threading.Event()
    fill = worker.fill

    def fill_then_signal():
        fill()
        polled.set()

    worker.fill = fill_then_signal
    stop = threading.Event()
    thread = threading.Thread(target=worker.run, args=(stop,))
    thread.start()
    try:
        assert polled.wait(10)
        # what the API does once the job's file is stored
        set_job(conn, job, available_at=SQL("NOW()"))
        db.execute(
            "SELECT pg_notify(%(channel)s, %(job)s)",
            {"channel": queue.IMPORT_CHANNEL, "job": job},
        )
        deadline = time.monotonic() + 10
        while (
            job_row(conn, job)["status"] != "SUCCEEDED" and time.monotonic() < deadline
        ):
            time.sleep(0.1)
    finally:
        stop.set()
        thread.join(10)
    assert not thread.is_alive()
    assert job_row(conn, job)["status"] == "SUCCEEDED"


def test_a_child_process_runs_its_job(conn, cleanup, user):
    # A job that fails before it needs storage, which a child can't fake.
    job = make_job(conn, cleanup, user, file_key="k", params={"origin": "FAX"})
    set_job(conn, job, available_at=SQL("NOW()"))
    claimed = queue.claim()
    assert claimed == (job, 1)

    process = start_child(*claimed)
    process.join(60)

    assert process.exitcode == 0
    row = job_row(conn, job)
    assert row["status"] == "FAILED"
    assert row["error"].startswith("Parameter validation failed: Invalid origin")


def test_the_worker_survives_a_failing_loop(conn, monkeypatch):
    # e.g. a deploy's worker starting before the api has applied a migration
    monkeypatch.setattr("importer.worker.RETRY_LOOP_SECONDS", 0)
    stop = threading.Event()
    calls = []

    def loop(stop_event, listener):
        calls.append(1)
        if len(calls) == 1:
            raise psycopg.errors.UndefinedColumn("column does not exist")
        stop_event.set()

    worker = Worker()
    monkeypatch.setattr(worker, "_loop", loop)
    worker.run(stop)
    assert len(calls) == 2
