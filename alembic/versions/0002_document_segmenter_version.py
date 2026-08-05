"""record the segmenter a document was indexed with

Revision ID: 0002
Revises: 0001
Create Date: 2026-08-05

Sits beside `parser_version`: both name a tool whose output the rows depend on
and whose upgrade invalidates them. A PyThaiNLP bump changes tokenisation with
no change to this codebase, and this column is what turns "re-ingest something"
into "re-ingest these documents" — design record 005.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Nullable: documents ingested before this column existed genuinely have no
    # answer, and a default would invent one that says they were segmented by a
    # version that never touched them.
    op.add_column("documents", sa.Column("segmenter_version", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "segmenter_version")
