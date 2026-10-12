"""Ingestion orchestration service coordinating adapters, snapshots, validation, and persistence."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session, sessionmaker

from config.settings import get_settings
from niftylens.adapters.base import BaseDataSourceAdapter
from niftylens.adapters.factory import AdapterFactory
from niftylens.common.exceptions import IngestionError
from niftylens.common.logger import logger
from niftylens.common.types import IngestionStatus
from niftylens.etl.normalizer import MarketDataNormalizer
from niftylens.storage.database import get_db_session, get_session_factory
from niftylens.storage.models import IngestionAuditModel
from niftylens.storage.repository import (
    CorporateActionRepository,
    DailyBarRepository,
    IngestionAuditRepository,
)
from niftylens.storage.snapshot import RawSnapshotStore


@dataclass
class IngestionReport:
    """Structured report returned upon completion of an ingestion cycle."""

    run_id: str
    provider: str
    symbol: str
    start_date: date
    end_date: date
    status: IngestionStatus
    fetched_count: int
    accepted_count: int
    rejected_count: int
    persisted_count: int
    started_at: datetime
    completed_at: datetime
    snapshot_id: str | None = None
    snapshot_checksum: str | None = None
    snapshot_path: str | None = None
    error_message: str | None = None
    rejected_records: list[dict[str, Any]] = field(default_factory=list)


class IngestionOrchestrator:
    """Orchestrates historical market data ingestion, raw archival, validation, and persistence."""

    def __init__(
        self,
        adapter: BaseDataSourceAdapter | None = None,
        snapshot_store: RawSnapshotStore | None = None,
        session_factory: sessionmaker[Session] | None = None,
    ) -> None:
        """Initialize orchestrator with optional dependencies.

        Args:
            adapter: Optional default adapter. If None, resolved via AdapterFactory.
            snapshot_store: Raw snapshot store. Defaults to standard local raw directory.
            session_factory: SQLAlchemy sessionmaker. Defaults to standard application factory.
        """
        self._default_adapter = adapter
        self.snapshot_store = snapshot_store or RawSnapshotStore()
        self.session_factory = session_factory or get_session_factory()

    def _validate_inputs(self, symbol: str, start_date: date, end_date: date) -> None:
        """Validate input parameters prior to calling external/synthetic adapters."""
        if not symbol or not symbol.strip():
            raise IngestionError("Symbol cannot be empty")
        if start_date > end_date:
            raise IngestionError(
                f"Invalid date range: start_date ({start_date}) cannot be after end_date ({end_date})"
            )

    def _filter_and_validate_rows(
        self,
        df: pd.DataFrame,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Separate normalized rows into accepted and rejected observations."""
        if df.empty:
            return [], []

        accepted: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []

        records = df.to_dict(orient="records")
        seen_keys: set[tuple[str, Any]] = set()
        for row in records:
            sym_key = str(row.get("symbol", "")).strip().upper()
            date_key = row.get("trade_date")
            unique_key = (sym_key, date_key)

            # Check duplicate symbol/date observations in batch
            if unique_key in seen_keys:
                row["_rejection_reason"] = f"Duplicate observation for {unique_key} in batch"
                rejected.append(row)
                continue

            # Check price positivity
            prices = [row.get("open"), row.get("high"), row.get("low"), row.get("close")]
            if any(p is None or p <= 0 for p in prices):
                row["_rejection_reason"] = "Non-positive or null price detected"
                rejected.append(row)
                continue

            # Check volume
            vol = row.get("volume")
            if vol is None or vol < 0:
                row["_rejection_reason"] = "Negative or null volume detected"
                rejected.append(row)
                continue

            # Check bar price invariants
            core_max = max(row["open"], row["close"])
            core_min = min(row["open"], row["close"])
            if row["high"] < core_max:
                row["_rejection_reason"] = f"High ({row['high']}) < max(open, close) ({core_max})"
                rejected.append(row)
                continue
            if row["low"] > core_min:
                row["_rejection_reason"] = f"Low ({row['low']}) > min(open, close) ({core_min})"
                rejected.append(row)
                continue

            seen_keys.add(unique_key)
            accepted.append(row)

        return accepted, rejected

    def ingest(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
        provider: str | None = None,
        **adapter_kwargs: Any,
    ) -> IngestionReport:
        """Execute a full ingestion cycle for the specified symbol and date range.

        Steps:
            1. Validates requested symbol and date range.
            2. Resolves and calls the data adapter.
            3. Archives the raw result to snapshot store (preserves auditability even if downstream fails).
            4. Normalizes raw payload using MarketDataNormalizer.
            5. Filters and separates valid observations from corrupt/rejected rows.
            6. Persists accepted observations into the database using idempotent upsert.
            7. Records the cycle's audit log entry.
            8. Returns structured IngestionReport.
        """
        run_id = str(uuid.uuid4())
        started_at = datetime.now(UTC)
        sym = symbol.strip().upper()
        provider_name = (
            provider
            or (
                self._default_adapter.provider_name
                if self._default_adapter
                else get_settings().default_data_provider
            )
        ).upper()

        logger.info(
            f"Initiating ingestion cycle [{run_id}] for {sym} ({start_date} to {end_date}) via {provider_name}"
        )

        # 1. Input validation
        try:
            self._validate_inputs(sym, start_date, end_date)
        except Exception as exc:
            completed_at = datetime.now(UTC)
            error_msg = str(exc)
            logger.error(f"Ingestion [{run_id}] failed input validation: {error_msg}")
            self._record_audit_safely(
                run_id=run_id,
                provider=provider_name,
                symbol=sym,
                start_date=start_date,
                end_date=end_date,
                status=IngestionStatus.FAILED,
                fetched_count=0,
                accepted_count=0,
                rejected_count=0,
                persisted_count=0,
                started_at=started_at,
                completed_at=completed_at,
                error_message=error_msg,
            )
            return IngestionReport(
                run_id=run_id,
                provider=provider_name,
                symbol=sym,
                start_date=start_date,
                end_date=end_date,
                status=IngestionStatus.FAILED,
                fetched_count=0,
                accepted_count=0,
                rejected_count=0,
                persisted_count=0,
                started_at=started_at,
                completed_at=completed_at,
                error_message=error_msg,
            )

        # 2. Call adapter
        adapter = self._default_adapter or AdapterFactory.get_adapter(provider_name)
        try:
            adapter_result = adapter.fetch_daily_bars(sym, start_date, end_date, **adapter_kwargs)
        except Exception as exc:
            completed_at = datetime.now(UTC)
            error_msg = f"Adapter fetch failure: {exc}"
            logger.error(f"Ingestion [{run_id}] adapter error: {error_msg}")
            self._record_audit_safely(
                run_id=run_id,
                provider=provider_name,
                symbol=sym,
                start_date=start_date,
                end_date=end_date,
                status=IngestionStatus.FAILED,
                fetched_count=0,
                accepted_count=0,
                rejected_count=0,
                persisted_count=0,
                started_at=started_at,
                completed_at=completed_at,
                error_message=error_msg,
            )
            return IngestionReport(
                run_id=run_id,
                provider=provider_name,
                symbol=sym,
                start_date=start_date,
                end_date=end_date,
                status=IngestionStatus.FAILED,
                fetched_count=0,
                accepted_count=0,
                rejected_count=0,
                persisted_count=0,
                started_at=started_at,
                completed_at=completed_at,
                error_message=error_msg,
            )

        fetched_count = adapter_result.record_count

        # 3. Check for empty adapter results (e.g. weekend or holiday query)
        if adapter_result.status == IngestionStatus.EMPTY or adapter_result.data.empty:
            completed_at = datetime.now(UTC)
            logger.info(f"Ingestion [{run_id}] retrieved 0 observations (status=EMPTY)")
            self._record_audit_safely(
                run_id=run_id,
                provider=provider_name,
                symbol=sym,
                start_date=start_date,
                end_date=end_date,
                status=IngestionStatus.EMPTY,
                fetched_count=0,
                accepted_count=0,
                rejected_count=0,
                persisted_count=0,
                started_at=started_at,
                completed_at=completed_at,
            )
            return IngestionReport(
                run_id=run_id,
                provider=provider_name,
                symbol=sym,
                start_date=start_date,
                end_date=end_date,
                status=IngestionStatus.EMPTY,
                fetched_count=0,
                accepted_count=0,
                rejected_count=0,
                persisted_count=0,
                started_at=started_at,
                completed_at=completed_at,
            )

        # 4. Raw snapshot archival (preserves raw truth before any transformation)
        snapshot_id = None
        snapshot_checksum = None
        snapshot_path = None
        try:
            snapshot = self.snapshot_store.save(adapter_result)
            snapshot_id = snapshot.metadata.snapshot_id
            snapshot_checksum = snapshot.metadata.sha256_checksum
            snapshot_path = snapshot.metadata.file_path
            logger.info(f"Raw snapshot saved: id={snapshot_id}, sha256={snapshot_checksum[:8]}...")
        except Exception as exc:
            completed_at = datetime.now(UTC)
            error_msg = f"Snapshot archival failure: {exc}"
            logger.error(f"Ingestion [{run_id}] snapshot error: {error_msg}")
            self._record_audit_safely(
                run_id=run_id,
                provider=provider_name,
                symbol=sym,
                start_date=start_date,
                end_date=end_date,
                status=IngestionStatus.FAILED,
                fetched_count=fetched_count,
                accepted_count=0,
                rejected_count=fetched_count,
                persisted_count=0,
                started_at=started_at,
                completed_at=completed_at,
                error_message=error_msg,
            )
            return IngestionReport(
                run_id=run_id,
                provider=provider_name,
                symbol=sym,
                start_date=start_date,
                end_date=end_date,
                status=IngestionStatus.FAILED,
                fetched_count=fetched_count,
                accepted_count=0,
                rejected_count=fetched_count,
                persisted_count=0,
                started_at=started_at,
                completed_at=completed_at,
                error_message=error_msg,
            )

        # 5. Normalization
        try:
            normalized_df = MarketDataNormalizer.normalize_daily_bars(
                adapter_result.data,
                source_name=provider_name,
                retrieved_at=adapter_result.retrieved_at,
            )
        except Exception as exc:
            # If batch validation or normalization fails, attempt row-by-row filtering
            logger.warning(
                f"Batch normalization raised '{exc}'; falling back to row-by-row cleaning."
            )
            normalized_df = adapter_result.data.copy()

        # 6. Separate accepted vs rejected observations
        accepted_rows, rejected_rows = self._filter_and_validate_rows(normalized_df)
        accepted_count = len(accepted_rows)
        rejected_count = len(rejected_rows)

        # 7. Persistence & status determination
        persisted_count = 0
        final_status: IngestionStatus
        error_msg = None

        if accepted_count == 0:
            final_status = IngestionStatus.FAILED
            error_msg = f"All {fetched_count} records were rejected during quality validation."
            logger.error(f"Ingestion [{run_id}] failed: {error_msg}")
        else:
            try:
                with get_db_session(self.session_factory) as session:
                    bar_repo = DailyBarRepository(session)
                    # Clean internal helper keys prior to database insert
                    clean_bars = [
                        {k: v for k, v in row.items() if not k.startswith("_")}
                        for row in accepted_rows
                    ]
                    persisted_count = bar_repo.upsert_bars(clean_bars)

                    # Persist corporate actions if emitted by adapter
                    if adapter_result.metadata and "corporate_actions" in adapter_result.metadata:
                        corp_actions = adapter_result.metadata["corporate_actions"]
                        if corp_actions:
                            corp_repo = CorporateActionRepository(session)
                            corp_repo.upsert_actions(corp_actions)
                            logger.info(
                                f"Ingestion [{run_id}] persisted {len(corp_actions)} corporate actions for {sym}"
                            )

                if rejected_count > 0:
                    final_status = IngestionStatus.PARTIAL
                    error_msg = f"{rejected_count} out of {fetched_count} records failed validation and were excluded."
                else:
                    final_status = IngestionStatus.SUCCESS

                logger.info(
                    f"Ingestion [{run_id}] persisted {persisted_count} records (status={final_status.value})"
                )
            except Exception as exc:
                final_status = IngestionStatus.FAILED
                error_msg = f"Database persistence failure: {exc}"
                logger.error(f"Ingestion [{run_id}] persistence failure: {error_msg}")

        completed_at = datetime.now(UTC)

        # 8. Record audit trail
        self._record_audit_safely(
            run_id=run_id,
            provider=provider_name,
            symbol=sym,
            start_date=start_date,
            end_date=end_date,
            status=final_status,
            fetched_count=fetched_count,
            accepted_count=accepted_count,
            rejected_count=rejected_count,
            persisted_count=persisted_count,
            snapshot_id=snapshot_id,
            snapshot_checksum=snapshot_checksum,
            snapshot_path=snapshot_path,
            error_message=error_msg,
            started_at=started_at,
            completed_at=completed_at,
        )

        return IngestionReport(
            run_id=run_id,
            provider=provider_name,
            symbol=sym,
            start_date=start_date,
            end_date=end_date,
            status=final_status,
            fetched_count=fetched_count,
            accepted_count=accepted_count,
            rejected_count=rejected_count,
            persisted_count=persisted_count,
            snapshot_id=snapshot_id,
            snapshot_checksum=snapshot_checksum,
            snapshot_path=snapshot_path,
            started_at=started_at,
            completed_at=completed_at,
            error_message=error_msg,
            rejected_records=rejected_rows,
        )

    def _record_audit_safely(
        self,
        run_id: str,
        provider: str,
        symbol: str,
        start_date: date,
        end_date: date,
        status: IngestionStatus,
        fetched_count: int,
        accepted_count: int,
        rejected_count: int,
        persisted_count: int,
        started_at: datetime,
        completed_at: datetime,
        snapshot_id: str | None = None,
        snapshot_checksum: str | None = None,
        snapshot_path: str | None = None,
        error_message: str | None = None,
    ) -> None:
        """Persist audit record safely without raising exceptions that would mask the pipeline outcome."""
        try:
            with get_db_session(self.session_factory) as session:
                audit_repo = IngestionAuditRepository(session)
                audit_repo.record_audit(
                    IngestionAuditModel(
                        run_id=run_id,
                        provider=provider,
                        dataset="DAILY_OHLCV",
                        symbol=symbol,
                        start_date=start_date,
                        end_date=end_date,
                        status=status.value,
                        fetched_count=fetched_count,
                        accepted_count=accepted_count,
                        rejected_count=rejected_count,
                        persisted_count=persisted_count,
                        snapshot_id=snapshot_id,
                        snapshot_checksum=snapshot_checksum,
                        snapshot_path=snapshot_path,
                        error_message=error_message,
                        started_at=started_at,
                        completed_at=completed_at,
                    )
                )
        except Exception as exc:
            logger.error(f"Failed to record ingestion audit for [{run_id}]: {exc}")
