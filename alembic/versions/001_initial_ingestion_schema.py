"""Initial schema for daily bars and ingestion audit.

Revision ID: 001_initial_schema
Revises: None
Create Date: 2026-10-12 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. daily_bars table
    op.create_table(
        "daily_bars",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("open", sa.Float(), nullable=False),
        sa.Column("high", sa.Float(), nullable=False),
        sa.Column("low", sa.Float(), nullable=False),
        sa.Column("close", sa.Float(), nullable=False),
        sa.Column("volume", sa.BigInteger(), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("turnover", sa.Float(), nullable=True),
        sa.Column("vwap", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("symbol", "trade_date", name="uq_daily_bars_symbol_trade_date"),
    )
    op.create_index("ix_daily_bars_symbol", "daily_bars", ["symbol"], unique=False)
    op.create_index("ix_daily_bars_trade_date", "daily_bars", ["trade_date"], unique=False)
    op.create_index("ix_daily_bars_sym_date", "daily_bars", ["symbol", "trade_date"], unique=False)

    # 2. ingestion_audit table
    op.create_table(
        "ingestion_audit",
        sa.Column("run_id", sa.String(length=36), nullable=False),
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("dataset", sa.String(length=50), nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("fetched_count", sa.Integer(), nullable=False),
        sa.Column("accepted_count", sa.Integer(), nullable=False),
        sa.Column("rejected_count", sa.Integer(), nullable=False),
        sa.Column("persisted_count", sa.Integer(), nullable=False),
        sa.Column("snapshot_id", sa.String(length=64), nullable=True),
        sa.Column("snapshot_checksum", sa.String(length=64), nullable=True),
        sa.Column("snapshot_path", sa.String(length=255), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("run_id"),
    )
    op.create_index("ix_ingestion_audit_provider", "ingestion_audit", ["provider"], unique=False)
    op.create_index("ix_ingestion_audit_symbol", "ingestion_audit", ["symbol"], unique=False)
    op.create_index("ix_ingestion_audit_status", "ingestion_audit", ["status"], unique=False)
    op.create_index(
        "ix_ingestion_audit_provider_sym", "ingestion_audit", ["provider", "symbol"], unique=False
    )


def downgrade() -> None:
    op.drop_table("ingestion_audit")
    op.drop_table("daily_bars")
