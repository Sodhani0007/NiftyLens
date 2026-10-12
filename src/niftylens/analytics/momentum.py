"""Momentum indicators: Relative Strength Index (RSI) and MACD."""

import numpy as np
import pandas as pd

from niftylens.analytics.contracts import validate_analytics_input
from niftylens.analytics.trend import calculate_ema


def calculate_rsi(
    df: pd.DataFrame,
    period: int = 14,
    price_column: str = "close",
) -> pd.Series:
    """Calculate Wilder's Relative Strength Index (RSI).

    Formula (J. Welles Wilder, 1978):
        Delta_t = P_t - P_{t-1}
        U_t = max(Delta_t, 0), D_t = max(-Delta_t, 0)
        First Average (t = period):
            AvgGain = (1 / period) * sum_{i=1}^{period} U_i
            AvgLoss = (1 / period) * sum_{i=1}^{period} D_i
        Subsequent Smoothing (t > period):
            AvgGain_t = (AvgGain_{t-1} * (period - 1) + U_t) / period
            AvgLoss_t = (AvgLoss_{t-1} * (period - 1) + D_t) / period
        RS_t = AvgGain_t / AvgLoss_t
        RSI_t = 100 - (100 / (1 + RS_t))

    Boundary & Flat Price Handling:
        - Sustained gains (AvgLoss == 0, AvgGain > 0): RSI = 100.0.
        - Sustained losses (AvgGain == 0, AvgLoss > 0): RSI = 0.0.
        - Flat prices (AvgGain == 0, AvgLoss == 0): RSI = 50.0.

    Warm-up Period:
        - The first `period` observations (indices 0 to period - 1) are NaN.
        - The first valid RSI value occurs at index `period` (the period + 1-th observation).

    Args:
        df: Input DataFrame containing historical prices.
        period: RSI lookback period (default: 14).
        price_column: Column name of target price series.

    Returns:
        pd.Series containing RSI values in the range [0.0, 100.0].
    """
    if period < 1:
        raise ValueError(f"RSI period must be positive (>= 1). Got {period}")

    clean_df = validate_analytics_input(df, price_column=price_column, min_observations=period + 1)
    prices = clean_df[price_column].to_numpy(dtype=float)
    n = len(prices)

    deltas = np.diff(prices)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)

    rsi_values = np.full(n, np.nan, dtype=float)

    # First average over the initial `period` changes
    avg_gain = float(np.mean(gains[:period]))
    avg_loss = float(np.mean(losses[:period]))

    # Calculate RSI at index `period`
    if avg_loss == 0.0:
        rsi_values[period] = 100.0 if avg_gain > 0.0 else 50.0
    elif avg_gain == 0.0:
        rsi_values[period] = 0.0
    else:
        rs = avg_gain / avg_loss
        rsi_values[period] = 100.0 - (100.0 / (1.0 + rs))

    # Wilder's exponential smoothing recurrence
    for i in range(period + 1, n):
        gain_i = gains[i - 1]
        loss_i = losses[i - 1]

        avg_gain = (avg_gain * (period - 1) + gain_i) / period
        avg_loss = (avg_loss * (period - 1) + loss_i) / period

        if avg_loss == 0.0:
            rsi_values[i] = 100.0 if avg_gain > 0.0 else 50.0
        elif avg_gain == 0.0:
            rsi_values[i] = 0.0
        else:
            rs = avg_gain / avg_loss
            rsi_values[i] = 100.0 - (100.0 / (1.0 + rs))

    return pd.Series(rsi_values, index=clean_df.index, name=f"rsi_{period}")


def calculate_macd(
    df: pd.DataFrame,
    fast_period: int = 12,
    slow_period: int = 26,
    signal_period: int = 9,
    price_column: str = "close",
) -> pd.DataFrame:
    """Calculate Moving Average Convergence Divergence (MACD).

    Formulas:
        MACD_Line_t = EMA_{fast}(P_t) - EMA_{slow}(P_t)
        Signal_Line_t = EMA_{signal}(MACD_Line_t)
        MACD_Histogram_t = MACD_Line_t - Signal_Line_t

    Conventions:
        - fast_period < slow_period (defaults: fast=12, slow=26, signal=9).
        - Trailing only; strictly causal without future lookahead.
        - Calculated using recursive exponential moving averages.

    Args:
        df: Input DataFrame.
        fast_period: Lookback span for fast EMA (default: 12).
        slow_period: Lookback span for slow EMA (default: 26).
        signal_period: Lookback span for signal EMA (default: 9).
        price_column: Target price column.

    Returns:
        DataFrame with ['macd_line', 'signal_line', 'macd_histogram'].
    """
    if fast_period >= slow_period:
        raise ValueError(
            f"MACD fast_period ({fast_period}) must be strictly less than slow_period ({slow_period})"
        )
    if signal_period < 1:
        raise ValueError(f"MACD signal_period must be positive (>= 1). Got {signal_period}")

    clean_df = validate_analytics_input(df, price_column=price_column, min_observations=slow_period)

    fast_ema = calculate_ema(clean_df, span=fast_period, price_column=price_column)
    slow_ema = calculate_ema(clean_df, span=slow_period, price_column=price_column)

    macd_line = fast_ema - slow_ema

    # Signal line is EMA of MACD line
    signal_line = macd_line.ewm(span=signal_period, adjust=False).mean()
    macd_hist = macd_line - signal_line

    return pd.DataFrame(
        {
            "macd_line": macd_line,
            "signal_line": signal_line,
            "macd_histogram": macd_hist,
        },
        index=clean_df.index,
    )
