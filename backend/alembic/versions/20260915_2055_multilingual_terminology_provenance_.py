"""multilingual: terminology provenance fields

Adds per-variant provenance so regional-language clinical terminology is never
presented as validated without something to cite. See
docs/TERMINOLOGY_NORMALIZATION.md.

Additive only. Existing terminology rows are backfilled to ``unverified``, which
is the honest default: nothing about them is asserted by this migration. The
knowledge loader then sets the real level from the YAML on the next ingest, so no
row keeps a placeholder value in normal operation.

Revision ID: e493e0058543
Revises: dd8cdfd31d69
Create Date: 2026-09-15 20:55:03.603879
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e493e0058543"
down_revision: str | None = "dd8cdfd31d69"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # server_default backfills existing rows in the same statement, so the NOT
    # NULL constraint is satisfiable on a populated table. Autogenerate omits it
    # and the migration then fails against real data.
    op.add_column(
        "terminology_variants",
        sa.Column(
            "verification",
            sa.String(length=32),
            nullable=False,
            server_default="unverified",
        ),
    )
    op.add_column(
        "terminology_variants",
        sa.Column("verification_source", sa.Text(), nullable=True),
    )
    # The application always supplies the value explicitly, so drop the default
    # once the backfill is done: leaving it would let a future insert silently
    # claim "unverified" instead of failing loudly.
    #
    # SQLite, which the test suite uses, has no ALTER COLUMN, and emulating it via
    # batch mode would rebuild the table for no benefit - the default is harmless
    # there because tests always write the column explicitly. So this is applied
    # only on backends that support it.
    if op.get_bind().dialect.name != "sqlite":
        op.alter_column("terminology_variants", "verification", server_default=None)


def downgrade() -> None:
    op.drop_column("terminology_variants", "verification_source")
    op.drop_column("terminology_variants", "verification")
