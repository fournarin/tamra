"""Documents and chunks — the tables retrieval reads.

Shapes follow design record 002. The two decisions the schema encodes:

* ``chunks`` holds parents and children in one table linked by ``parent_id``.
  Children are embedded and retrieved; parents are what generation reads.
* A chunk records the character span it occupies in the document's extracted
  text, not just a page number, so a citation can highlight the sentence
  instead of pointing at the page it is somewhere on.
"""

import enum
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Computed,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from tamra.db.base import Base, CreatedAt, Timestamps, UUIDPrimaryKey, status_check

# The width of the default profile in record 009,
# sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2. Verified from the
# models' own configs rather than assumed: e5-small is 384, e5-base 768,
# e5-large and bge-m3 1024. An earlier note here claimed the multilingual
# defaults all emit 1024, which is true of two of them and false of the default.
#
# Changing this is a migration plus a full re-embed, which is why
# documents.embedding_profile records what produced each row.
EMBEDDING_DIMENSIONS = 384


class DocumentStatus(enum.StrEnum):
    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"


class Document(Base, UUIDPrimaryKey, Timestamps):
    __tablename__ = "documents"

    # Content address. A byte-identical re-upload resolves to this row instead
    # of indexing the same file twice (record 002, idempotency).
    sha256: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)

    title: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    mime: Mapped[str] = mapped_column(Text, nullable=False)

    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    # Extracted text lives in object storage, not in a column: it is read only
    # when a user opens a citation, and keeping it out keeps the hot path small.
    text_storage_key: Mapped[str | None] = mapped_column(Text)

    page_count: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=DocumentStatus.PENDING
    )

    # Character offsets are only meaningful against the parser that produced
    # them, so re-ingestion under a different parser rewrites chunks rather
    # than updating them.
    parser_version: Mapped[str | None] = mapped_column(Text)
    embedding_profile: Mapped[str | None] = mapped_column(Text)
    # The lexical half's equivalent of the two above. A PyThaiNLP upgrade
    # retokenises without any change here, and this is what says which
    # documents were built under the old segmenter — record 005.
    segmenter_version: Mapped[str | None] = mapped_column(Text)

    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )

    __table_args__ = (
        status_check("status", DocumentStatus, "status"),
        Index("ix_documents_status_created_at", "status", "created_at"),
    )


class Chunk(Base, UUIDPrimaryKey, CreatedAt):
    __tablename__ = "chunks"

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    # NULL for a parent. Children point at the parent whose text contains them.
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("chunks.id", ondelete="CASCADE"))

    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)

    page_from: Mapped[int | None] = mapped_column(Integer)
    page_to: Mapped[int | None] = mapped_column(Integer)

    # Offsets into the document's extracted-text artifact. Slicing that
    # artifact with them must reproduce `text` exactly — the property most
    # likely to break silently, and the one the chunker's tests assert.
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)

    # Children only. Parents are never retrieved directly, so embedding them
    # would double the index for no recall.
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))

    # Thai written with PyThaiNLP segmentation applied and tokens space-joined.
    # Postgres ships no Thai configuration and Thai has no inter-word spaces, so
    # to_tsvector over raw Thai yields one token for an entire phrase — lexical
    # search does not merely degrade, it stops working. Record 002 §Thai.
    lexeme_source: Mapped[str | None] = mapped_column(Text)
    tsv: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('simple', coalesce(lexeme_source, ''))", persisted=True),
    )

    document: Mapped[Document] = relationship(back_populates="chunks")
    children: Mapped[list["Chunk"]] = relationship(
        back_populates="parent", cascade="all, delete-orphan"
    )
    parent: Mapped["Chunk | None"] = relationship(back_populates="children", remote_side="Chunk.id")

    __table_args__ = (
        CheckConstraint("char_end > char_start", name="span_non_empty"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="not_self_parent"),
        # Ordinals are unique within their level. Two partial indexes rather
        # than one constraint over a nullable column, because NULLs compare as
        # distinct and a plain UNIQUE would not constrain parents at all.
        Index(
            "uq_chunks_parent_ordinal",
            "document_id",
            "ordinal",
            unique=True,
            postgresql_where="parent_id IS NULL",
        ),
        Index(
            "uq_chunks_child_ordinal",
            "document_id",
            "parent_id",
            "ordinal",
            unique=True,
            postgresql_where="parent_id IS NOT NULL",
        ),
        Index("ix_chunks_document_id", "document_id"),
        Index("ix_chunks_parent_id", "parent_id"),
        # Cosine. The provider normalises on the way in (record 009) — the
        # model itself returns norms of 3.3 to 5.4, so this operator class is
        # what keeps ranking correct, and vector_ip_ops would not be a free
        # swap for speed.
        Index(
            "ix_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_chunks_tsv", "tsv", postgresql_using="gin"),
    )


__all__ = ["EMBEDDING_DIMENSIONS", "Chunk", "Document", "DocumentStatus"]
