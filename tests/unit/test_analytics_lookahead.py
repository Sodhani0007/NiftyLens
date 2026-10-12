"""Regression tests proving zero lookahead leakage across analytics indicators and engines."""

import pandas as pd

from niftylens.analytics.momentum import calculate_macd, calculate_rsi
from niftylens.analytics.returns import (
    calculate_daily_simple_returns,
    calculate_drawdown_series,
)
from niftylens.analytics.trend import calculate_ema, calculate_sma
from niftylens.analytics.volatility import calculate_atr, calculate_bollinger_bands
from niftylens.etl.corporate_actions import CorporateActionAdjuster, CorporateActionEvent


def test_appending_future_data_does_not_mutate_historical_indicators():
    """Verify that appending future trading sessions preserves past indicator outputs exactly."""
    # 20 historical sessions
    history_df = pd.DataFrame(
        {
            "trade_date": [f"2024-01-{i:02d}" for i in range(1, 21)],
            "open": [100.0 + i for i in range(20)],
            "high": [105.0 + i for i in range(20)],
            "low": [98.0 + i for i in range(20)],
            "close": [102.0 + i * 1.5 for i in range(20)],
            "volume": [1000.0] * 20,
        }
    )

    # Compute baseline indicators on history
    hist_returns = calculate_daily_simple_returns(history_df)
    hist_sma = calculate_sma(history_df, window=5)
    hist_ema = calculate_ema(history_df, span=5)
    hist_rsi = calculate_rsi(history_df, period=5)
    hist_macd = calculate_macd(history_df, fast_period=4, slow_period=8, signal_period=3)
    hist_atr = calculate_atr(history_df, period=5)
    hist_bb = calculate_bollinger_bands(history_df, window=5)
    hist_dd = calculate_drawdown_series(history_df)

    # Now append 10 future sessions
    future_df = pd.DataFrame(
        {
            "trade_date": [f"2024-02-{i:02d}" for i in range(1, 11)],
            "open": [200.0 + i for i in range(10)],
            "high": [210.0 + i for i in range(10)],
            "low": [190.0 + i for i in range(10)],
            "close": [205.0 + i * 2.0 for i in range(10)],
            "volume": [2000.0] * 10,
        }
    )
    extended_df = pd.concat([history_df, future_df], ignore_index=True)

    # Compute indicators on extended dataset
    ext_returns = calculate_daily_simple_returns(extended_df)
    ext_sma = calculate_sma(extended_df, window=5)
    ext_ema = calculate_ema(extended_df, span=5)
    ext_rsi = calculate_rsi(extended_df, period=5)
    ext_macd = calculate_macd(extended_df, fast_period=4, slow_period=8, signal_period=3)
    ext_atr = calculate_atr(extended_df, period=5)
    ext_bb = calculate_bollinger_bands(extended_df, window=5)
    ext_dd = calculate_drawdown_series(extended_df)

    # Assert that all historical values (indices 0..19) are bit-for-bit or numerically identical
    pd.testing.assert_series_equal(hist_returns, ext_returns.iloc[:20], check_names=True)
    pd.testing.assert_series_equal(hist_sma, ext_sma.iloc[:20], check_names=True)
    pd.testing.assert_series_equal(hist_ema, ext_ema.iloc[:20], check_names=True)
    pd.testing.assert_series_equal(hist_rsi, ext_rsi.iloc[:20], check_names=True)
    pd.testing.assert_frame_equal(hist_macd, ext_macd.iloc[:20], check_names=True)
    pd.testing.assert_series_equal(hist_atr, ext_atr.iloc[:20], check_names=True)
    pd.testing.assert_frame_equal(hist_bb, ext_bb.iloc[:20], check_names=True)
    pd.testing.assert_frame_equal(hist_dd, ext_dd.iloc[:20], check_names=True)


def test_point_in_time_corporate_action_cutoff_prevents_leakage():
    """Future corporate actions past as_of_date do not retroactively alter point-in-time adjusted prices."""
    # Historical observations in Jan 2024
    df = pd.DataFrame(
        {
            "symbol": ["INFY"] * 5,
            "trade_date": ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"],
            "open": [100.0, 102.0, 104.0, 106.0, 108.0],
            "high": [105.0, 106.0, 108.0, 110.0, 112.0],
            "low": [98.0, 100.0, 102.0, 104.0, 106.0],
            "close": [101.0, 103.0, 105.0, 107.0, 109.0],
            "volume": [1000.0] * 5,
        }
    )

    # A split that happens later on 2024-06-01
    future_action = CorporateActionEvent(
        event_id="CA_2024_06",
        symbol="INFY",
        ex_date=pd.to_datetime("2024-06-01").date(),
        action_type="SPLIT",
        ratio_numerator=2.0,
        ratio_denominator=1.0,
    )

    adjuster = CorporateActionAdjuster()

    # 1. Calculation as of 2024-01-31 (before split occurred)
    as_of = pd.to_datetime("2024-01-31").date()
    adj_pit = adjuster.derive_adjusted_series(df, actions=[future_action], as_of_date=as_of)

    # 2. Calculation without any corporate actions
    adj_none = adjuster.derive_adjusted_series(df, actions=[])

    # Assert that adjusted prices as of Jan 31 are identical to raw/unadjusted prices
    pd.testing.assert_series_equal(adj_pit["adj_close"], adj_none["adj_close"])
    assert (adj_pit["adj_close"] == df["close"]).all()
