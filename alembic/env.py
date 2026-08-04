"""Alembic environment.

Runs against a synchronous psycopg 3 connection. The application uses the async
variant of the same driver, so the DSN in ``tamra.core.config`` serves both and
there is no second URL to keep in step.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from tamra.core.config import get_settings
from tamra.db.base import Base

# Registers every table on Base.metadata. Without this import autogenerate sees
# an empty schema and would cheerfully write a migration dropping everything.
import tamra.db.models  # noqa: F401  isort:skip

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_url() -> str:
    # SQLAlchemy accepts the async DSN for the sync engine too — psycopg 3 is
    # one driver — but being explicit keeps the intent readable.
    return get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = _database_url()

    connectable = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
