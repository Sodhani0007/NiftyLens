"""Rigorous lookahead leakage prevention and deterministic reproducibility tests."""

from datetime import date

import pandas as pd

from niftylens.backtesting.config import (
    BacktestConfig,
    ExecutionConvention,
    RebalanceFrequency,
)
from niftylens.backtesting.costs import TransactionCostModel
from niftylens.backtesting.engine import BacktestEngine
from niftylens.backtesting.portfolio import Portfolio
from niftylens.backtesting.strategy import BuyAndHoldStrategy, ScreeningStrategy
from niftylens.common.types import CorporateActionType
from niftylens.etl.corporate_actions import CorporateActionEvent
from niftylens.screening.engine import ScreenerConfiguration, StockScreener
from niftylens.screening.filters import PriceAboveSmaRule


def _create_leakage_fixture() -> dict[str, pd.DataFrame]:
    dates = [
        date(2025, 1, 1),
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 4),
        date(2025, 1, 5),
    ]
    df1 = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [100.0, 102.0, 104.0, 106.0, 108.0],
            "close": [101.0, 103.0, 105.0, 107.0, 109.0],
            "adj_close": [101.0, 103.0, 105.0, 107.0, 109.0],
        }
    )
    df2 = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [200.0, 202.0, 204.0, 206.0, 208.0],
            "close": [201.0, 203.0, 205.0, 207.0, 209.0],
            "adj_close": [201.0, 203.0, 205.0, 207.0, 209.0],
        }
    )
    return {"A": df1, "B": df2}


def test_deterministic_repeatability():
    """Rule 11: Repeated runs with identical data and configuration produce bit-for-bit identical results."""
    market_data = _create_leakage_fixture()
    cfg = BacktestConfig(
        initial_capital=500_000.0,
        execution_convention=ExecutionConvention.NEXT_OPEN,
        rebalance_frequency=RebalanceFrequency.DAILY,
    )
    cost_model = TransactionCostModel.standard_indian_delivery()

    # Run 1
    engine1 = BacktestEngine(
        strategy=BuyAndHoldStrategy(["A", "B"]),
        config=cfg,
        cost_model=cost_model,
    )
    p1 = engine1.run(market_data)

    # Run 2
    engine2 = BacktestEngine(
        strategy=BuyAndHoldStrategy(["A", "B"]),
        config=cfg,
        cost_model=cost_model,
    )
    p2 = engine2.run(market_data)

    assert len(p1.fills) == len(p2.fills)
    assert len(p1.daily_snapshots) == len(p2.daily_snapshots)

    for f1, f2 in zip(p1.fills, p2.fills, strict=True):
        assert f1.symbol == f2.symbol
        assert f1.quantity == f2.quantity
        assert f1.executed_price == f2.executed_price
        assert f1.commission_and_fees == f2.commission_and_fees

    for s1, s2 in zip(p1.daily_snapshots, p2.daily_snapshots, strict=True):
        assert s1.as_of_date == s2.as_of_date
        assert s1.total_value == s2.total_value
        assert s1.cash == s2.cash
        assert s1.equity_value == s2.equity_value


def test_appending_future_observations_does_not_alter_past_history():
    """Rule 12: Appending future trading dates does not change past portfolio snapshots or fills."""
    market_data_base = _create_leakage_fixture()

    # Base run on first 3 days
    dates_3 = [date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)]
    data_3 = {k: v[v["trade_date"].isin(dates_3)].copy() for k, v in market_data_base.items()}

    cfg = BacktestConfig(
        initial_capital=500_000.0,
        execution_convention=ExecutionConvention.NEXT_OPEN,
        rebalance_frequency=RebalanceFrequency.DAILY,
    )
    engine_base = BacktestEngine(
        strategy=BuyAndHoldStrategy(["A"]),
        config=cfg,
        cost_model=TransactionCostModel.zero_cost(),
    )
    p_base = engine_base.run(data_3)

    # Extended run on all 5 days
    engine_extended = BacktestEngine(
        strategy=BuyAndHoldStrategy(["A"]),
        config=cfg,
        cost_model=TransactionCostModel.zero_cost(),
    )
    p_extended = engine_extended.run(market_data_base)

    # Past 3 daily snapshots must be strictly identical
    assert len(p_extended.daily_snapshots) >= 3
    for s_base, s_ext in zip(p_base.daily_snapshots, p_extended.daily_snapshots[:3], strict=True):
        assert s_base.as_of_date == s_ext.as_of_date
        assert s_base.total_value == s_ext.total_value
        assert s_base.cash == s_ext.cash
        assert s_base.equity_value == s_ext.equity_value


def test_future_corporate_action_does_not_leak_into_earlier_portfolio_state():
    """Rule 3: Corporate actions effective on Day 4 do not affect portfolio state on Day 1-3."""
    market_data = _create_leakage_fixture()
    cfg = BacktestConfig(
        initial_capital=100_000.0,
        execution_convention=ExecutionConvention.NEXT_OPEN,
    )
    ca_split = CorporateActionEvent(
        symbol="A",
        action_type=CorporateActionType.SPLIT,
        ex_date=date(2025, 1, 4),
        ratio_numerator=2.0,
        ratio_denominator=1.0,
    )
    engine = BacktestEngine(
        strategy=BuyAndHoldStrategy(["A"]),
        config=cfg,
        corporate_actions=[ca_split],
        cost_model=TransactionCostModel.zero_cost(),
    )
    p = engine.run(market_data)

    # On Day 2 and Day 3, shares held must still be pre-split
    snap_day2 = next(s for s in p.daily_snapshots if s.as_of_date == date(2025, 1, 2))
    snap_day3 = next(s for s in p.daily_snapshots if s.as_of_date == date(2025, 1, 3))
    snap_day4 = next(s for s in p.daily_snapshots if s.as_of_date == date(2025, 1, 4))

    qty_day2 = snap_day2.positions["A"]
    qty_day3 = snap_day3.positions["A"]
    qty_day4 = snap_day4.positions["A"]

    assert qty_day2 == qty_day3
    assert qty_day4 == 2 * qty_day3


def test_adjusted_signal_prices_do_not_replace_unadjusted_execution_prices():
    """Rule 7: Signals evaluate adj_close, but executions occur at unadjusted market prices."""
    dates = [date(2025, 1, 1), date(2025, 1, 2)]
    df = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [1000.0, 1000.0],  # Real unadjusted open
            "close": [1000.0, 1000.0],
            "adj_close": [500.0, 500.0],  # Backward-adjusted price
        }
    )
    cfg = BacktestConfig(
        initial_capital=100_000.0,
        execution_convention=ExecutionConvention.NEXT_OPEN,
    )
    engine = BacktestEngine(
        strategy=BuyAndHoldStrategy(["TEST"]),
        config=cfg,
        cost_model=TransactionCostModel.zero_cost(),
    )
    p = engine.run({"TEST": df})

    fill = p.fills[0]
    # Executed price MUST be unadjusted open (1000.0), NOT adj_close (500.0)
    assert fill.raw_price == 1000.0
    assert fill.executed_price == 1000.0


def test_screening_does_not_see_future_bars():
    """Rule 4: Screening strategy receives only historical bars with trade_date <= as_of_date."""
    screener_cfg = ScreenerConfiguration(rules=[PriceAboveSmaRule(window=3)])
    screener = StockScreener(screener_cfg)
    strategy = ScreeningStrategy(screener=screener, max_holdings=5)

    dates = [date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 4)]
    # Day 4 has an artificial huge spike
    df = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [10.0, 10.0, 10.0, 1000.0],
            "close": [10.0, 10.0, 10.0, 1000.0],
            "adj_close": [10.0, 10.0, 10.0, 1000.0],
        }
    )

    from niftylens.backtesting.strategy import StrategyContext

    ctx = StrategyContext(
        as_of_date=date(2025, 1, 3),
        portfolio=Portfolio(),
        session_index=2,
        market_data={"SYM": df},
        universe_symbols=["SYM"],
    )

    # Strategy point-in-time slice ensures Day 4 is pruned before feeding screener
    weights = strategy.generate_target_weights(ctx)
    # On day 3, close=10.0, sma(3)=10.0 -> close not > sma, so candidate fails filter
    assert weights == {}
