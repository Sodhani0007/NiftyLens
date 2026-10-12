"""Comprehensive audit and hardening regression tests for Phase 6.1.

Covers:
    - Audit A: Execution timing (NEXT_OPEN vs SAME_CLOSE), lookahead avoidance, missing bar handling.
    - Audit B: Corporate actions (splits, bonus, dividends, fractional shares, cash-in-lieu, deterministic ordering).
    - Audit C: Performance metric mathematics (Sharpe, Sortino, Information Ratio, edge cases).
    - Audit D: Order execution, transaction costs, cash reserve enforcement, sell-before-buy sequencing.
    - Audit E: Data integrity validation, trade PnL attribution after corporate actions.
"""

import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from niftylens.backtesting.config import (
    BacktestConfig,
    ExecutionConvention,
    RebalanceFrequency,
)
from niftylens.backtesting.costs import TransactionCostModel
from niftylens.backtesting.engine import BacktestEngine
from niftylens.backtesting.metrics import calculate_portfolio_metrics
from niftylens.backtesting.orders import Order, OrderSide, OrderStatus, TradeFill
from niftylens.backtesting.portfolio import Portfolio, PortfolioSnapshot, Position
from niftylens.backtesting.strategy import BuyAndHoldStrategy
from niftylens.common.types import CorporateActionType
from niftylens.etl.corporate_actions import CorporateActionEvent

# ==============================================================================
# AUDIT A: EXECUTION TIMING & LOOKAHEAD
# ==============================================================================


def test_audit_a_next_open_execution_timing_and_no_lookahead():
    """Verify Day T signal queues orders that only execute on Day T+1 open."""
    dates = [date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)]
    df = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [100.0, 110.0, 120.0],
            "high": [105.0, 115.0, 125.0],
            "low": [95.0, 105.0, 115.0],
            "close": [102.0, 112.0, 122.0],
            "volume": [1000, 1000, 1000],
            "adj_close": [102.0, 112.0, 122.0],
        }
    )
    market_data = {"SYM": df}
    cfg = BacktestConfig(
        initial_capital=100_000.0,
        execution_convention=ExecutionConvention.NEXT_OPEN,
        rebalance_frequency=RebalanceFrequency.DAILY,
        cash_reserve_pct=0.0,
    )
    engine = BacktestEngine(
        strategy=BuyAndHoldStrategy(["SYM"]),
        config=cfg,
        cost_model=TransactionCostModel.zero_cost(),
    )
    portfolio = engine.run(market_data)

    # Order generated on Day 0 (Jan 1) close, executed on Day 1 (Jan 2) open
    assert len(portfolio.fills) == 1
    fill = portfolio.fills[0]
    assert fill.execution_date == date(2025, 1, 2)
    assert fill.raw_price == 110.0  # Jan 2 Open, not Jan 1 Close or Jan 2 Close


def test_audit_a_missing_open_price_rejects_pending_order():
    """Verify that a pending NEXT_OPEN order is rejected if Day T+1 open price is missing or zero."""
    portfolio = Portfolio(initial_capital=100_000.0)
    cfg = BacktestConfig(
        initial_capital=100_000.0,
        execution_convention=ExecutionConvention.NEXT_OPEN,
    )
    engine = BacktestEngine(
        strategy=BuyAndHoldStrategy(["SYM"]),
        config=cfg,
        cost_model=TransactionCostModel.zero_cost(),
    )

    order = Order(
        order_id="ord_1",
        symbol="SYM",
        side=OrderSide.BUY,
        quantity=50,
        created_date=date(2025, 1, 1),
    )

    # Bar with open = 0.0 (e.g. suspended / halted security)
    bar_lookup = {("SYM", date(2025, 1, 2)): {"open": 0.0, "close": 100.0}}
    engine._execute_orders(
        orders=[order],
        portfolio=portfolio,
        execution_date=date(2025, 1, 2),
        price_field="open",
        bar_lookup=bar_lookup,
    )

    assert order.status == OrderStatus.REJECTED
    assert "Missing open price" in order.rejection_reason
    assert len(portfolio.fills) == 0


def test_audit_a_modifying_future_bar_does_not_change_past_portfolio():
    """Verify modifying Day 3 data has zero impact on Day 1 and Day 2 portfolio state."""
    dates = [date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)]
    df1 = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [100.0, 105.0, 110.0],
            "high": [102.0, 107.0, 115.0],
            "low": [98.0, 103.0, 108.0],
            "close": [101.0, 106.0, 112.0],
            "volume": [1000] * 3,
            "adj_close": [101.0, 106.0, 112.0],
        }
    )
    df2 = df1.copy()
    # Heavily shock Day 3 prices in df2
    df2.loc[2, "open"] = 500.0
    df2.loc[2, "close"] = 600.0

    cfg = BacktestConfig(
        initial_capital=100_000.0,
        execution_convention=ExecutionConvention.NEXT_OPEN,
    )
    cost = TransactionCostModel.zero_cost()

    p1 = BacktestEngine(BuyAndHoldStrategy(["S"]), cfg, cost).run({"S": df1})
    p2 = BacktestEngine(BuyAndHoldStrategy(["S"]), cfg, cost).run({"S": df2})

    # Day 1 and Day 2 snapshots must be identical
    assert p1.daily_snapshots[0].total_value == p2.daily_snapshots[0].total_value
    assert p1.daily_snapshots[1].total_value == p2.daily_snapshots[1].total_value
    assert p1.fills[0].raw_price == p2.fills[0].raw_price
    assert p1.fills[0].execution_date == p2.fills[0].execution_date


# ==============================================================================
# AUDIT B: CORPORATE ACTIONS & PORTFOLIO ACCOUNTING
# ==============================================================================


def test_audit_b_case1_split_effective_on_ex_date_overnight_position():
    """Case 1: Split effective on ex-date with overnight position."""
    pos = Position(symbol="ABC", quantity=100, avg_cost=400.0)
    whole, frac = pos.apply_split(2.0)
    assert whole == 100
    assert frac == 0.0
    assert pos.quantity == 200
    assert pos.avg_cost == 200.0


def test_audit_b_case2_bonus_shares_and_fractional_share_cash_in_lieu():
    """Case 2: Fractional shares in bonus issue receive cash-in-lieu, conserving economic value."""
    portfolio = Portfolio(initial_capital=10_000.0)
    pos = Position(symbol="DEF", quantity=15, avg_cost=100.0)
    portfolio.positions["DEF"] = pos

    # 1:2 bonus (0.5 bonus ratio -> 1 bonus share per 2 held)
    # 15 * 0.5 = 7.5 shares -> 7 whole shares + 0.5 fraction
    ca = CorporateActionEvent(
        symbol="DEF",
        ex_date=date(2025, 2, 1),
        action_type=CorporateActionType.BONUS,
        ratio_numerator=1.0,
        ratio_denominator=2.0,
    )
    events = portfolio.process_corporate_actions(
        date(2025, 2, 1),
        [ca],
        market_prices={"DEF": 200.0},
    )

    assert len(events) == 1
    # 15 + 7 = 22 whole shares held
    assert portfolio.positions["DEF"].quantity == 22
    # 0.5 fractional share @ Rs 200 ex_price = Rs 100 credited in lieu of fraction
    assert portfolio.cash == pytest.approx(10_000.0 + 100.0)
    # Total economic wealth conserved: 22 shares * 200 + 100 cash = 4500 (plus 10,000 cash)
    # Prior value was 15 shares * 300 (pre-bonus equivalent) = 4500
    assert (portfolio.positions["DEF"].quantity * 200.0 + portfolio.cash) == pytest.approx(
        10_000.0 + 4500.0
    )


def test_audit_b_case3_cash_dividend_entitlement():
    """Case 3: Cash dividend entitlement based on eligible overnight holdings."""
    portfolio = Portfolio(initial_capital=50_000.0)
    portfolio.positions["XYZ"] = Position(symbol="XYZ", quantity=100, avg_cost=250.0)

    ca = CorporateActionEvent(
        symbol="XYZ",
        ex_date=date(2025, 3, 1),
        action_type=CorporateActionType.DIVIDEND,
        dividend_amount=7.50,
    )
    portfolio.process_corporate_actions(date(2025, 3, 1), [ca])

    # 100 shares * 7.50 = 750.0 cash dividend
    assert portfolio.cash == pytest.approx(50_000.0 + 750.0)
    assert portfolio.total_dividends_received == pytest.approx(750.0)
    # Position quantity and cost basis unchanged
    assert portfolio.positions["XYZ"].quantity == 100
    assert portfolio.positions["XYZ"].avg_cost == 250.0


def test_audit_b_case4_split_plus_dividend_same_date():
    """Case 4: Split and dividend on the same date with deterministic DIVIDEND -> SPLIT ordering."""
    portfolio = Portfolio(initial_capital=10_000.0)
    portfolio.positions["GHI"] = Position(symbol="GHI", quantity=100, avg_cost=500.0)

    # Dividend Rs 10/share, Split 2:1 (ratio 2.0)
    ca_div = CorporateActionEvent(
        symbol="GHI",
        ex_date=date(2025, 4, 1),
        action_type=CorporateActionType.DIVIDEND,
        dividend_amount=10.0,
    )
    ca_split = CorporateActionEvent(
        symbol="GHI",
        ex_date=date(2025, 4, 1),
        action_type=CorporateActionType.SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
    )

    # Regardless of input list order, DIVIDEND executes first on pre-split shares
    portfolio.process_corporate_actions(date(2025, 4, 1), [ca_split, ca_div])

    # Dividend on 100 pre-split shares: 100 * 10 = 1000
    assert portfolio.cash == pytest.approx(11_000.0)
    # Split: 100 shares become 200 shares @ avg cost 250
    assert portfolio.positions["GHI"].quantity == 200
    assert portfolio.positions["GHI"].avg_cost == 250.0


def test_audit_b_case5_multiple_actions_deterministic_ordering():
    """Case 5: Deterministic ordering produces identical state regardless of input order."""

    def run_actions(actions_list):
        p = Portfolio(initial_capital=100_000.0)
        p.positions["MNO"] = Position(symbol="MNO", quantity=100, avg_cost=1000.0)
        p.process_corporate_actions(date(2025, 5, 1), actions_list, market_prices={"MNO": 250.0})
        return p.positions["MNO"].quantity, p.positions["MNO"].avg_cost, p.cash

    ca1 = CorporateActionEvent(
        symbol="MNO",
        ex_date=date(2025, 5, 1),
        action_type=CorporateActionType.DIVIDEND,
        dividend_amount=20.0,
    )
    ca2 = CorporateActionEvent(
        symbol="MNO",
        ex_date=date(2025, 5, 1),
        action_type=CorporateActionType.SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
    )
    ca3 = CorporateActionEvent(
        symbol="MNO",
        ex_date=date(2025, 5, 1),
        action_type=CorporateActionType.BONUS,
        ratio_numerator=1.0,
        ratio_denominator=1.0,
    )

    q1, c1, cash1 = run_actions([ca1, ca2, ca3])
    q2, c2, cash2 = run_actions([ca3, ca2, ca1])
    q3, c3, cash3 = run_actions([ca2, ca1, ca3])

    assert q1 == q2 == q3 == 400
    assert c1 == c2 == c3 == 250.0
    assert cash1 == cash2 == cash3 == 102_000.0


def test_audit_b_case6_corporate_action_no_position():
    """Case 6: Corporate action when there is no position is safely ignored without state change."""
    portfolio = Portfolio(initial_capital=100_000.0)
    ca = CorporateActionEvent(
        symbol="NOT_HELD",
        ex_date=date(2025, 6, 1),
        action_type=CorporateActionType.DIVIDEND,
        dividend_amount=50.0,
    )
    events = portfolio.process_corporate_actions(date(2025, 6, 1), [ca])
    assert len(events) == 0
    assert portfolio.cash == 100_000.0
    assert len(portfolio.positions) == 0


def test_audit_b_case7_corporate_action_alongside_pending_orders():
    """Case 7: Corporate action processes on overnight holding before pending orders execute at open."""
    dates = [date(2025, 1, 1), date(2025, 1, 2)]
    df = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [100.0, 50.0],  # Day 2 opens at 50 after 1:2 split
            "high": [105.0, 55.0],
            "low": [95.0, 48.0],
            "close": [100.0, 52.0],
            "volume": [1000, 1000],
            "adj_close": [50.0, 52.0],
        }
    )
    ca_split = CorporateActionEvent(
        symbol="SYM",
        ex_date=date(2025, 1, 2),
        action_type=CorporateActionType.SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
    )

    # Strategy buys on Day 1, which executes on Day 2 Open
    cfg = BacktestConfig(
        initial_capital=100_000.0,
        execution_convention=ExecutionConvention.NEXT_OPEN,
    )
    engine = BacktestEngine(
        strategy=BuyAndHoldStrategy(["SYM"]),
        config=cfg,
        cost_model=TransactionCostModel.zero_cost(),
        corporate_actions=[ca_split],
    )
    portfolio = engine.run({"SYM": df})

    # Pending buy executed on Day 2 at Open price (50.0) AFTER the split was processed on overnight 0 holdings
    assert len(portfolio.fills) == 1
    assert portfolio.fills[0].raw_price == 50.0


def test_audit_b_case8_missing_or_inconsistent_ex_date_price_fallback():
    """Case 8: Missing ex-date price for fractional bonus falls back to avg_cost without crashing."""
    portfolio = Portfolio(initial_capital=10_000.0)
    pos = Position(symbol="SYM", quantity=5, avg_cost=100.0)
    portfolio.positions["SYM"] = pos

    # 1:2 bonus on 5 shares -> 2 whole + 0.5 fraction
    ca = CorporateActionEvent(
        symbol="SYM",
        ex_date=date(2025, 1, 2),
        action_type=CorporateActionType.BONUS,
        ratio_numerator=1.0,
        ratio_denominator=2.0,
    )
    # market_prices is empty / missing ex_price
    portfolio.process_corporate_actions(date(2025, 1, 2), [ca], market_prices={})

    # Fraction 0.5 falls back to post-bonus pos.avg_cost (100.0 / 1.5 = 66.6667) -> cash credit = 33.3333
    assert portfolio.cash == pytest.approx(10_000.0 + (50.0 / 1.5))
    assert portfolio.positions["SYM"].quantity == 7


def test_audit_b_case9_portfolio_value_continuity_across_split():
    """Case 9: Portfolio marked-to-market equity is continuous across ex-date when price adjusts."""
    # Day 1: 100 shares @ 1000 = 100,000 equity + 100k cash = 200,000
    # Split 2:1 overnight -> 200 shares
    # Day 2 opens @ 500: 200 shares @ 500 = 100,000 equity + 100k cash = 200,000!
    portfolio = Portfolio(initial_capital=100_000.0)
    portfolio.positions["SPLIT_CO"] = Position("SPLIT_CO", 100, 1000.0)
    snap1 = portfolio.mark_to_market(date(2025, 1, 1), {"SPLIT_CO": 1000.0})

    ca = CorporateActionEvent(
        symbol="SPLIT_CO",
        ex_date=date(2025, 1, 2),
        action_type=CorporateActionType.SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
    )
    portfolio.process_corporate_actions(date(2025, 1, 2), [ca], market_prices={"SPLIT_CO": 500.0})
    snap2 = portfolio.mark_to_market(date(2025, 1, 2), {"SPLIT_CO": 500.0})

    assert snap1.total_value == pytest.approx(200_000.0)
    assert snap2.total_value == pytest.approx(200_000.0)
    assert snap2.daily_return == pytest.approx(0.0)


def test_audit_b_case10_cash_holdings_and_pnl_reconciliation():
    """Case 10: Cash, shares, fees, dividends, and marked-to-market equity reconcile exactly."""
    portfolio = Portfolio(initial_capital=200_000.0)

    # Buy 100 shares @ 1000 with fee 20
    fill_buy = TradeFill("b1", "TCS", OrderSide.BUY, 100, date(2025, 1, 1), 1000.0, 1000.0, 20.0)
    portfolio.process_fill(fill_buy)

    # Receive dividend Rs 15
    ca_div = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2025, 1, 2),
        action_type=CorporateActionType.DIVIDEND,
        dividend_amount=15.0,
    )
    portfolio.process_corporate_actions(date(2025, 1, 2), [ca_div])

    # Sell 50 shares @ 1200 with fee 20
    fill_sell = TradeFill("s1", "TCS", OrderSide.SELL, 50, date(2025, 1, 3), 1200.0, 1200.0, 20.0)
    portfolio.process_fill(fill_sell)

    # Snapshot at Day 3 with TCS @ 1250
    snap = portfolio.mark_to_market(date(2025, 1, 3), {"TCS": 1250.0})

    # Exact cash verification:
    # Initial: 200,000
    # Buy: -100,000 - 20 = -100,020
    # Div: +1,500
    # Sell: +60,000 - 20 = +59,980
    # Expected cash: 200,000 - 100,020 + 1,500 + 59,980 = 161,460.0
    expected_cash = 200_000.0 - 100_020.0 + 1_500.0 + 59_980.0
    assert portfolio.cash == pytest.approx(expected_cash)

    # Holdings: 50 shares @ 1250 = 62,500
    expected_equity = 50 * 1250.0
    assert snap.equity_value == pytest.approx(expected_equity)
    assert snap.total_value == pytest.approx(expected_cash + expected_equity)

    # Realized PnL: 50 * (1200 - 1000) = 10,000
    assert portfolio.positions["TCS"].realized_pnl == pytest.approx(10_000.0)

    # Total fees: 40.0
    assert portfolio.total_fees_paid == pytest.approx(40.0)

    # Reconcile method returns True
    is_rec, diff = portfolio.reconcile_cash()
    assert is_rec


# ==============================================================================
# AUDIT C: PERFORMANCE METRIC MATHEMATICS
# ==============================================================================


def test_audit_c_sharpe_periodic_excess_returns():
    """Verify Sharpe ratio calculates from periodic excess returns and annualized volatility."""
    # 5 sessions, daily returns
    dates = [date(2025, 1, i) for i in range(1, 6)]
    returns = [0.01, 0.02, 0.01, 0.02, 0.01]
    values = [100.0]
    for r in returns:
        values.append(values[-1] * (1.0 + r))

    snapshots = [
        PortfolioSnapshot(
            as_of_date=dates[i],
            cash=0.0,
            equity_value=values[i + 1],
            total_value=values[i + 1],
            holdings_count=1,
            daily_pnl=values[i + 1] - values[i],
            daily_return=returns[i],
        )
        for i in range(5)
    ]

    rf = 0.06
    ann_factor = 252.0
    daily_rf = (1.0 + rf) ** (1.0 / ann_factor) - 1.0

    ret_series = pd.Series(returns)
    daily_std = float(ret_series.std(ddof=1))
    mean_excess = float((ret_series - daily_rf).mean())
    expected_sharpe = (mean_excess / daily_std) * math.sqrt(ann_factor)

    metrics = calculate_portfolio_metrics(
        snapshots=snapshots,
        fills=[],
        risk_free_rate=rf,
        annualization_factor=ann_factor,
        min_sessions_for_annualization=5,
    )

    assert metrics.sharpe_ratio == pytest.approx(expected_sharpe, rel=1e-4)


def test_audit_c_sortino_downside_deviation():
    """Verify Sortino ratio uses downside deviation of periodic excess returns."""
    dates = [date(2025, 1, i) for i in range(1, 6)]
    # Mix of positive and negative returns
    returns = [0.03, -0.01, 0.02, -0.02, 0.01]
    values = [100.0]
    for r in returns:
        values.append(values[-1] * (1.0 + r))

    snapshots = [
        PortfolioSnapshot(
            as_of_date=dates[i],
            cash=0.0,
            equity_value=values[i + 1],
            total_value=values[i + 1],
            holdings_count=1,
            daily_pnl=values[i + 1] - values[i],
            daily_return=returns[i],
        )
        for i in range(5)
    ]

    rf = 0.05
    ann_factor = 252.0
    daily_rf = (1.0 + rf) ** (1.0 / ann_factor) - 1.0

    ret_series = pd.Series(returns)
    excess = ret_series - daily_rf
    mean_excess = float(excess.mean())
    downside_sq = np.minimum(0.0, excess.values) ** 2
    downside_dev = math.sqrt(float(np.mean(downside_sq)))
    expected_sortino = (mean_excess / downside_dev) * math.sqrt(ann_factor)

    metrics = calculate_portfolio_metrics(
        snapshots=snapshots,
        fills=[],
        risk_free_rate=rf,
        annualization_factor=ann_factor,
        min_sessions_for_annualization=5,
    )

    assert metrics.sortino_ratio == pytest.approx(expected_sortino, rel=1e-4)


def test_audit_c_zero_variance_returns_none_not_error():
    """Verify zero variance in returns produces None for Sharpe and Sortino without ZeroDivisionError."""
    dates = [date(2025, 1, i) for i in range(1, 6)]
    snapshots = [
        PortfolioSnapshot(
            as_of_date=d,
            cash=100.0,
            equity_value=0.0,
            total_value=100.0,
            holdings_count=0,
            daily_pnl=0.0,
            daily_return=0.0,
        )
        for d in dates
    ]
    metrics = calculate_portfolio_metrics(snapshots=snapshots, fills=[])
    assert metrics.annualized_volatility == 0.0
    assert metrics.sharpe_ratio is None
    assert metrics.sortino_ratio is None


# ==============================================================================
# AUDIT D: ORDER EXECUTION & COSTS
# ==============================================================================


def test_audit_d_integer_share_sizing_and_cash_reserve():
    """Verify that integer share sizing never breaches cash_reserve_pct."""
    portfolio = Portfolio(initial_capital=100_000.0)
    cfg = BacktestConfig(
        initial_capital=100_000.0,
        cash_reserve_pct=0.10,  # 10% reserve -> Rs 10,000 kept in cash
        max_position_pct=1.0,
    )
    cost_model = TransactionCostModel.zero_cost()
    engine = BacktestEngine(BuyAndHoldStrategy(["ABC"]), cfg, cost_model)

    # Generate orders allocating 100% of portfolio
    orders = engine._generate_orders(
        portfolio=portfolio,
        target_weights={"ABC": 1.0},
        close_prices={"ABC": 1000.0},
        current_date=date(2025, 1, 1),
    )

    # Allocatable capital = 100k * (1 - 0.10) = 90k -> 90 shares @ 1000
    assert len(orders) == 1
    assert orders[0].quantity == 90
    assert isinstance(orders[0].quantity, int)


def test_audit_d_sell_before_buy_frees_cash():
    """Verify selling an existing position frees cash on same session to buy another position."""
    portfolio = Portfolio(initial_capital=10_000.0)
    portfolio.positions["OLD_SYM"] = Position("OLD_SYM", 100, 100.0)  # Value = 10,000

    cfg = BacktestConfig(
        initial_capital=20_000.0,
        cash_reserve_pct=0.0,
        execution_convention=ExecutionConvention.SAME_CLOSE,
    )
    engine = BacktestEngine(BuyAndHoldStrategy(["OLD_SYM"]), cfg, TransactionCostModel.zero_cost())

    sell_order = Order(
        symbol="OLD_SYM",
        side=OrderSide.SELL,
        quantity=100,
        created_date=date(2025, 1, 1),
        order_id="s1",
    )
    buy_order = Order(
        symbol="NEW_SYM",
        side=OrderSide.BUY,
        quantity=200,
        created_date=date(2025, 1, 1),
        order_id="b1",
    )

    # Pass in [buy, sell] order; engine MUST execute sells first
    engine._execute_orders(
        portfolio=portfolio,
        orders=[buy_order, sell_order],
        execution_date=date(2025, 1, 1),
        price_field="close",
        bar_lookup={
            ("OLD_SYM", date(2025, 1, 1)): {"close": 100.0},
            ("NEW_SYM", date(2025, 1, 1)): {"close": 100.0},
        },
    )

    assert sell_order.status == OrderStatus.FILLED
    assert buy_order.status == OrderStatus.FILLED
    assert portfolio.get_position_quantity("OLD_SYM") == 0
    assert portfolio.get_position_quantity("NEW_SYM") == 200


def test_audit_d_slippage_direction_and_brokerage_cap():
    """Verify buy slippage increases executed price, sell slippage decreases it, and brokerage is capped."""
    model = TransactionCostModel(
        brokerage_pct=0.0003,
        brokerage_max_per_order=20.0,
        slippage_bps=10.0,  # 10 bps
    )
    buy_exec, _ = model.calculate_execution_price(OrderSide.BUY, 1000.0)
    sell_exec, _ = model.calculate_execution_price(OrderSide.SELL, 1000.0)

    assert buy_exec == pytest.approx(1001.0)
    assert sell_exec == pytest.approx(999.0)

    # Turnover 10,00,000 -> 0.03% = 300, capped at 20
    costs = model.calculate_costs(OrderSide.BUY, 1000.0, 1001.0, 1000)
    assert costs.brokerage == pytest.approx(20.0)


# ==============================================================================
# AUDIT E: DATA INTEGRITY & AUDIT TRAIL
# ==============================================================================


def test_audit_e_rejects_duplicate_dates_and_missing_columns():
    """Verify input validation rejects duplicate dates or missing required OHLC columns."""
    cfg = BacktestConfig(initial_capital=100_000.0)
    engine = BacktestEngine(BuyAndHoldStrategy(["SYM"]), cfg, TransactionCostModel.zero_cost())

    # Duplicate dates
    df_dup = pd.DataFrame(
        {
            "trade_date": [date(2025, 1, 1), date(2025, 1, 1)],
            "open": [100.0, 100.0],
            "close": [101.0, 101.0],
        }
    )
    with pytest.raises(ValueError, match="duplicate trade_date"):
        engine.run({"SYM": df_dup})

    # Missing required column 'open'
    df_missing = pd.DataFrame(
        {
            "trade_date": [date(2025, 1, 1)],
            "close": [101.0],
        }
    )
    with pytest.raises(ValueError, match="missing required columns"):
        engine.run({"SYM": df_missing})


def test_audit_e_trade_pnl_corporate_action_aware():
    """Verify trade fill realized PnL correctly accounts for stock splits between buy and sell."""
    pos = Position(symbol="ABC")

    # Buy 100 shares @ 400
    buy_fill = TradeFill("b1", "ABC", OrderSide.BUY, 100, date(2025, 1, 1), 400.0, 400.0, 0.0)
    pos.apply_fill(buy_fill)

    # 1:2 split occurs (2.0 ratio) -> 200 shares @ avg cost 200.0
    pos.apply_split(2.0)

    # Sell 100 shares @ 300 (post-split price)
    sell_fill = TradeFill("s1", "ABC", OrderSide.SELL, 100, date(2025, 1, 5), 300.0, 300.0, 0.0)
    pos.apply_fill(sell_fill)

    # Profit: (300 - 200) * 100 = +10,000 (NOT negative or unadjusted!)
    assert sell_fill.realized_pnl == pytest.approx(10_000.0)
    assert pos.realized_pnl == pytest.approx(10_000.0)
    assert pos.quantity == 100
    assert pos.avg_cost == 200.0
