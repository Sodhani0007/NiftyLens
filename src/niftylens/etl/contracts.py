"""Canonical market data contracts and schema validation rules."""

from datetime import date
from typing import Any

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator

from niftylens.common.exceptions import DataQualityError


class CanonicalDailyBar(BaseModel):
    """Canonical daily price bar contract.

    Attributes:
        symbol: Ticker symbol (e.g., 'RELIANCE', 'TCS'). String, 1-20 characters.
        trade_date: Market observation date (YYYY-MM-DD). Must not be in the future.
        open: Opening price in INR. Positive float, rounded to 2 decimal places.
        high: Session high in INR. Must be >= max(open, close).
        low: Session low in INR. Must be <= min(open, close), > 0.
        close: Official closing price in INR. Positive float.
        volume: Total shares traded during session. Non-negative integer.
        source: Provider identifier (e.g., 'SYNTHETIC', 'YAHOO', 'BHAVCOPY').
        retrieved_at: UTC timestamp when the record was ingested.
        turnover: Total traded value in INR. Optional non-negative float.
        vwap: Volume-weighted average price in INR. Optional float between low and high.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str = Field(min_length=1, max_length=20)
    trade_date: date
    open: float = Field(gt=0.0)
    high: float = Field(gt=0.0)
    low: float = Field(gt=0.0)
    close: float = Field(gt=0.0)
    volume: int = Field(ge=0)
    source: str = Field(min_length=1)
    retrieved_at: Any
    turnover: float | None = Field(default=None, ge=0.0)
    vwap: float | None = Field(default=None, gt=0.0)

    @field_validator("high")
    @classmethod
    def validate_high(cls, high: float, info) -> float:
        open_val = info.data.get("open")
        close_val = info.data.get("close")
        if open_val is not None and high < open_val:
            raise ValueError(f"High price ({high}) cannot be less than open price ({open_val})")
        if close_val is not None and high < close_val:
            raise ValueError(f"High price ({high}) cannot be less than close price ({close_val})")
        return high

    @field_validator("low")
    @classmethod
    def validate_low(cls, low: float, info) -> float:
        open_val = info.data.get("open")
        close_val = info.data.get("close")
        if open_val is not None and low > open_val:
            raise ValueError(f"Low price ({low}) cannot be greater than open price ({open_val})")
        if close_val is not None and low > close_val:
            raise ValueError(f"Low price ({low}) cannot be greater than close price ({close_val})")
        return low


CANONICAL_COLUMNS = [
    "symbol",
    "trade_date",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "source",
    "retrieved_at",
]

OPTIONAL_COLUMNS = ["turnover", "vwap"]


def validate_canonical_dataframe(df: pd.DataFrame) -> None:
    """Validate that a Pandas DataFrame conforms strictly to the canonical daily OHLCV contract.

    Args:
        df: Pandas DataFrame containing historical market observations.

    Raises:
        DataQualityError: If any structural, nullability, or price-invariant checks fail.
    """
    if df.empty:
        return

    # 1. Column existence
    missing_cols = [col for col in CANONICAL_COLUMNS if col not in df.columns]
    if missing_cols:
        raise DataQualityError(
            f"DataFrame is missing required canonical columns: {missing_cols}",
            details={"missing_columns": missing_cols},
        )

    # 2. Nullability check
    null_counts = df[CANONICAL_COLUMNS].isnull().sum()
    null_cols = null_counts[null_counts > 0].to_dict()
    if null_cols:
        raise DataQualityError(
            f"Null values detected in mandatory columns: {null_cols}",
            details={"null_columns": null_cols},
        )

    # 3. Non-negativity and positive price checks
    for col in ["open", "high", "low", "close"]:
        invalid_prices = (df[col] <= 0).sum()
        if invalid_prices > 0:
            raise DataQualityError(
                f"Column '{col}' contains {invalid_prices} non-positive values (<= 0)",
                details={"column": col, "invalid_count": int(invalid_prices)},
            )

    invalid_volume = (df["volume"] < 0).sum()
    if invalid_volume > 0:
        raise DataQualityError(
            f"Column 'volume' contains {invalid_volume} negative values",
            details={"invalid_count": int(invalid_volume)},
        )

    # 4. Bar price invariants: high >= max(open, close) and low <= min(open, close)
    core_max = np.maximum(df["open"].values, df["close"].values)
    high_violations = (df["high"].values < core_max).sum()
    if high_violations > 0:
        raise DataQualityError(
            f"High price invariant violated: {high_violations} rows have High < max(Open, Close)",
            details={"violations": int(high_violations)},
        )

    core_min = np.minimum(df["open"].values, df["close"].values)
    low_violations = (df["low"].values > core_min).sum()
    if low_violations > 0:
        raise DataQualityError(
            f"Low price invariant violated: {low_violations} rows have Low > min(Open, Close)",
            details={"violations": int(low_violations)},
        )

    # 5. Check for duplicate (symbol, trade_date) pairs
    if df.duplicated(subset=["symbol", "trade_date"]).any():
        dup_rows = df[df.duplicated(subset=["symbol", "trade_date"])][
            ["symbol", "trade_date"]
        ].to_dict(orient="records")
        raise DataQualityError(
            f"Duplicate (symbol, trade_date) pairs detected in canonical DataFrame: {dup_rows}",
            details={"duplicate_rows": dup_rows},
        )
