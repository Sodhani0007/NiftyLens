"""SQLAlchemy 2.0 ORM models for NiftyLens persistence and ingestion audit."""

from datetime import UTC, date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from niftylens.storage.database import Base


class DailyBarModel(Base):
    """Normalized historical daily OHLCV market observations.

    Persists canonical market observations with a unique constraint on
    (symbol, trade_date) ensuring idempotency across repeated ingestion runs.
    """

    __tablename__ = "daily_bars"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    open: Mapped[float] = mapped_column(Float, nullable=False)
    high: Mapped[float] = mapped_column(Float, nullable=False)
    low: Mapped[float] = mapped_column(Float, nullable=False)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    turnover: Mapped[float | None] = mapped_column(Float, nullable=True)
    vwap: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )

    __table_args__ = (
        UniqueConstraint("symbol", "trade_date", name="uq_daily_bars_symbol_trade_date"),
        Index("ix_daily_bars_sym_date", "symbol", "trade_date"),
    )

    def __repr__(self) -> str:
        return (
            f"<DailyBarModel(symbol='{self.symbol}', date='{self.trade_date}', close={self.close})>"
        )


class IngestionAuditModel(Base):
    """Audit trail tracking data ingestion cycles, record counts, and provenance."""

    __tablename__ = "ingestion_audit"

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    provider: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    dataset: Mapped[str] = mapped_column(String(50), nullable=False, default="DAILY_OHLCV")
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    fetched_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    accepted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    persisted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    snapshot_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    snapshot_checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)
    snapshot_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_ingestion_audit_provider_sym", "provider", "symbol"),)

    def __repr__(self) -> str:
        return f"<IngestionAuditModel(run_id='{self.run_id}', provider='{self.provider}', status='{self.status}')>"


class CorporateActionModel(Base):
    """Persisted corporate action events (splits, bonuses, cash dividends)."""

    __tablename__ = "corporate_actions"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    action_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    ex_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    announcement_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    record_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    payment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    ratio_numerator: Mapped[float | None] = mapped_column(Float, nullable=True)
    ratio_denominator: Mapped[float | None] = mapped_column(Float, nullable=True)
    dividend_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="INR")
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="MANUAL")
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )

    __table_args__ = (Index("ix_corp_actions_sym_exdate", "symbol", "ex_date"),)

    def __repr__(self) -> str:
        return f"<CorporateActionModel(event_id='{self.event_id}', symbol='{self.symbol}', type='{self.action_type}', ex_date='{self.ex_date}')>"
