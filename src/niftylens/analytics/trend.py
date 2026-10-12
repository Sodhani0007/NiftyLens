"""Trend indicators: Simple Moving Average (SMA) and Exponential Moving Average (EMA)."""

from collections.abc import Sequence

import pandas as pd

from niftylens.analytics.contracts import validate_analytics_input


def calculate_sma(
    df: pd.DataFrame,
    window: int,
    price_column: str = "close",
) -> pd.Series:
    """Calculate Simple Moving Average (SMA) over a trailing rolling window.

    Formula:
        SMA_t(w) = (1 / w) * sum_{i=0}^{w-1} P_{t-i}

    Semantics:
        - Trailing window only; strictly causal and lookahead-free.
        - First (w - 1) observations are NaN (warm-up period).
        - At index w - 1, the first valid average is produced from the first w prices.

    Args:
        df: Input DataFrame containing historical price series.
        window: Lookback period in trading sessions (w >= 1).
        price_column: Column name of target price series.

    Returns:
        pd.Series containing trailing SMA values aligned with input index.
    """
    if window < 1:
        raise ValueError(f"SMA window must be positive (>= 1). Got {window}")

    clean_df = validate_analytics_input(df, price_column=price_column, min_observations=window)
    prices = clean_df[price_column]
    sma = prices.rolling(window=window, min_periods=window).mean()
    sma.name = f"sma_{window}"
    return sma


def calculate_ema(
    df: pd.DataFrame,
    span: int,
    price_column: str = "close",
) -> pd.Series:
    """Calculate Exponential Moving Average (EMA) using standard recursive weighting.

    Formula:
        EMA_t = alpha * P_t + (1 - alpha) * EMA_{t-1}
        where alpha = 2 / (span + 1)

    Initialization & Recurrence:
        - Uses Pandas `ewm(span=span, adjust=False).mean()`.
        - Under adjust=False, the base initialization is EMA_0 = P_0.
        - Every subsequent step applies the constant decay multiplier (1 - alpha).
        - Trailing only; strictly causal with zero future lookahead.

    Args:
        df: Input DataFrame.
        span: Effective lookback span (span >= 1).
        price_column: Target price column.

    Returns:
        pd.Series containing EMA values aligned with input index.
    """
    if span < 1:
        raise ValueError(f"EMA span must be positive (>= 1). Got {span}")

    clean_df = validate_analytics_input(df, price_column=price_column, min_observations=1)
    prices = clean_df[price_column]
    ema = prices.ewm(span=span, adjust=False).mean()
    ema.name = f"ema_{span}"
    return ema


def calculate_trend_indicators(
    df: pd.DataFrame,
    sma_windows: Sequence[int] = (20, 50, 200),
    ema_spans: Sequence[int] = (20, 50),
    price_column: str = "close",
) -> pd.DataFrame:
    """Calculate a standard bundle of trailing SMA and EMA trend indicators.

    Args:
        df: Input DataFrame.
        sma_windows: Sequence of integer SMA windows (default: 20, 50, 200).
        ema_spans: Sequence of integer EMA spans (default: 20, 50).
        price_column: Target price column.

    Returns:
        DataFrame with ['trade_date', price_column] and each requested SMA/EMA indicator.
    """
    clean_df = validate_analytics_input(df, price_column=price_column, min_observations=1)
    result = pd.DataFrame(
        {"trade_date": clean_df["trade_date"], price_column: clean_df[price_column]}
    )

    for w in sma_windows:
        if len(clean_df) >= w:
            result[f"sma_{w}"] = calculate_sma(clean_df, window=w, price_column=price_column)
        else:
            result[f"sma_{w}"] = float("nan")

    for s in ema_spans:
        result[f"ema_{s}"] = calculate_ema(clean_df, span=s, price_column=price_column)

    return result
