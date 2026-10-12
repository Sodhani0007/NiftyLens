"""Unit tests for backtest strategy interfaces and screening integration."""

from datetime import date

import pandas as pd
import pytest

from niftylens.backtesting.config import RebalanceFrequency
from niftylens.backtesting.portfolio import Portfolio
from niftylens.backtesting.strategy import (
    BuyAndHoldStrategy,
    EqualWeightPeriodicRebalanceStrategy,
    ScreeningStrategy,
    StrategyContext,
)
from niftylens.screening.engine import ScreenerConfiguration, StockScreener
from niftylens.screening.filters import PriceAboveSmaRule


def _make_dummy_df(prices: list[float], dates: list[date]) -> pd.DataFrame:
    df = pd.DataFrame(
        {
            "trade_date": dates,
            "open": prices,
            "high": [p * 1.01 for p in prices],
            "low": [p * 0.99 for p in prices],
            "close": prices,
            "volume": [100_000] * len(prices),
            "adj_close": prices,
        }
    )
    return df


def test_buy_and_hold_strategy():
    """Verify BuyAndHold allocates equally on session 0 and maintains weights thereafter."""
    strat = BuyAndHoldStrategy(symbols=["TCS", "INFY"])
    portfolio = Portfolio(initial_capital=100_000.0)

    ctx0 = StrategyContext(
        as_of_date=date(2025, 1, 1),
        portfolio=portfolio,
        session_index=0,
        market_data={},
        universe_symbols=["TCS", "INFY"],
    )
    w0 = strat.generate_target_weights(ctx0)
    assert w0 == {"INFY": 0.5, "TCS": 0.5}

    # Session 1: No trades desired
    ctx1 = StrategyContext(
        as_of_date=date(2025, 1, 2),
        portfolio=portfolio,
        session_index=1,
        market_data={},
        universe_symbols=["TCS", "INFY"],
    )
    assert not strat.is_rebalance_due(ctx1, RebalanceFrequency.MONTHLY)


def test_equal_weight_periodic_strategy():
    """Verify EqualWeightPeriodicRebalanceStrategy schedule and weight generation."""
    strat = EqualWeightPeriodicRebalanceStrategy(symbols=["RELIANCE", "SBIN", "LT"])
    portfolio = Portfolio(initial_capital=300_000.0)

    ctx = StrategyContext(
        as_of_date=date(2025, 1, 1),
        portfolio=portfolio,
        session_index=0,
        market_data={},
        universe_symbols=["LT", "RELIANCE", "SBIN"],
    )
    weights = strat.generate_target_weights(ctx)
    assert len(weights) == 3
    for _sym, w in weights.items():
        assert w == pytest.approx(1.0 / 3.0)

    # Rebalance due check for PERIODIC_SESSIONS
    ctx_s20 = StrategyContext(
        as_of_date=date(2025, 1, 25),
        portfolio=portfolio,
        session_index=20,
        market_data={},
        universe_symbols=["LT", "RELIANCE", "SBIN"],
    )
    assert strat.is_rebalance_due(
        ctx_s20, RebalanceFrequency.PERIODIC_SESSIONS, interval_sessions=20
    )


def test_screening_strategy_integration():
    """Verify ScreeningStrategy screens point-in-time candidates using Phase 5 screener."""
    screener_cfg = ScreenerConfiguration(
        rules=[
            PriceAboveSmaRule(window=5),
        ]
    )
    screener = StockScreener(screener_cfg)
    strategy = ScreeningStrategy(
        screener=screener,
        max_holdings=2,
        max_position_pct=0.40,
    )

    dates = [date(2025, 1, i) for i in range(1, 20)]

    # Candidate 1: Strong uptrend with moderate RSI (passes)
    prices_pass = [100.0 + (i * 2.0) for i in range(len(dates))]
    df_pass = _make_dummy_df(prices_pass, dates)

    # Candidate 2: Severe downtrend (fails PriceAboveSmaRule)
    prices_fail = [200.0 - (i * 3.0) for i in range(len(dates))]
    df_fail = _make_dummy_df(prices_fail, dates)

    market_data = {
        "PASS_STOCK": df_pass,
        "FAIL_STOCK": df_fail,
    }

    portfolio = Portfolio(initial_capital=500_000.0)
    eval_date = date(2025, 1, 18)
    ctx = StrategyContext(
        as_of_date=eval_date,
        portfolio=portfolio,
        session_index=15,
        market_data=market_data,
        universe_symbols=["PASS_STOCK", "FAIL_STOCK"],
    )

    target_weights = strategy.generate_target_weights(ctx)

    # PASS_STOCK is selected, FAIL_STOCK excluded
    assert "PASS_STOCK" in target_weights
    assert "FAIL_STOCK" not in target_weights
    assert target_weights["PASS_STOCK"] == pytest.approx(0.40)


def test_screening_strategy_all_excluded_returns_empty():
    """Verify ScreeningStrategy safely returns empty weights if all candidates are excluded."""
    screener_cfg = ScreenerConfiguration(
        rules=[PriceAboveSmaRule(window=50)]  # impossible with only 10 observations
    )
    screener = StockScreener(screener_cfg)
    strategy = ScreeningStrategy(screener=screener, max_holdings=5)

    dates = [date(2025, 1, i) for i in range(1, 11)]
    df = _make_dummy_df([100.0] * 10, dates)

    ctx = StrategyContext(
        as_of_date=date(2025, 1, 10),
        portfolio=Portfolio(),
        session_index=9,
        market_data={"SYM": df},
        universe_symbols=["SYM"],
    )
    weights = strategy.generate_target_weights(ctx)
    assert weights == {}
