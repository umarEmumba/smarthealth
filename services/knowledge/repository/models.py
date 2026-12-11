"""Knowledge's declarative base. It owns no table in Phase 4 (D-11).

The document, chunk and generation tables arrive with the ingestion design in
Phase 5, so the vector column's dimension and index are not fixed early. Until
then `knowledge_db` holds only `alembic_version`; the `vector` extension is
provisioned by the db-init job (D-04), never by this package.

Knowledge declares its OWN `DeclarativeBase` (never a shared one; RESEARCH
Pitfall 2). Async-only per CLAUDE.md.
"""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class KnowledgeBase(DeclarativeBase):
    """Declarative base for Knowledge's tables only (none yet)."""
