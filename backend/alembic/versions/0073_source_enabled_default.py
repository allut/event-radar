"""Give sources.enabled a database default, because the code no longer sets it.
Whether a source runs is a runtime value now (sources.<slug>.enabled, ADR 0007).
A later release drops the column: the version still running during this deploy
reads it.

Revision ID: 0073
Revises: 0072
Create Date: 2026-12-25
"""

import sqlalchemy as sa
from alembic import op

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("sources", "enabled", server_default=sa.true())


def downgrade() -> None:
    op.alter_column("sources", "enabled", server_default=None)
