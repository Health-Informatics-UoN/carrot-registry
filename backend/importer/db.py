"""
The import steps' database access: what Airflow's pg_hook did, on psycopg.

The steps run their own transactions (the load commits once, at its end), so
they use a connection of their own rather than Django's, which is in
autocommit mode. It goes to the same database as Django's default connection
(in tests, the test database).
"""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import closing
from typing import Any

import psycopg
from django.db import connections

# Django's own OPTIONS keys; the rest are libpq parameters (e.g. sslmode).
DJANGO_ONLY_OPTIONS = {"assume_role", "isolation_level", "pool", "server_side_binding"}


def connect() -> psycopg.Connection:
    """A new connection to Django's default database, not in autocommit mode."""
    db = connections["default"].settings_dict
    return psycopg.connect(
        # Parameters bound on the client, as psycopg2 (which the SQL was
        # written for) and Django do: the server can't always type them.
        cursor_factory=psycopg.ClientCursor,
        dbname=db["NAME"],
        user=db["USER"],
        password=db["PASSWORD"],
        host=db["HOST"] or None,
        port=db["PORT"] or None,
        **{
            key: value
            for key, value in db.get("OPTIONS", {}).items()
            if key not in DJANGO_ONLY_OPTIONS
        },
    )


Params = Mapping[str, Any] | None


def get_first(sql: str, parameters: Params = None) -> tuple | None:
    """The query's first row, or None."""
    with closing(connect()) as conn, conn.cursor() as cursor:
        cursor.execute(sql, parameters)
        return cursor.fetchone()


def get_records(sql: str, parameters: Params = None) -> list[tuple]:
    """All the query's rows."""
    with closing(connect()) as conn, conn.cursor() as cursor:
        cursor.execute(sql, parameters)
        return cursor.fetchall()


def run(sql: str, parameters: Params = None) -> int:
    """Run one statement and commit. Returns the rows it changed."""
    with closing(connect()) as conn:
        with conn.cursor() as cursor:
            cursor.execute(sql, parameters)
            rowcount = cursor.rowcount
        conn.commit()
        return rowcount


def execute(sql: str, parameters: Params = None) -> list[tuple]:
    """Run one statement and commit. Returns its rows (RETURNING), if any."""
    with closing(connect()) as conn:
        with conn.cursor() as cursor:
            cursor.execute(sql, parameters)
            rows = cursor.fetchall() if cursor.description else []
        conn.commit()
        return rows
