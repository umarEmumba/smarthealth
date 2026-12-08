"""Knowledge baseline: a schema-version marker plus a check that `vector` is present.

Revision ID: knowledge_0001
Revises:
Create Date: 2026-12-08

Deliberately minimal (D-11). The chunk, document and generation tables arrive with
the ingestion design in Phase 5, so the vector column is not fixed early. This
revision creates no table.

It also never creates or alters an extension (D-04): extensions need a superuser,
the `knowledge_svc` role is not one, and the db-init job provisions `vector`
before any service starts. Online, the upgrade only verifies that the extension is
installed and fails with a message naming the db-init job when it is not, so a
missing prerequisite is reported at migration time and not on the first query.
Offline mode (`--sql`) emits only the version-table statements and touches nothing.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

# revision identifiers, used by Alembic.
revision: str = "knowledge_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_MISSING_EXTENSION = "extension 'vector' is missing: run the db-init job (superuser) first"


def upgrade() -> None:
    if context.is_offline_mode():
        return
    bind = op.get_bind()
    present = bind.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).scalar()
    if present is None:
        raise RuntimeError(_MISSING_EXTENSION)


def downgrade() -> None:
    """No-op: the revision created nothing."""
