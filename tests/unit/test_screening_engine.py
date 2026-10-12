"""Unit tests for the StockScreener execution engine and universe container."""

import pandas as pd
import pytest

from niftylens.screening.engine import ScreenerConfiguration, StockScreener
from niftylens.screening.filters import (
    ExcludedSymbolsRule,
    MinObservationsRule,
    PriceAboveSmaRule,
)
from niftylens.screening.models import (
    CombinationMode,
)
from niftylens.screening.universe import InstrumentUniverse


@pytest.fixture
def sample_universe():
    """Universe with 2 candidates: UPTREND (strong) and DOWNTREND (weak)."""
    dates = [f"2024-01-{i:02d}" for i in range(1, 31)] + [f"2024-02-{i:02d}" for i in range(1, 29)]
    n = len(dates)

    up_prices = [100.0 + i * 2.0 for i in range(n)]
    down_prices = [300.0 - i * 2.0 for i in range(n)]

    up_df = pd.DataFrame(
        {
            "trade_date": dates,
            "open": up_prices,
            "high": [p + 1.0 for p in up_prices],
            "low": [p - 1.0 for p in up_prices],
            "close": up_prices,
            "adj_close": up_prices,
            "volume": [50_000.0] * n,
        }
    )

    down_df = pd.DataFrame(
        {
            "trade_date": dates,
            "open": down_prices,
            "high": [p + 1.0 for p in down_prices],
            "low": [p - 1.0 for p in down_prices],
            "close": down_prices,
            "adj_close": down_prices,
            "volume": [50_000.0] * n,
        }
    )

    universe = InstrumentUniverse()
    universe.add_bars("UPTREND", up_df)
    universe.add_bars("DOWNTREND", down_df)
    return universe


def test_instrument_universe_operations():
    univ = InstrumentUniverse()
    df = pd.DataFrame(
        {
            "trade_date": ["2024-01-01"],
            "close": [100.0],
            "adj_close": [100.0],
        }
    )
    univ.add_bars("TCS", df)
    assert "TCS" in univ
    assert len(univ) == 1
    assert univ.symbols == ["TCS"]
    assert univ.get_candidate("TCS") is not None
    assert univ.get_candidate("NON_EXISTENT") is None

    # Rejection of duplicate symbol
    with pytest.raises(ValueError, match="Duplicate symbol 'TCS'"):
        univ.add_bars("TCS", df)


def test_stock_screener_empty_universe():
    config = ScreenerConfiguration(rules=[PriceAboveSmaRule(window=20)])
    screener = StockScreener(config)
    report = screener.screen(universe=[])

    assert report.total_evaluated == 0
    assert report.included_count == 0
    assert report.candidates == []


def test_stock_screener_and_combination(sample_universe):
    # Rule 1: Price above SMA(20) (UPTREND passes, DOWNTREND fails)
    # Rule 2: Min observations >= 50 (Both pass)
    config = ScreenerConfiguration(
        rules=[
            PriceAboveSmaRule(window=20),
            MinObservationsRule(min_bars=50),
        ],
        combination_mode=CombinationMode.AND,
    )
    screener = StockScreener(config)
    report = screener.screen(sample_universe)

    assert report.total_evaluated == 2
    assert report.included_count == 1
    assert report.excluded_count == 1

    eligible = report.eligible_candidates
    assert len(eligible) == 1
    assert eligible[0].symbol == "UPTREND"
    assert eligible[0].rank == 1

    excluded = report.excluded_candidates
    assert len(excluded) == 1
    assert excluded[0].symbol == "DOWNTREND"
    assert len(excluded[0].exclusion_reasons) > 0


def test_stock_screener_or_combination(sample_universe):
    # Rule 1: ExcludedSymbolsRule(['UPTREND']) -> UPTREND fails
    # Rule 2: MinObservationsRule(min_bars=50) -> Both pass
    # Under OR mode, both pass because Rule 2 passes!
    config = ScreenerConfiguration(
        rules=[
            ExcludedSymbolsRule(excluded_symbols=["UPTREND"]),
            MinObservationsRule(min_bars=50),
        ],
        combination_mode=CombinationMode.OR,
    )
    screener = StockScreener(config)
    report = screener.screen(sample_universe)

    assert report.included_count == 2
    assert report.excluded_count == 0


def test_screening_report_to_dataframe(sample_universe):
    config = ScreenerConfiguration(
        rules=[PriceAboveSmaRule(window=20)],
        combination_mode=CombinationMode.AND,
    )
    screener = StockScreener(config)
    report = screener.screen(sample_universe)

    df_eligible = report.to_dataframe(eligible_only=True)
    assert len(df_eligible) == 1
    assert "symbol" in df_eligible.columns
    assert "rank" in df_eligible.columns
    assert "composite_score" in df_eligible.columns

    df_all = report.to_dataframe(eligible_only=False)
    assert len(df_all) == 2
    assert "DOWNTREND" in df_all["symbol"].tolist()
    assert report.disclaimer != ""
