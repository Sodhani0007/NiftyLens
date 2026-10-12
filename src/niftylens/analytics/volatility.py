"""Volatility indicators: Average True Range (ATR) and Bollinger Bands."""

import numpy as np
import pandas as pd

from niftylens.analytics.contracts import validate_analytics_input


def calculate_atr(
    df: pd.DataFrame,
    period: int = 14,
) -> pd.Series:
    """Calculate Wilder's Average True Range (ATR) measuring historical price volatility.

    Formula (J. Welles Wilder, 1978):
        True Range (TR_t):
            TR_t = max(H_t - L_t, |H_t - C_{t-1}|, |L_t - C_{t-1}|)
            For the initial session (t=0), TR_0 = H_0 - L_0.
        First Average (t = period - 1):
            ATR_{period-1} = (1 / period) * sum_{i=0}^{period-1} TR_i
        Subsequent Wilder's Smoothing (t >= period):
            ATR_t = (ATR_{t-1} * (period - 1) + TR_t) / period

    Semantics:
        - Requires canonical OHLC columns: 'high', 'low', 'close'.
        - First (period - 1) observations are NaN (warm-up window).
        - Trailing only; strictly causal with zero lookahead.

    Args:
        df: Input DataFrame containing 'high', 'low', 'close' columns.
        period: ATR smoothing lookback period (default: 14).

    Returns:
        pd.Series containing ATR values aligned with input index.
    """
    if period < 1:
        raise ValueError(f"ATR period must be positive (>= 1). Got {period}")

    clean_df = validate_analytics_input(
        df, price_column="close", require_ohlcv=True, min_observations=period
    )

    high = clean_df["high"].to_numpy(dtype=float)
    low = clean_df["low"].to_numpy(dtype=float)
    close = clean_df["close"].to_numpy(dtype=float)
    n = len(clean_df)

    # Compute True Range series
    tr = np.zeros(n, dtype=float)
    tr[0] = high[0] - low[0]

    for i in range(1, n):
        hl = high[i] - low[i]
        hc = abs(high[i] - close[i - 1])
        lc = abs(low[i] - close[i - 1])
        tr[i] = max(hl, hc, lc)

    # Wilder's smoothing
    atr_values = np.full(n, np.nan, dtype=float)
    atr_values[period - 1] = float(np.mean(tr[:period]))

    for i in range(period, n):
        atr_values[i] = (atr_values[i - 1] * (period - 1) + tr[i]) / period

    return pd.Series(atr_values, index=clean_df.index, name=f"atr_{period}")


def calculate_bollinger_bands(
    df: pd.DataFrame,
    window: int = 20,
    num_std: float = 2.0,
    price_column: str = "close",
    ddof: int = 1,
) -> pd.DataFrame:
    """Calculate Bollinger Bands, Bandwidth, and %B oscillators.

    Formulas (John Bollinger, 2001):
        Middle_Band_t = SMA_w(P_t)
        sigma_t = sample standard deviation over trailing window w (ddof=1)
        Upper_Band_t = Middle_Band_t + (num_std * sigma_t)
        Lower_Band_t = Middle_Band_t - (num_std * sigma_t)
        Bandwidth_t = (Upper_Band_t - Lower_Band_t) / Middle_Band_t
        Percent_B_t = (P_t - Lower_Band_t) / (Upper_Band_t - Lower_Band_t)

    Semantics:
        - Trailing rolling window only; no future centered windows.
        - First (window - 1) values are NaN.

    Args:
        df: Input DataFrame.
        window: Lookback window in trading sessions (default: 20).
        num_std: Standard deviation multiplier (default: 2.0).
        price_column: Target price column.
        ddof: Degrees of freedom for sample standard deviation (default: 1).

    Returns:
        DataFrame with ['bb_middle', 'bb_upper', 'bb_lower', 'bb_bandwidth', 'bb_percent_b'].
    """
    if window < 2:
        raise ValueError(f"Bollinger Bands window must be >= 2. Got {window}")
    if num_std <= 0:
        raise ValueError(f"Bollinger Bands num_std multiplier must be positive. Got {num_std}")

    clean_df = validate_analytics_input(df, price_column=price_column, min_observations=window)
    prices = clean_df[price_column]

    middle = prices.rolling(window=window, min_periods=window).mean()
    rolling_std = prices.rolling(window=window, min_periods=window).std(ddof=ddof)

    upper = middle + (num_std * rolling_std)
    lower = middle - (num_std * rolling_std)

    # Bandwidth and %B
    bandwidth = (upper - lower) / middle
    band_range = upper - lower
    # Protect against divide-by-zero on flat constant prices
    percent_b = np.where(band_range > 0, (prices - lower) / band_range, 0.5)

    return pd.DataFrame(
        {
            "bb_middle": middle,
            "bb_upper": upper,
            "bb_lower": lower,
            "bb_bandwidth": bandwidth,
            "bb_percent_b": pd.Series(percent_b, index=clean_df.index),
        },
        index=clean_df.index,
    )
