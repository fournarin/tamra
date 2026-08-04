"""The migration revision this code is written against.

Declared in source rather than read from ``alembic/`` at runtime. The API image
ships ``src/`` alone, so a probe that reached for the script directory would
fail inside the container for a reason having nothing to do with the database
it is reporting on — and a readiness check that fails for its own reasons is
worse than none.

The cost is a constant that has to move when a migration is added.
``tests/db/test_migrations.py`` compares it against the real head, so
forgetting turns CI red rather than turning the readiness probe into a lie.
"""

EXPECTED_REVISION = "0001"

__all__ = ["EXPECTED_REVISION"]
