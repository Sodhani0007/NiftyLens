"""Domain types, enumerations, and value objects for NiftyLens."""

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any

import pandas as pd


class IngestionStatus(StrEnum):
    """Status outcomes for an ingestion cycle."""

    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    EMPTY = "EMPTY"


class Exchange(StrEnum):
    """Indian security exchanges."""

    NSE = "NSE"
    BSE = "BSE"


class CorporateActionType(StrEnum):
    """Types of corporate actions affecting share counts or cash flows."""

    STOCK_SPLIT = "STOCK_SPLIT"
    BONUS_ISSUE = "BONUS_ISSUE"
    CASH_DIVIDEND = "CASH_DIVIDEND"
    RIGHTS = "RIGHTS"

    # Backward compatibility aliases
    SPLIT = "STOCK_SPLIT"
    BONUS = "BONUS_ISSUE"
    DIVIDEND = "CASH_DIVIDEND"


@dataclass(frozen=True)
class InstrumentMetadata:
    """Instrument identity record."""

    symbol: str
    name: str
    exchange: Exchange = Exchange.NSE
    isin: str | None = None
    sector: str | None = None
    industry: str | None = None
    is_active: bool = True


@dataclass(frozen=True)
class CanonicalBarRecord:
    """Canonical daily price bar representation."""

    symbol: str
    trade_date: date
    open: float
    high: float
    low: float
    close: float
    volume: int
    source: str
    retrieved_at: datetime
    turnover: float | None = None
    vwap: float | None = None


@dataclass
class IngestionResult:
    """Result container returned by all market data adapters."""

    provider: str
    symbol: str
    start_date: date
    end_date: date
    retrieved_at: datetime
    status: IngestionStatus
    record_count: int
    data: pd.DataFrame
    error_message: str | None = None
    is_synthetic: bool = False
    metadata: dict[str, Any] | None = None
