"""Let event_classifications.model_used hold the longest model an admin can save.
It stores "{provider}/{model}", and an LLM provider's model is a runtime value now,
so a label over the old 50 characters would fail every classify batch.

Revision ID: 0074
Revises: 0073
Create Date: 2026-12-27
"""

import sqlalchemy as sa
from alembic import op

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Widening a varchar only changes the catalog: no table rewrite.
    op.alter_column(
        "event_classifications",
        "model_used",
        existing_type=sa.String(50),
        type_=sa.String(121),
        existing_nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "event_classifications",
        "model_used",
        existing_type=sa.String(121),
        type_=sa.String(50),
        existing_nullable=True,
        postgresql_using="left(model_used, 50)",
    )
