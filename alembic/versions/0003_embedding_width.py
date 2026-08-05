"""narrow chunks.embedding to the default profile

Revision ID: 0003
Revises: 0002
Create Date: 2026-08-05

The column was built at 1024 on the strength of a comment claiming the
multilingual defaults in record 001 emit that width. Verified from the models'
own configs, e5-small is 384, e5-base 768, e5-large and bge-m3 1024 — true of
two and false of the one named as the default.

384 also keeps `intfloat/multilingual-e5-small` reachable: a better model at the
same width would then cost a re-embed and no DDL. Design record 009.
"""

from collections.abc import Sequence

import pgvector.sqlalchemy
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The index is bound to the column type, so it goes and comes back. Nothing
    # is embedded yet; once something is, this migration is a full re-embed
    # rather than a widening — which is what `documents.embedding_profile`
    # exists to make identifiable.
    op.drop_index("ix_chunks_embedding_hnsw", table_name="chunks", postgresql_using="hnsw")
    op.execute("UPDATE chunks SET embedding = NULL")
    op.alter_column(
        "chunks",
        "embedding",
        type_=pgvector.sqlalchemy.Vector(384),
        existing_type=pgvector.sqlalchemy.Vector(1024),
        existing_nullable=True,
        postgresql_using="NULL",
    )
    op.create_index(
        "ix_chunks_embedding_hnsw",
        "chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_chunks_embedding_hnsw", table_name="chunks", postgresql_using="hnsw")
    op.execute("UPDATE chunks SET embedding = NULL")
    op.alter_column(
        "chunks",
        "embedding",
        type_=pgvector.sqlalchemy.Vector(1024),
        existing_type=pgvector.sqlalchemy.Vector(384),
        existing_nullable=True,
        postgresql_using="NULL",
    )
    op.create_index(
        "ix_chunks_embedding_hnsw",
        "chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
