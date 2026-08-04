"""Test fixtures.

Integration tests run against a real Postgres with pgvector, not a stub. The
schema being exercised is mostly Postgres-specific — generated columns, HNSW,
partial indexes, CHECK constraints — so a stubbed database would test nothing
that matters here.

The suite creates and drops its own database, so it never touches the
development one.
"""

import os
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from urllib.parse import urlsplit, urlunsplit

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from tamra.core.config import get_settings
from tamra.db.session import get_engine

TEST_DATABASE = "tamra_test"


def _with_database(url: str, database: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{database}"))


@pytest.fixture(scope="session")
def test_database_url() -> Iterator[str]:
    """Create a database for the run, migrate it, and drop it afterwards."""
    base = get_settings().database_url
    # psycopg 3 drives the sync engine too, so the DSN needs no rewriting.
    admin_url = _with_database(base, "postgres")
    target = _with_database(base, TEST_DATABASE)

    admin = sa.create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{TEST_DATABASE}" WITH (FORCE)'))
        conn.execute(sa.text(f'CREATE DATABASE "{TEST_DATABASE}"'))

    config = Config("alembic.ini")
    # env.py reads the URL from settings, so point settings at the test database
    # for the duration of the migration.
    os.environ["TAMRA_DATABASE_URL"] = target
    get_settings.cache_clear()
    command.upgrade(config, "head")

    yield target

    with admin.connect() as conn:
        conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{TEST_DATABASE}" WITH (FORCE)'))
    admin.dispose()
    os.environ.pop("TAMRA_DATABASE_URL", None)
    get_settings.cache_clear()


@pytest.fixture
async def blank_database(test_database_url: str) -> AsyncIterator[str]:
    """An empty database, created and dropped around one test.

    The readiness probe's interesting answers are the ones it gives about a
    database that is *not* ready, and those states cannot be faked: an empty
    ``alembic_version`` and a missing one are different rows in ``pg_catalog``,
    and only Postgres can tell them apart.
    """
    name = f"tamra_probe_{uuid.uuid4().hex[:8]}"
    admin = sa.create_engine(
        _with_database(test_database_url, "postgres"), isolation_level="AUTOCOMMIT"
    )
    with admin.connect() as conn:
        conn.execute(sa.text(f'CREATE DATABASE "{name}"'))

    yield _with_database(test_database_url, name)

    with admin.connect() as conn:
        conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture
async def app_pointed_at(
    test_database_url: str,
) -> AsyncIterator[Callable[[str], None]]:
    """Repoint the application's engine at a chosen database for one test.

    ``/readyz`` reads through ``get_engine()``, which is process-wide and
    cached, so observing the probe against a particular database means
    replacing that engine rather than passing one in. Restoring it afterwards
    is what stops these tests leaking their database choice into whichever test
    happens to run next — the coupling that let a probe assertion pass for
    reasons unrelated to the probe.
    """

    def use(url: str) -> None:
        os.environ["TAMRA_DATABASE_URL"] = url
        get_settings.cache_clear()
        get_engine.cache_clear()

    yield use

    await get_engine().dispose()
    use(test_database_url)


@pytest.fixture
async def session(test_database_url: str) -> AsyncIterator[AsyncSession]:
    """A session whose work is rolled back when the test ends.

    Each test runs inside a transaction that is never committed, so tests see a
    clean database without paying to recreate the schema between them.
    """
    engine = create_async_engine(test_database_url)
    async with engine.connect() as conn:
        transaction = await conn.begin()
        maker = async_sessionmaker(
            bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        async with maker() as db_session:
            yield db_session
        await transaction.rollback()
    await engine.dispose()
