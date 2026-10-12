"""Repository implementations for persisting daily bars and ingestion audit logs."""

from collections.abc import Sequence
from datetime import date
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from niftylens.common.exceptions import DatabaseConnectionError
from niftylens.storage.models import (
    CorporateActionModel,
    DailyBarModel,
    IngestionAuditModel,
)


class DailyBarRepository:
    """Repository managing persistence, upsert, and retrieval of DailyBarModel entities."""

    def __init__(self, session: Session) -> None:
        """Initialize repository with an active SQLAlchemy session."""
        self.session = session

    def upsert_bars(self, records: Sequence[dict]) -> int:
        """Idempotently persist canonical daily bar records.

        Conflict Policy:
            On conflict on (symbol, trade_date), existing records are updated with the
            new observation values and latest retrieved_at timestamp.
            Repeated ingestion of the same range does NOT produce duplicate rows.

        Args:
            records: List of dictionaries matching the canonical daily bar schema.

        Returns:
            Number of records upserted.

        Raises:
            DatabaseConnectionError: If database execution fails.
        """
        if not records:
            return 0

        try:
            dialect_name = self.session.bind.dialect.name if self.session.bind else "sqlite"

            if dialect_name == "sqlite":
                stmt = sqlite_insert(DailyBarModel).values(list(records))
                update_dict = {
                    "open": stmt.excluded.open,
                    "high": stmt.excluded.high,
                    "low": stmt.excluded.low,
                    "close": stmt.excluded.close,
                    "volume": stmt.excluded.volume,
                    "source": stmt.excluded.source,
                    "retrieved_at": stmt.excluded.retrieved_at,
                    "turnover": stmt.excluded.turnover,
                    "vwap": stmt.excluded.vwap,
                }
                upsert_stmt = stmt.on_conflict_do_update(
                    index_elements=["symbol", "trade_date"],
                    set_=update_dict,
                )
                self.session.execute(upsert_stmt)
            elif dialect_name == "postgresql":
                from sqlalchemy.dialects.postgresql import insert as pg_insert

                stmt = pg_insert(DailyBarModel).values(list(records))
                update_dict = {
                    "open": stmt.excluded.open,
                    "high": stmt.excluded.high,
                    "low": stmt.excluded.low,
                    "close": stmt.excluded.close,
                    "volume": stmt.excluded.volume,
                    "source": stmt.excluded.source,
                    "retrieved_at": stmt.excluded.retrieved_at,
                    "turnover": stmt.excluded.turnover,
                    "vwap": stmt.excluded.vwap,
                }
                upsert_stmt = stmt.on_conflict_do_update(
                    constraint="uq_daily_bars_symbol_trade_date",
                    set_=update_dict,
                )
                self.session.execute(upsert_stmt)
            else:
                # Portable fallback for other engines
                for rec in records:
                    existing = self.session.execute(
                        select(DailyBarModel).where(
                            DailyBarModel.symbol == rec["symbol"],
                            DailyBarModel.trade_date == rec["trade_date"],
                        )
                    ).scalar_one_or_none()

                    if existing:
                        for k, v in rec.items():
                            setattr(existing, k, v)
                    else:
                        self.session.add(DailyBarModel(**rec))

            self.session.flush()
            return len(records)
        except Exception as exc:
            raise DatabaseConnectionError(f"Failed to upsert daily bars: {exc}") from exc

    def get_bars(
        self,
        symbol: str,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> pd.DataFrame:
        """Retrieve historical daily bars as a Pandas DataFrame sorted by date."""
        query = select(DailyBarModel).where(DailyBarModel.symbol == symbol.upper())

        if start_date:
            query = query.where(DailyBarModel.trade_date >= start_date)
        if end_date:
            query = query.where(DailyBarModel.trade_date <= end_date)

        query = query.order_by(DailyBarModel.trade_date.asc())

        results = self.session.execute(query).scalars().all()
        if not results:
            return pd.DataFrame()

        rows = [
            {
                "symbol": r.symbol,
                "trade_date": r.trade_date,
                "open": r.open,
                "high": r.high,
                "low": r.low,
                "close": r.close,
                "volume": r.volume,
                "source": r.source,
                "retrieved_at": r.retrieved_at,
                "turnover": r.turnover,
                "vwap": r.vwap,
            }
            for r in results
        ]
        return pd.DataFrame(rows)

    def count_bars(self, symbol: str | None = None) -> int:
        """Count total bars persisted, optionally filtered by symbol."""
        from sqlalchemy import func

        stmt = select(func.count(DailyBarModel.id))
        if symbol:
            stmt = stmt.where(DailyBarModel.symbol == symbol.upper())
        return self.session.execute(stmt).scalar_one()

    # Convenience alias for test parity
    get_bars_as_dataframe = get_bars


class IngestionAuditRepository:
    """Repository managing persistence and retrieval of IngestionAuditModel records."""

    def __init__(self, session: Session) -> None:
        """Initialize repository with an active SQLAlchemy session."""
        self.session = session

    def record_audit(self, audit: IngestionAuditModel) -> IngestionAuditModel:
        """Insert an audit log entry."""
        try:
            self.session.add(audit)
            self.session.flush()
            return audit
        except Exception as exc:
            raise DatabaseConnectionError(f"Failed to record ingestion audit: {exc}") from exc

    def get_audit(self, run_id: str) -> IngestionAuditModel | None:
        """Retrieve audit log entry by unique run_id."""
        stmt = select(IngestionAuditModel).where(IngestionAuditModel.run_id == run_id)
        return self.session.execute(stmt).scalar_one_or_none()

    def list_audits(self, symbol: str | None = None, limit: int = 50) -> list[IngestionAuditModel]:
        """List recent audit log entries, optionally filtered by symbol."""
        stmt = select(IngestionAuditModel)
        if symbol:
            stmt = stmt.where(IngestionAuditModel.symbol == symbol.upper())
        stmt = stmt.order_by(IngestionAuditModel.started_at.desc()).limit(limit)
        return list(self.session.execute(stmt).scalars().all())


class CorporateActionRepository:
    """Repository managing persistence and retrieval of CorporateActionModel entities."""

    def __init__(self, session: Session) -> None:
        """Initialize repository with an active SQLAlchemy session."""
        self.session = session

    def _to_model(self, event: Any) -> CorporateActionModel:
        """Convert a domain CorporateActionEvent into a CorporateActionModel ORM entity."""
        if not getattr(event, "event_id", None):
            raise ValueError("Corporate action must have a non-empty event_id to be persisted")

        action_type_val = (
            event.action_type.value
            if hasattr(event.action_type, "value")
            else str(event.action_type)
        )
        return CorporateActionModel(
            event_id=event.event_id,
            symbol=event.symbol,
            action_type=action_type_val,
            ex_date=event.ex_date,
            announcement_date=event.announcement_date,
            record_date=event.record_date,
            payment_date=event.payment_date,
            ratio_numerator=event.ratio_numerator,
            ratio_denominator=event.ratio_denominator,
            dividend_amount=event.dividend_amount,
            currency=event.currency,
            source=event.source,
            is_synthetic=event.is_synthetic,
            is_valid=event.is_valid,
            notes=event.notes,
        )

    def upsert_action(self, action: Any) -> CorporateActionModel:
        """Idempotently persist a corporate action entity (accepts model or domain object)."""
        model = self._to_model(action) if not isinstance(action, CorporateActionModel) else action

        try:
            existing = self.session.execute(
                select(CorporateActionModel).where(CorporateActionModel.event_id == model.event_id)
            ).scalar_one_or_none()

            if existing:
                existing.symbol = model.symbol
                existing.action_type = model.action_type
                existing.ex_date = model.ex_date
                existing.announcement_date = model.announcement_date
                existing.record_date = model.record_date
                existing.payment_date = model.payment_date
                existing.ratio_numerator = model.ratio_numerator
                existing.ratio_denominator = model.ratio_denominator
                existing.dividend_amount = model.dividend_amount
                existing.currency = model.currency
                existing.source = model.source
                existing.is_synthetic = model.is_synthetic
                existing.is_valid = model.is_valid
                existing.notes = model.notes
                target = existing
            else:
                self.session.add(model)
                target = model

            self.session.flush()
            return target
        except Exception as exc:
            raise DatabaseConnectionError(f"Failed to upsert corporate action: {exc}") from exc

    def upsert_actions(self, actions: Sequence[Any]) -> int:
        """Idempotently persist a sequence of corporate action entities."""
        count = 0
        for act in actions:
            self.upsert_action(act)
            count += 1
        return count

    def get_actions(
        self,
        symbol: str,
        as_of_date: date | None = None,
        action_type: Any | None = None,
    ) -> list[CorporateActionModel]:
        """Retrieve corporate actions for symbol, optionally constrained by point-in-time as_of_date."""
        stmt = select(CorporateActionModel).where(
            CorporateActionModel.symbol == symbol.upper(),
            CorporateActionModel.is_valid == True,  # noqa: E712
        )
        if as_of_date:
            stmt = stmt.where(CorporateActionModel.ex_date <= as_of_date)
        if action_type is not None:
            type_val = action_type.value if hasattr(action_type, "value") else str(action_type)
            stmt = stmt.where(CorporateActionModel.action_type == type_val)

        stmt = stmt.order_by(CorporateActionModel.ex_date.asc())
        return list(self.session.execute(stmt).scalars().all())

    def delete_action(self, event_id: str) -> bool:
        """Delete a corporate action by event_id."""
        action = self.session.execute(
            select(CorporateActionModel).where(CorporateActionModel.event_id == event_id)
        ).scalar_one_or_none()
        if action:
            self.session.delete(action)
            self.session.flush()
            return True
        return False
