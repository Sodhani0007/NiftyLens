"""Integration tests for event-driven BacktestEngine chronological execution."""

from datetime import date

import pandas as pd

from niftylens.backtesting.config import (
    BacktestConfig,
    ExecutionConvention,
    RebalanceFrequency,
)
from niftylens.backtesting.costs import TransactionCostModel
from niftylens.backtesting.engine import BacktestEngine
from niftylens.backtesting.reporting import BacktestResult
from niftylens.backtesting.strategy import BuyAndHoldStrategy


def _create_mock_market_data() -> dict[str, pd.DataFrame]:
    dates = [
        date(2025, 1, 1),
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 6),
        date(2025, 1, 7),
    ]

    df_tcs = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [3500.0, 3520.0, 3550.0, 3580.0, 3600.0],
            "high": [3530.0, 3560.0, 3590.0, 3610.0, 3620.0],
            "low": [3490.0, 3510.0, 3530.0, 3570.0, 3590.0],
            "close": [3510.0, 3540.0, 3570.0, 3600.0, 3610.0],
            "volume": [500_000] * 5,
            "adj_close": [3510.0, 3540.0, 3570.0, 3600.0, 3610.0],
        }
    )

    df_infy = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [1500.0, 1510.0, 1520.0, 1540.0, 1550.0],
            "high": [1520.0, 1530.0, 1550.0, 1560.0, 1570.0],
            "low": [1490.0, 1500.0, 1510.0, 1530.0, 1540.0],
            "close": [1505.0, 1515.0, 1535.0, 1545.0, 1560.0],
            "volume": [800_000] * 5,
            "adj_close": [1505.0, 1515.0, 1535.0, 1545.0, 1560.0],
        }
    )

    return {"TCS": df_tcs, "INFY": df_infy}


def test_next_open_execution_timing():
    """Verify orders generated at Day T close execute at Day T+1 Open."""
    market_data = _create_mock_market_data()
    cfg = BacktestConfig(
        initial_capital=1_000_000.0,
        execution_convention=ExecutionConvention.NEXT_OPEN,
        rebalance_frequency=RebalanceFrequency.DAILY,
        cash_reserve_pct=0.05,
        max_position_pct=0.50,
    )
    cost_model = TransactionCostModel.zero_cost()
    strategy = BuyAndHoldStrategy(symbols=["TCS", "INFY"])

    engine = BacktestEngine(strategy=strategy, config=cfg, cost_model=cost_model)
    portfolio = engine.run(market_data)

    # Day 0 (2025-01-01): Signal generated at close. Pending orders queued.
    # Day 1 (2025-01-02): Pending orders executed at Day 1 Open prices!
    assert len(portfolio.fills) == 2

    tcs_fill = next(f for f in portfolio.fills if f.symbol == "TCS")
    infy_fill = next(f for f in portfolio.fills if f.symbol == "INFY")

    # Execution date must be 2025-01-02 (Day 1), NOT 2025-01-01 (Day 0)
    assert tcs_fill.execution_date == date(2025, 1, 2)
    assert infy_fill.execution_date == date(2025, 1, 2)

    # Executed at Day 1 Open: TCS open was 3520.0, INFY open was 1510.0
    assert tcs_fill.raw_price == 3520.0
    assert infy_fill.raw_price == 1510.0

    # Final portfolio value marks to market
    assert len(portfolio.daily_snapshots) == 5
    assert portfolio.cash >= 0.0

    # Reconcile cash
    is_rec, diff = portfolio.reconcile_cash()
    assert is_rec


def test_same_close_execution_timing():
    """Verify SAME_CLOSE convention executes at Day T Close immediately."""
    market_data = _create_mock_market_data()
    cfg = BacktestConfig(
        initial_capital=500_000.0,
        execution_convention=ExecutionConvention.SAME_CLOSE,
        rebalance_frequency=RebalanceFrequency.DAILY,
        cash_reserve_pct=0.0,
        max_position_pct=0.50,
    )
    cost_model = TransactionCostModel.zero_cost()
    strategy = BuyAndHoldStrategy(symbols=["TCS"])

    engine = BacktestEngine(strategy=strategy, config=cfg, cost_model=cost_model)
    portfolio = engine.run(market_data)

    assert len(portfolio.fills) == 1
    fill = portfolio.fills[0]
    # Executed on Day 0 (2025-01-01) at Day 0 Close (3510.0)
    assert fill.execution_date == date(2025, 1, 1)
    assert fill.raw_price == 3510.0


def test_rebalancing_executes_sells_before_buys():
    """Verify rebalance frees capital by executing sell orders prior to buy orders."""
    dates = [date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)]
    # Day 1: hold 100% in ASSET_A. Day 2: rebalance to 100% in ASSET_B
    df_a = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [100.0, 100.0, 100.0],
            "high": [105.0, 105.0, 105.0],
            "low": [95.0, 95.0, 95.0],
            "close": [100.0, 100.0, 100.0],
            "adj_close": [100.0, 100.0, 100.0],
        }
    )
    df_b = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [50.0, 50.0, 50.0],
            "high": [52.0, 52.0, 52.0],
            "low": [48.0, 48.0, 48.0],
            "close": [50.0, 50.0, 50.0],
            "adj_close": [50.0, 50.0, 50.0],
        }
    )

    from niftylens.backtesting.strategy import BaseStrategy

    class RotateStrategy(BaseStrategy):
        def generate_target_weights(self, context):
            if context.session_index == 0:
                return {"ASSET_A": 1.0}
            else:
                return {"ASSET_B": 1.0}

    cfg = BacktestConfig(
        initial_capital=10_000.0,
        execution_convention=ExecutionConvention.NEXT_OPEN,
        rebalance_frequency=RebalanceFrequency.DAILY,
        cash_reserve_pct=0.0,
        max_position_pct=1.0,
    )
    engine = BacktestEngine(
        strategy=RotateStrategy(name="Rotate"),
        config=cfg,
        cost_model=TransactionCostModel.zero_cost(),
    )
    portfolio = engine.run({"ASSET_A": df_a, "ASSET_B": df_b})

    # Day 1: Buy ASSET_A
    # Day 2: Rebalance signaled
    # Day 3: ASSET_A sold first, then ASSET_B bought!
    assert len(portfolio.fills) >= 2
    day3_fills = [f for f in portfolio.fills if f.execution_date == date(2025, 1, 3)]
    assert len(day3_fills) == 2
    assert day3_fills[0].side.value == "SELL"
    assert day3_fills[0].symbol == "ASSET_A"
    assert day3_fills[1].side.value == "BUY"
    assert day3_fills[1].symbol == "ASSET_B"


def test_missing_execution_price_does_not_fill():
    """Verify orders for suspended instruments with missing prices are rejected safely."""
    dates = [date(2025, 1, 1), date(2025, 1, 2)]
    df_good = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [100.0, 100.0],
            "close": [100.0, 100.0],
            "adj_close": [100.0, 100.0],
        }
    )
    # df_bad missing Day 2 bar completely (suspended)
    df_bad = pd.DataFrame(
        {
            "trade_date": [dates[0]],
            "open": [200.0],
            "close": [200.0],
            "adj_close": [200.0],
        }
    )

    cfg = BacktestConfig(
        initial_capital=50_000.0,
        execution_convention=ExecutionConvention.NEXT_OPEN,
        rebalance_frequency=RebalanceFrequency.DAILY,
    )
    engine = BacktestEngine(
        strategy=BuyAndHoldStrategy(symbols=["GOOD", "BAD"]),
        config=cfg,
        cost_model=TransactionCostModel.zero_cost(),
    )
    portfolio = engine.run({"GOOD": df_good, "BAD": df_bad})

    # Only GOOD should fill on Day 2 Open
    assert len(portfolio.fills) == 1
    assert portfolio.fills[0].symbol == "GOOD"


def test_backtest_result_reporting_and_serialization():
    """Verify BacktestResult outputs equity curve, trade log, and structured JSON."""
    market_data = _create_mock_market_data()
    cfg = BacktestConfig(initial_capital=100_000.0)
    engine = BacktestEngine(
        strategy=BuyAndHoldStrategy(symbols=["TCS"]),
        config=cfg,
        cost_model=TransactionCostModel.standard_indian_delivery(),
    )
    portfolio = engine.run(market_data)

    res = BacktestResult.from_run(
        strategy_name="BuyAndHoldTCS",
        config=cfg,
        portfolio=portfolio,
        universe_symbols=["TCS", "INFY"],
    )

    assert not res.equity_curve.empty
    assert "total_value" in res.equity_curve.columns
    assert "drawdown" in res.equity_curve.columns
    assert not res.trade_log.empty

    json_str = res.to_json()
    assert "provenance" in json_str
    assert "metrics" in json_str
    assert "SYNTHETIC FIXTURE RUN" in json_str
