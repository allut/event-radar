"""Drop sources.enabled: 0.1.42 no longer reads or sets it. Whether a source runs
is the runtime value sources.<slug>.enabled (ADR 0007).

Revision ID: 0075
Revises: 0074
Create Date: 2026-12-28
"""

import sqlalchemy as sa
from alembic import op

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("sources", "enabled")


def downgrade() -> None:
    op.add_column(
        "sources",
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
