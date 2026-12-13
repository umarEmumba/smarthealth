"""Knowledge index freshness: processed_events, dirty_sources, chunk autovacuum (FRESH-02).

Revision ID: knowledge_0003
Revises: knowledge_0002
Create Date: 2026-12-13

Adds the two tables the `knowledge-index` consumer and the drain tick need:

* `processed_events` (the shared same-transaction idempotency table of
  `libs.events.idempotency`): a redelivered change signal is a no-op.
* `dirty_sources`: one row per (source type, source id) that a change signal marked.
  A burst of events for one provider is one row with a rising `event_count`, so the
  drain tick re-embeds once. The row holds a source type and a uuid only: no payload
  text, no patient or appointment data.

It also lowers the autovacuum scale factors on `chunks` to 0.02: carry-over and deletes
leave dead HNSW entries that autovacuum must clean promptly (research Pitfall 4).

The revision never creates or alters an extension (D-04). Downgrade drops only the two
tables created here and resets the two storage parameters.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from libs.events.idempotency import create_processed_events_table

# revision identifiers, used by Alembic.
revision: str = "knowledge_0003"
down_revision: Union[str, None] = "knowledge_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    create_processed_events_table(op)

    op.create_table(
        "dirty_sources",
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("first_marked_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_marked_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("event_count", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.PrimaryKeyConstraint("source_type", "source_id", name="pk_dirty_sources"),
        sa.CheckConstraint("source_type IN ('provider_availability')", name="ck_dirty_sources_source_type"),
        sa.CheckConstraint("event_count >= 1", name="ck_dirty_sources_event_count"),
        sa.CheckConstraint("first_marked_at <= last_marked_at", name="ck_dirty_sources_order"),
    )

    op.execute(
        "ALTER TABLE chunks SET ("
        "autovacuum_vacuum_scale_factor = 0.02, autovacuum_analyze_scale_factor = 0.02)"
    )


def downgrade() -> None:
    """Reset the two storage parameters, then drop only the two tables this revision created."""
    op.execute("ALTER TABLE chunks RESET (autovacuum_vacuum_scale_factor, autovacuum_analyze_scale_factor)")
    op.drop_table("dirty_sources")
    op.drop_table("processed_events")
