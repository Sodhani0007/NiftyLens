"""Regression tests proving zero future-data leakage in the stock screening engine."""

from datetime import date

import pandas as pd

from niftylens.screening.engine import ScreenerConfiguration, StockScreener
from niftylens.screening.filters import (
    PositiveReturnRule,
    PriceAboveSmaRule,
    RsiRangeRule,
)
from niftylens.screening.models import CandidateData


def test_appending_future_observations_does_not_alter_past_screening_results():
    """Verify that adding future market bars past as_of_date produces identical screening results."""
    # Historical observations in Jan 2024 (evaluation date: 2024-01-31)
    dates_jan = [f"2024-01-{i:02d}" for i in range(1, 32)]
    prices_jan = [100.0 + i * 1.5 for i in range(len(dates_jan))]

    jan_df = pd.DataFrame(
        {
            "trade_date": dates_jan,
            "open": prices_jan,
            "high": [p + 1.0 for p in prices_jan],
            "low": [p - 1.0 for p in prices_jan],
            "close": prices_jan,
            "adj_close": prices_jan,
            "volume": [100_000.0] * len(dates_jan),
        }
    )

    # Setup screener with trailing SMA(20), PositiveReturn(10), RSI(14)
    config = ScreenerConfiguration(
        rules=[
            PriceAboveSmaRule(window=20),
            PositiveReturnRule(window=10, min_return=0.0),
            RsiRangeRule(min_rsi=30.0, max_rsi=90.0, period=14),
        ]
    )
    screener = StockScreener(config)

    # 1. Screen as of 2024-01-31 with only January data
    c_jan = CandidateData(symbol="INFY", bars=jan_df)
    report_jan = screener.screen([c_jan], as_of_date=date(2024, 1, 31))
    cand_jan = report_jan.candidates[0]

    # 2. Append future crash observations in February 2024 (prices drop from 145 down to 50)
    dates_feb = [f"2024-02-{i:02d}" for i in range(1, 29)]
    prices_feb = [145.0 - i * 3.0 for i in range(len(dates_feb))]

    feb_df = pd.DataFrame(
        {
            "trade_date": dates_feb,
            "open": prices_feb,
            "high": [p + 1.0 for p in prices_feb],
            "low": [p - 1.0 for p in prices_feb],
            "close": prices_feb,
            "adj_close": prices_feb,
            "volume": [200_000.0] * len(dates_feb),
        }
    )
    extended_df = pd.concat([jan_df, feb_df], ignore_index=True)

    # Screen with extended data using the same historical as_of_date: 2024-01-31
    c_ext = CandidateData(symbol="INFY", bars=extended_df)
    report_ext = screener.screen([c_ext], as_of_date=date(2024, 1, 31))
    cand_ext = report_ext.candidates[0]

    # Invariants assertion: Future crash in February must not alter Jan 31 evaluation
    assert cand_jan.included == cand_ext.included
    assert cand_jan.as_of_date == cand_ext.as_of_date == date(2024, 1, 31)
    assert cand_jan.composite_score == cand_ext.composite_score
    assert cand_jan.indicator_values == cand_ext.indicator_values
    assert cand_jan.raw_factor_scores == cand_ext.raw_factor_scores

    for rule_name in cand_jan.filter_results:
        res_jan = cand_jan.filter_results[rule_name]
        res_ext = cand_ext.filter_results[rule_name]
        assert res_jan.passed == res_ext.passed
        assert res_jan.actual_value == res_ext.actual_value
        assert res_jan.reason == res_ext.reason
