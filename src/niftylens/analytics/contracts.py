"""Input contracts, validation rules, and schema definitions for financial analytics."""

import numpy as np
import pandas as pd

from niftylens.common.exceptions import DataQualityError, NiftyLensError


class AnalyticsError(NiftyLensError):
    """Base exception for financial analytics errors."""

    pass


class InsufficientDataError(AnalyticsError):
    """Raised when an analytical calculation requires more observations than provided."""

    pass


def validate_analytics_input(
    df: pd.DataFrame,
    price_column: str = "close",
    require_ohlcv: bool = False,
    min_observations: int = 1,
) -> pd.DataFrame:
    """Validate and sanitize input DataFrame for financial analytics.

    Guarantees:
        - The input DataFrame `df` is NEVER mutated.
        - Observations are sorted chronologically by `trade_date`.
        - Duplicate `trade_date` records are strictly rejected.
        - Non-finite or non-positive price observations are strictly rejected.
        - Missing prices are NEVER silently filled with zero or forward-filled.

    Args:
        df: Input DataFrame containing historical price series.
        price_column: Column name representing the price basis (e.g. 'close', 'adj_close').
        require_ohlcv: If True, mandates presence of open, high, low, close, volume.
        min_observations: Minimum required valid rows for downstream calculation.

    Returns:
        A sanitized, chronologically sorted DataFrame copy.

    Raises:
        DataQualityError: If inputs violate structural, uniqueness, or numerical invariants.
        InsufficientDataError: If valid observation count is below `min_observations`.
    """
    if df is None:
        raise DataQualityError("Analytics input DataFrame cannot be None")

    if df.empty:
        raise DataQualityError("Analytics input DataFrame is empty")

    # Clone immediately to guarantee non-mutation
    clean_df = df.copy()

    # Required column checks
    required_cols = {"trade_date", price_column}
    if require_ohlcv:
        required_cols.update({"open", "high", "low", "close", "volume"})

    missing = required_cols - set(clean_df.columns)
    if missing:
        raise DataQualityError(f"Missing required analytics columns: {sorted(missing)}")

    # Parse trade_date to Python date objects
    try:
        clean_df["trade_date"] = pd.to_datetime(clean_df["trade_date"]).dt.date
    except Exception as exc:
        raise DataQualityError(f"Failed to parse 'trade_date' column: {exc}") from exc

    # Check for duplicate trade dates (strictly reject rather than silently aggregate)
    if clean_df["trade_date"].duplicated().any():
        dups = clean_df[clean_df["trade_date"].duplicated()]["trade_date"].tolist()
        raise DataQualityError(
            f"Duplicate trade dates detected in analytics series: {dups}. "
            "Input series must have unique, strictly chronological session dates."
        )

    # Sort chronologically
    clean_df = clean_df.sort_values("trade_date").reset_index(drop=True)

    # Check numeric columns for non-finite values and non-positive prices
    numeric_check_cols = list(required_cols - {"trade_date"})
    for col in numeric_check_cols:
        clean_df[col] = pd.to_numeric(clean_df[col], errors="coerce")
        if clean_df[col].isna().any():
            raise DataQualityError(f"Non-numeric or NaN values detected in column '{col}'")
        if not np.isfinite(clean_df[col]).all():
            raise DataQualityError(f"Non-finite values (Inf / -Inf) detected in column '{col}'")

        # Price columns must be strictly positive
        if col in ("open", "high", "low", "close", price_column):
            if (clean_df[col] <= 0).any():
                invalid_vals = clean_df[clean_df[col] <= 0][col].tolist()
                raise DataQualityError(
                    f"Non-positive price values detected in '{col}': {invalid_vals}. "
                    "Prices must be strictly positive (> 0)."
                )

        # Volume must be non-negative
        if col == "volume":
            if (clean_df[col] < 0).any():
                raise DataQualityError("Negative volume observations detected in 'volume'")

    # Check minimum observation threshold
    if len(clean_df) < min_observations:
        raise InsufficientDataError(
            f"Calculation requires at least {min_observations} observations, "
            f"but series only has {len(clean_df)} valid rows."
        )

    return clean_df
