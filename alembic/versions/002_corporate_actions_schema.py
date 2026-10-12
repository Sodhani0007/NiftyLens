"""Corporate actions schema migration.

Revision ID: 002_corporate_actions
Revises: 001_initial_schema
Create Date: 2026-10-12 01:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002_corporate_actions"
down_revision: str | None = "001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "corporate_actions",
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("action_type", sa.String(length=30), nullable=False),
        sa.Column("ex_date", sa.Date(), nullable=False),
        sa.Column("announcement_date", sa.Date(), nullable=True),
        sa.Column("record_date", sa.Date(), nullable=True),
        sa.Column("payment_date", sa.Date(), nullable=True),
        sa.Column("ratio_numerator", sa.Float(), nullable=True),
        sa.Column("ratio_denominator", sa.Float(), nullable=True),
        sa.Column("dividend_amount", sa.Float(), nullable=True),
        sa.Column("currency", sa.String(length=10), nullable=False, server_default="INR"),
        sa.Column("source", sa.String(length=50), nullable=False, server_default="MANUAL"),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_valid", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index("ix_corporate_actions_symbol", "corporate_actions", ["symbol"], unique=False)
    op.create_index(
        "ix_corporate_actions_action_type", "corporate_actions", ["action_type"], unique=False
    )
    op.create_index("ix_corporate_actions_ex_date", "corporate_actions", ["ex_date"], unique=False)
    op.create_index(
        "ix_corp_actions_sym_exdate", "corporate_actions", ["symbol", "ex_date"], unique=False
    )


def downgrade() -> None:
    op.drop_table("corporate_actions")
