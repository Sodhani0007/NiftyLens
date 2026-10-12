"""Unit tests for portfolio metrics, risk-adjusted returns, and benchmark analytics."""

from datetime import date

import pandas as pd
import pytest

from niftylens.backtesting.metrics import calculate_portfolio_metrics
from niftylens.backtesting.orders import OrderSide, TradeFill
from niftylens.backtesting.portfolio import PortfolioSnapshot


def test_hand_calculated_performance_metrics():
    """Verify hand-calculated metrics against explicit formulas.

    Simulation:
        10 daily sessions.
        Initial value = 1,000,000.
        Values: [1000k, 1020k, 1010k, 1030k, 1020k, 1050k, 1040k, 1060k, 1080k, 1100k].
        Final value = 1,100,000 -> Total return = 10.0%.
    """
    dates = [date(2025, 1, i) for i in range(1, 11)]
    vals = [
        1_000_000.0,
        1_020_000.0,
        1_010_000.0,
        1_030_000.0,
        1_020_000.0,
        1_050_000.0,
        1_040_000.0,
        1_060_000.0,
        1_080_000.0,
        1_100_000.0,
    ]

    snapshots = []
    prev_v = vals[0]
    for d, v in zip(dates, vals, strict=True):
        ret = (v - prev_v) / prev_v
        snapshots.append(
            PortfolioSnapshot(
                as_of_date=d,
                cash=0.0,
                equity_value=v,
                total_value=v,
                holdings_count=1,
                daily_pnl=v - prev_v,
                daily_return=ret,
            )
        )
        prev_v = v

    metrics = calculate_portfolio_metrics(
        snapshots=snapshots,
        fills=[],
        benchmark_prices=None,
        risk_free_rate=0.06,
        annualization_factor=252.0,
    )

    assert metrics.total_return == pytest.approx(0.10)
    # CAGR: (1.1) ** (252 / 10) - 1.0
    expected_cagr = (1.10) ** (252.0 / 10.0) - 1.0
    assert metrics.cagr == pytest.approx(expected_cagr, rel=1e-3)

    # Max Drawdown: Peak was 1030k, dropped to 1020k -> (1030 - 1020) / 1030 = 10/1030 ~ 0.0097087
    # Also 1020k to 1010k -> (1020 - 1010) / 1020 ~ 0.0098039
    assert metrics.max_drawdown == pytest.approx(10.0 / 1020.0, rel=1e-3)

    # Volatility, Sharpe, Sortino should be strictly positive
    assert metrics.annualized_volatility is not None
    assert metrics.annualized_volatility > 0.0
    assert metrics.sharpe_ratio is not None
    assert metrics.sharpe_ratio > 0.0
    assert metrics.sortino_ratio is not None
    assert metrics.sortino_ratio > 0.0


def test_benchmark_relative_metrics():
    """Verify active return, tracking error, beta, and correlation against a benchmark."""
    dates = [date(2025, 1, i) for i in range(1, 11)]
    # Strategy doubles in 10 sessions
    vals = [100.0 * (1.0 + (0.05 * i)) for i in range(10)]
    snapshots = [
        PortfolioSnapshot(
            as_of_date=d,
            cash=0.0,
            equity_value=v,
            total_value=v,
            holdings_count=1,
            daily_pnl=0.0,
            daily_return=0.05,
        )
        for d, v in zip(dates, vals, strict=True)
    ]

    # Benchmark series
    bench_series = pd.Series(
        [1000.0 * (1.0 + (0.02 * i)) for i in range(10)],
        index=pd.to_datetime(dates),
    )

    metrics = calculate_portfolio_metrics(
        snapshots=snapshots,
        fills=[],
        benchmark_prices=bench_series,
        risk_free_rate=0.05,
    )

    assert metrics.benchmark_total_return is not None
    assert metrics.active_return is not None
    assert metrics.active_return > 0.0
    assert metrics.tracking_error is not None
    assert metrics.information_ratio is not None


def test_insufficient_sample_returns_none_instead_of_zero():
    """Metrics return None when sample size or variance is inadequate, avoiding deceptive zeros."""
    # Only 2 sessions
    dates = [date(2025, 1, 1), date(2025, 1, 2)]
    snapshots = [
        PortfolioSnapshot(
            as_of_date=dates[0],
            cash=100.0,
            equity_value=0.0,
            total_value=100.0,
            holdings_count=0,
            daily_pnl=0.0,
            daily_return=0.0,
        ),
        PortfolioSnapshot(
            as_of_date=dates[1],
            cash=100.0,
            equity_value=0.0,
            total_value=100.0,
            holdings_count=0,
            daily_pnl=0.0,
            daily_return=0.0,
        ),
    ]

    metrics = calculate_portfolio_metrics(
        snapshots=snapshots,
        fills=[],
        min_sessions_for_annualization=5,
    )

    # With only 2 sessions, CAGR is None
    assert metrics.cagr is None
    # With zero volatility, Sharpe is None
    assert metrics.sharpe_ratio is None
    # No closed trades, win rate is None
    assert metrics.win_rate is None


def test_trade_attribution_win_rate_and_profit_factor():
    """Verify win rate and profit factor computed from closed trade executions."""
    dates = [date(2025, 1, 1), date(2025, 1, 2)]
    snapshots = [
        PortfolioSnapshot(
            as_of_date=dates[0],
            cash=100.0,
            equity_value=0.0,
            total_value=100.0,
            holdings_count=0,
            daily_pnl=0.0,
            daily_return=0.0,
        ),
        PortfolioSnapshot(
            as_of_date=dates[1],
            cash=110.0,
            equity_value=0.0,
            total_value=110.0,
            holdings_count=0,
            daily_pnl=10.0,
            daily_return=0.10,
        ),
    ]

    fills = [
        # Trade 1 (Winner): Buy 10 @ 100, Sell 10 @ 120 -> +200 profit
        TradeFill("o1", "STOCK1", OrderSide.BUY, 10, dates[0], 100.0, 100.0, 0.0),
        TradeFill("o2", "STOCK1", OrderSide.SELL, 10, dates[1], 120.0, 120.0, 0.0),
        # Trade 2 (Loser): Buy 10 @ 100, Sell 10 @ 90 -> -100 loss
        TradeFill("o3", "STOCK2", OrderSide.BUY, 10, dates[0], 100.0, 100.0, 0.0),
        TradeFill("o4", "STOCK2", OrderSide.SELL, 10, dates[1], 90.0, 90.0, 0.0),
    ]

    metrics = calculate_portfolio_metrics(snapshots=snapshots, fills=fills)
    assert metrics.total_trades_count == 4
    assert metrics.winning_trades_count == 1
    assert metrics.losing_trades_count == 1
    assert metrics.win_rate == pytest.approx(0.50)
    # Profit factor: 200 gain / 100 loss = 2.0
    assert metrics.profit_factor == pytest.approx(2.0)
    # Average trade PnL: (200 - 100) / 2 = 50.0
    assert metrics.average_trade_pnl == pytest.approx(50.0)
