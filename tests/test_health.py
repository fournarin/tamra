"""Liveness and readiness probes.

Readiness has two answers and only one of them is easy. Reporting *ready* when
the database is migrated is the half that any implementation gets right by
accident; refusing when it is not is the half this file exists for, and the
half that regresses without failing anything.

The refusal cases are exercised against real databases in each state rather
than a stubbed connection, because the states differ only in ``pg_catalog`` —
a missing ``alembic_version`` and an empty one are indistinguishable to a mock
and produce opposite verdicts here.
"""

from collections.abc import Callable

import sqlalchemy as sa
from httpx import ASGITransport, AsyncClient, Response

from tamra.db.revision import EXPECTED_REVISION
from tamra.main import create_app


async def _probe(path: str) -> Response:
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://tamra") as client:
        return await client.get(path)


def _apply_revision(url: str, revision: str | None) -> None:
    """Build ``alembic_version`` by hand, optionally leaving it empty.

    Running the real migration would only ever produce the passing case. What
    needs covering is the database that is stamped at the wrong revision, and
    the one whose version table exists with nothing in it — the state a
    downgrade leaves behind.
    """
    engine = sa.create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            sa.text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)")
        )
        if revision is not None:
            conn.execute(
                sa.text("INSERT INTO alembic_version (version_num) VALUES (:rev)"),
                {"rev": revision},
            )
    engine.dispose()


async def test_healthz_reports_version_without_touching_dependencies() -> None:
    """Liveness must not consult the database.

    A liveness probe that fails when Postgres blips gets the process restarted
    for no reason, which turns a brief outage into a longer one.
    """
    response = await _probe("/healthz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"]


class TestReadyz:
    async def test_a_migrated_database_is_ready(
        self, app_pointed_at: Callable[[str], None], test_database_url: str
    ) -> None:
        app_pointed_at(test_database_url)

        response = await _probe("/readyz")

        assert response.status_code == 200
        assert response.json() == {"ready": True, "checks": {"database": "ok"}}

    async def test_a_database_with_no_version_table_is_refused(
        self, app_pointed_at: Callable[[str], None], blank_database: str
    ) -> None:
        """Nothing has ever been migrated here."""
        app_pointed_at(blank_database)

        response = await _probe("/readyz")

        assert response.status_code == 503
        assert response.json()["ready"] is False

    async def test_a_database_whose_schema_was_downgraded_away_is_refused(
        self, app_pointed_at: Callable[[str], None], blank_database: str
    ) -> None:
        """``alembic_version`` exists and is empty — the state a downgrade leaves.

        This is the case the previous check reported as ``ok``: it asked
        whether the table could be selected from, and an empty table answers
        that question yes while holding none of the schema the API needs.
        """
        _apply_revision(blank_database, None)
        app_pointed_at(blank_database)

        response = await _probe("/readyz")

        assert response.status_code == 503
        assert response.json()["checks"]["database"] == "error: no migration applied"

    async def test_a_database_behind_the_expected_revision_is_refused(
        self, app_pointed_at: Callable[[str], None], blank_database: str
    ) -> None:
        """A schema one migration old serves traffic that fails on first query."""
        _apply_revision(blank_database, "0000_something_older")
        app_pointed_at(blank_database)

        response = await _probe("/readyz")

        assert response.status_code == 503
        detail = response.json()["checks"]["database"]
        assert "0000_something_older" in detail
        assert EXPECTED_REVISION in detail

    async def test_an_unreachable_database_is_refused(
        self, app_pointed_at: Callable[[str], None], test_database_url: str
    ) -> None:
        """The probe reports the failure rather than propagating it.

        A readiness endpoint that raises returns 500, which a load balancer
        reads as a broken application rather than an unready one.
        """
        app_pointed_at(test_database_url.replace("/tamra_test", "/tamra_absent"))

        response = await _probe("/readyz")

        assert response.status_code == 503
        assert response.json()["checks"]["database"].startswith("error:")
