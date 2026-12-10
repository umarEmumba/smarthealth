"""Knowledge chunk store: generations, documents and chunks (D-23, A19, A23, A26c).

Revision ID: knowledge_0002
Revises: knowledge_0001
Create Date: 2026-12-10

Creates exactly three tables under the `knowledge_svc` role. `chunks.embedding` is
`vector(384)` and NULL only while a building generation is being staged; the
dimension is a one-way door confirmed by the owner (`vector-384`, 05-06 Task 1).

The revision never creates or alters an extension (D-04): the db-init job installs
`vector` before any service starts and revision knowledge_0001 verifies it.

`ck_chunks_page_a19` is the owner-confirmed amendment A19 widened by A23: a document
chunk always carries a page (>= 1); a catalog-record chunk (ordinal `record` or
`record-N` for N >= 2, one per part of a multi-part record) stores NULL, so no
fabricated page can be stored. `page IS NOT NULL` is explicit because a SQL CHECK
accepts a NULL result: `NULL >= 1` alone would let a document chunk without a page through.
The pattern is written as a literal here because a
migration must not import application code.

`generations.candidate_keys` (A26c) holds the full candidate key set of the run that
staged the generation, so activation can recompute removed and carried rows without
any key list travelling through Temporal history.

Downgrade drops only the three tables created here, children first.
"""

from __future__ import annotations

from typing import Sequence, Union

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "knowledge_0002"
down_revision: Union[str, None] = "knowledge_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RECORD_ORDINAL = "'^record(-[2-9]|-[1-9][0-9]+)?$'"
_PAGE_RULE = (
    f"(ordinal ~ {_RECORD_ORDINAL} AND page IS NULL) "
    f"OR (ordinal !~ {_RECORD_ORDINAL} AND page IS NOT NULL AND page >= 1)"
)


def upgrade() -> None:
    op.create_table(
        "generations",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("source_kind", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "candidate_keys",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint("source_kind IN ('document','catalog')", name="ck_generations_source_kind"),
        sa.CheckConstraint("status IN ('building','active','retired')", name="ck_generations_status"),
    )
    op.create_index(
        "uq_generations_one_active",
        "generations",
        ["source_kind", "source_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(
        "uq_generations_one_building",
        "generations",
        ["source_kind", "source_id"],
        unique=True,
        postgresql_where=sa.text("status = 'building'"),
    )
    op.create_index(
        "ix_generations_source_status",
        "generations",
        ["source_kind", "source_id", "status"],
    )

    op.create_table(
        "documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("source_kind", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("audience", sa.Text(), nullable=False),
        sa.Column("clinic_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("content_hash", sa.CHAR(64), nullable=True),
        sa.Column("last_status", sa.Text(), nullable=True),
        sa.CheckConstraint("source_kind IN ('document','catalog')", name="ck_documents_source_kind"),
        sa.CheckConstraint("audience IN ('public','staff','admin')", name="ck_documents_audience"),
        sa.CheckConstraint(
            "last_status IN ('unchanged','replaced','created','deleted','failed')",
            name="ck_documents_last_status",
        ),
        sa.UniqueConstraint("source_kind", "source_id", name="uq_documents_source"),
    )

    op.create_table(
        "chunks",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column(
            "generation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("generations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.Column("ordinal", sa.Text(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("section", sa.Text(), nullable=True),
        sa.Column("clinic_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("audience", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("dimension", sa.SmallInteger(), nullable=False),
        sa.Column("chunker_version", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.CHAR(64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("embedding", pgvector.sqlalchemy.Vector(384), nullable=True),
        sa.CheckConstraint("audience IN ('public','staff','admin')", name="ck_chunks_audience"),
        sa.CheckConstraint("dimension = 384", name="ck_chunks_dimension"),
        sa.CheckConstraint(_PAGE_RULE, name="ck_chunks_page_a19"),
        sa.UniqueConstraint("generation_id", "document_id", "ordinal", name="uq_chunks_generation_key"),
    )
    op.create_index("ix_chunks_generation_id", "chunks", ["generation_id"])
    op.create_index(
        "ix_chunks_embedding_hnsw",
        "chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    """Drop only the three tables this revision created (indexes go with them)."""
    op.drop_table("chunks")
    op.drop_table("documents")
    op.drop_table("generations")
