"""Migration round-trip and model/migration drift.

Two failures these catch, both of which are invisible until the worst moment:

* a ``downgrade`` that does not actually reverse its ``upgrade``, discovered
  during a rollback
* a model changed without a migration, discovered when the code meets a
  database built from the migrations
"""

import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory

from tamra.db.base import Base
from tamra.db.revision import EXPECTED_REVISION


def _alembic_config() -> Config:
    return Config("alembic.ini")


def test_models_and_migrations_agree(test_database_url: str) -> None:
    """The schema built by the migrations matches the models exactly.

    Anything else means someone edited a model and forgot the migration, and
    the difference would only surface where it costs the most.
    """
    engine = sa.create_engine(test_database_url)
    with engine.connect() as conn:
        context = MigrationContext.configure(
            conn, opts={"compare_type": True, "compare_server_default": True}
        )
        diff = compare_metadata(context, Base.metadata)
    engine.dispose()

    assert diff == [], f"models and migrations have drifted: {diff}"


def test_the_expected_revision_is_the_current_head() -> None:
    """Keeps the constant the readiness probe compares against honest.

    ``EXPECTED_REVISION`` is declared in source rather than read from
    ``alembic/`` at runtime, because the API image ships ``src/`` alone. The
    cost of that is a constant someone can forget to update when adding a
    migration — so forgetting fails here, loudly, instead of turning the
    readiness probe into a lie that reports a stale schema as ready.
    """
    head = ScriptDirectory.from_config(_alembic_config()).get_current_head()

    assert head == EXPECTED_REVISION


def test_downgrade_reverses_upgrade(test_database_url: str) -> None:
    """A migration that cannot be undone is a migration nobody dares apply."""
    config = _alembic_config()
    engine = sa.create_engine(test_database_url)

    def table_names() -> set[str]:
        with engine.connect() as conn:
            return set(sa.inspect(conn).get_table_names())

    before = table_names()
    assert "chunks" in before

    command.downgrade(config, "base")
    assert table_names() - {"alembic_version"} == set()

    command.upgrade(config, "head")
    assert table_names() == before

    engine.dispose()


def test_pgvector_extension_is_installed_by_the_migration(test_database_url: str) -> None:
    """The migration owns the extension.

    Autogenerate does not emit ``CREATE EXTENSION``, so this is hand-written and
    exactly the kind of line a later regeneration silently drops.
    """
    engine = sa.create_engine(test_database_url)
    with engine.connect() as conn:
        version = conn.scalar(sa.text("SELECT extversion FROM pg_extension WHERE extname='vector'"))
    engine.dispose()

    assert version is not None


def test_vector_and_lexical_indexes_exist(test_database_url: str) -> None:
    """Both halves of hybrid retrieval need their index.

    Without them retrieval still returns correct results by sequential scan, so
    nothing fails — it just gets slower as the corpus grows, which is the least
    detectable kind of regression.
    """
    engine = sa.create_engine(test_database_url)
    with engine.connect() as conn:
        indexes = {
            row[0]: row[1]
            for row in conn.execute(
                sa.text("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'chunks'")
            )
        }
    engine.dispose()

    assert "hnsw" in indexes["ix_chunks_embedding_hnsw"]
    assert "vector_cosine_ops" in indexes["ix_chunks_embedding_hnsw"]
    assert "gin" in indexes["ix_chunks_tsv"]
