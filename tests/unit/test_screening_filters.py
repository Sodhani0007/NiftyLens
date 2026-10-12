"""Unit tests for configurable screening filter rules."""

import pandas as pd
import pytest

from niftylens.screening.filters import (
    ExcludedSymbolsRule,
    MaxVolatilityRule,
    MinObservationsRule,
    MinTradedValueRule,
    PositiveReturnRule,
    PriceAboveSmaRule,
    RsiRangeRule,
    SmaGoldenCrossRule,
)


@pytest.fixture
def synthetic_bars():
    """60 bars of strictly upward trending prices."""
    dates = [f"2024-01-{i:02d}" for i in range(1, 32)] + [f"2024-02-{i:02d}" for i in range(1, 30)]
    n = len(dates)
    prices = [100.0 + i * 2.0 for i in range(n)]
    return pd.DataFrame(
        {
            "trade_date": dates,
            "open": prices,
            "high": [p + 2.0 for p in prices],
            "low": [p - 1.0 for p in prices],
            "close": prices,
            "adj_close": prices,
            "volume": [100_000.0] * n,
        }
    )


def test_price_above_sma_rule(synthetic_bars):
    rule = PriceAboveSmaRule(window=20)
    res = rule.evaluate(synthetic_bars, "TEST", price_column="adj_close")
    assert res.passed is True
    assert "Price (" in res.reason

    # Insufficient bars
    short_df = synthetic_bars.head(10)
    res_short = rule.evaluate(short_df, "TEST", price_column="adj_close")
    assert res_short.passed is False
    assert "Insufficient history" in res_short.reason

    # Test failure when price is below SMA
    declining_df = synthetic_bars.copy()
    declining_df.loc[declining_df.index[-1], "adj_close"] = 10.0
    res_declining = rule.evaluate(declining_df, "TEST", price_column="adj_close")
    assert res_declining.passed is False

    with pytest.raises(ValueError, match="SMA window must be >= 1"):
        PriceAboveSmaRule(window=0)


def test_sma_golden_cross_rule(synthetic_bars):
    rule = SmaGoldenCrossRule(fast_window=20, slow_window=50)
    res = rule.evaluate(synthetic_bars, "TEST", price_column="adj_close")
    assert res.passed is True
    assert "SMA(20)" in res.reason

    # Insufficient history for slow SMA
    short_df = synthetic_bars.head(30)
    res_short = rule.evaluate(short_df, "TEST", price_column="adj_close")
    assert res_short.passed is False
    assert "Insufficient history" in res_short.reason

    with pytest.raises(ValueError, match="must be strictly less than slow_window"):
        SmaGoldenCrossRule(fast_window=50, slow_window=20)


def test_rsi_range_rule(synthetic_bars):
    rule = RsiRangeRule(min_rsi=40.0, max_rsi=100.0, period=14)
    res = rule.evaluate(synthetic_bars, "TEST", price_column="adj_close")
    assert res.passed is True

    # Rule fails when RSI is above max threshold
    strict_rule = RsiRangeRule(min_rsi=10.0, max_rsi=30.0, period=14)
    res_fail = strict_rule.evaluate(synthetic_bars, "TEST", price_column="adj_close")
    assert res_fail.passed is False

    with pytest.raises(ValueError, match="cannot be greater than max_rsi"):
        RsiRangeRule(min_rsi=80.0, max_rsi=20.0)


def test_positive_return_rule(synthetic_bars):
    rule = PositiveReturnRule(window=20, min_return=0.0)
    res = rule.evaluate(synthetic_bars, "TEST", price_column="adj_close")
    assert res.passed is True
    assert res.actual_value > 0.0

    # Rule fails when requiring extremely high return
    high_bar_rule = PositiveReturnRule(window=20, min_return=5.0)  # 500%
    res_fail = high_bar_rule.evaluate(synthetic_bars, "TEST", price_column="adj_close")
    assert res_fail.passed is False


def test_max_volatility_rule(synthetic_bars):
    # Upward linear price series has very low return volatility
    rule = MaxVolatilityRule(max_annualized_vol=0.50)
    res = rule.evaluate(synthetic_bars, "TEST", price_column="adj_close")
    assert res.passed is True

    strict_vol_rule = MaxVolatilityRule(max_annualized_vol=0.0001)
    res_fail = strict_vol_rule.evaluate(synthetic_bars, "TEST", price_column="adj_close")
    assert res_fail.passed is False

    with pytest.raises(ValueError, match="must be positive"):
        MaxVolatilityRule(max_annualized_vol=-0.1)


def test_min_traded_value_rule(synthetic_bars):
    # Prices ~200, Volume 100k -> Traded value ~20M
    rule = MinTradedValueRule(min_average_daily_value=1_000_000.0, window=20)
    res = rule.evaluate(synthetic_bars, "TEST", price_column="adj_close")
    assert res.passed is True
    assert res.actual_value >= 1_000_000.0

    # High hurdle fails
    high_hurdle_rule = MinTradedValueRule(min_average_daily_value=1_000_000_000.0, window=20)
    res_fail = high_hurdle_rule.evaluate(synthetic_bars, "TEST", price_column="adj_close")
    assert res_fail.passed is False

    # Missing volume column
    no_vol_df = synthetic_bars.drop(columns=["volume"])
    res_no_vol = rule.evaluate(no_vol_df, "TEST", price_column="adj_close")
    assert res_no_vol.passed is False
    assert "Volume column missing" in res_no_vol.reason


def test_min_observations_rule(synthetic_bars):
    rule = MinObservationsRule(min_bars=50)
    res = rule.evaluate(synthetic_bars, "TEST")
    assert res.passed is True

    rule_fail = MinObservationsRule(min_bars=100)
    res_fail = rule_fail.evaluate(synthetic_bars, "TEST")
    assert res_fail.passed is False
    assert "Insufficient observations" in res_fail.reason


def test_excluded_symbols_rule(synthetic_bars):
    rule = ExcludedSymbolsRule(excluded_symbols=["PENNY_STOCK", "FRAUD_CORP"])
    res_pass = rule.evaluate(synthetic_bars, "INFY")
    assert res_pass.passed is True

    res_fail = rule.evaluate(synthetic_bars, "PENNY_STOCK")
    assert res_fail.passed is False
    assert "in exclusion list" in res_fail.reason
