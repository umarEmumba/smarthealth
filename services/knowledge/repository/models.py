"""Knowledge's ORM models: generations, documents, chunks (D-23, A19, A23, A26c) and the
freshness tables `dirty_sources` and `processed_events` (FRESH-02, knowledge_0003).

`knowledge_db` holds the chunk store. A `generation` is one versioned snapshot of one
source (a corpus document, or one catalog entity type); at most one is `active` and at
most one `building` per source, enforced by partial unique indexes. `chunks` belong to
a generation; `chunks.embedding` is `vector(384)` and NULL only while a building
generation is staged. HNSW also indexes `building` and `retired` rows, so a retrieval
query must join `generations.status = 'active'` in the same statement (Phase 6).

The `vector` extension is provisioned by the db-init job (D-04), never by this package.

Knowledge declares its OWN `DeclarativeBase` (never a shared one; RESEARCH
Pitfall 2). Async-only per CLAUDE.md. Index and constraint names match migration
knowledge_0002 exactly, so `metadata.create_all` in a test schema produces the same
structure.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CHAR,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    SmallInteger,
    Text,
    UniqueConstraint,
    text as sql_text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# A19 widened by A23: the same literal the migration carries.
_RECORD_ORDINAL = "'^record(-[2-9]|-[1-9][0-9]+)?$'"
PAGE_RULE_A19 = (
    f"(ordinal ~ {_RECORD_ORDINAL} AND page IS NULL) "
    f"OR (ordinal !~ {_RECORD_ORDINAL} AND page IS NOT NULL AND page >= 1)"
)


class KnowledgeBase(DeclarativeBase):
    """Declarative base for Knowledge's tables only."""


class Generation(KnowledgeBase):
    """One versioned snapshot of one source; `candidate_keys` is the run's full key set (A26c)."""

    __tablename__ = "generations"
    __table_args__ = (
        CheckConstraint("source_kind IN ('document','catalog')", name="ck_generations_source_kind"),
        CheckConstraint("status IN ('building','active','retired')", name="ck_generations_status"),
        Index(
            "uq_generations_one_active",
            "source_kind",
            "source_id",
            unique=True,
            postgresql_where=sql_text("status = 'active'"),
        ),
        Index(
            "uq_generations_one_building",
            "source_kind",
            "source_id",
            unique=True,
            postgresql_where=sql_text("status = 'building'"),
        ),
        Index("ix_generations_source_status", "source_kind", "source_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=sql_text("gen_random_uuid()")
    )
    source_kind: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sql_text("now()")
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    candidate_keys: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'[]'::jsonb")
    )


class Document(KnowledgeBase):
    """One row per corpus document and per catalog entity type."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("source_kind IN ('document','catalog')", name="ck_documents_source_kind"),
        CheckConstraint("audience IN ('public','staff','admin')", name="ck_documents_audience"),
        CheckConstraint(
            "last_status IN ('unchanged','replaced','created','deleted','failed')",
            name="ck_documents_last_status",
        ),
        UniqueConstraint("source_kind", "source_id", name="uq_documents_source"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=sql_text("gen_random_uuid()")
    )
    source_kind: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    audience: Mapped[str] = mapped_column(Text, nullable=False)
    clinic_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    last_status: Mapped[str | None] = mapped_column(Text, nullable=True)


class Chunk(KnowledgeBase):
    """One retrievable unit with its nine provenance columns and its vector."""

    __tablename__ = "chunks"
    __table_args__ = (
        CheckConstraint("audience IN ('public','staff','admin')", name="ck_chunks_audience"),
        CheckConstraint("dimension = 384", name="ck_chunks_dimension"),
        CheckConstraint(PAGE_RULE_A19, name="ck_chunks_page_a19"),
        UniqueConstraint("generation_id", "document_id", "ordinal", name="uq_chunks_generation_key"),
        Index("ix_chunks_generation_id", "generation_id"),
        Index(
            "ix_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=sql_text("gen_random_uuid()")
    )
    generation_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("generations.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(Text, nullable=False)
    ordinal: Mapped[str] = mapped_column(Text, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section: Mapped[str | None] = mapped_column(Text, nullable=True)
    clinic_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    audience: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    dimension: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    chunker_version: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(384), nullable=True)


class DirtySource(KnowledgeBase):
    """One marker per (source type, source id) that a change signal touched (FRESH-02).

    A burst of events for one provider is one row with a rising `event_count`. The row
    holds a source type and an id only: no payload text, no patient or appointment data.
    """

    __tablename__ = "dirty_sources"
    __table_args__ = (
        PrimaryKeyConstraint("source_type", "source_id", name="pk_dirty_sources"),
        CheckConstraint("source_type IN ('provider_availability')", name="ck_dirty_sources_source_type"),
        CheckConstraint("event_count >= 1", name="ck_dirty_sources_event_count"),
        CheckConstraint("first_marked_at <= last_marked_at", name="ck_dirty_sources_order"),
    )

    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    first_marked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sql_text("now()")
    )
    last_marked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sql_text("now()")
    )
    event_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=sql_text("1"))


class ProcessedEvent(KnowledgeBase):
    """Same-transaction idempotency claims (`libs.events.idempotency.processed_events_table_ddl`)."""

    __tablename__ = "processed_events"
    __table_args__ = (PrimaryKeyConstraint("event_id", "consumer", name="processed_events_pkey"),)

    event_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    consumer: Mapped[str] = mapped_column(Text, nullable=False)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sql_text("now()")
    )
