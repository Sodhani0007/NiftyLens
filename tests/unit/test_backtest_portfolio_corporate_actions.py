"""Unit tests for portfolio accounting and corporate action adjustments."""

from datetime import date

import pytest

from niftylens.backtesting.orders import OrderSide, TradeFill
from niftylens.backtesting.portfolio import Portfolio, Position
from niftylens.common.types import CorporateActionType
from niftylens.etl.corporate_actions import CorporateActionEvent


def test_position_fill_lifecycle():
    """Verify average cost tracking and realized PnL calculation across fills."""
    pos = Position(symbol="INFY")

    # Fill 1: Buy 100 shares @ 1500
    fill1 = TradeFill(
        order_id="o1",
        symbol="INFY",
        side=OrderSide.BUY,
        quantity=100,
        execution_date=date(2025, 1, 1),
        raw_price=1500.0,
        executed_price=1500.0,
        commission_and_fees=10.0,
    )
    pnl1 = pos.apply_fill(fill1)
    assert pnl1 == 0.0
    assert pos.quantity == 100
    assert pos.avg_cost == 1500.0

    # Fill 2: Buy 50 shares @ 1800
    # Expected avg_cost: (100*1500 + 50*1800) / 150 = 240,000 / 150 = 1600.0
    fill2 = TradeFill(
        order_id="o2",
        symbol="INFY",
        side=OrderSide.BUY,
        quantity=50,
        execution_date=date(2025, 1, 5),
        raw_price=1800.0,
        executed_price=1800.0,
        commission_and_fees=10.0,
    )
    pos.apply_fill(fill2)
    assert pos.quantity == 150
    assert pos.avg_cost == pytest.approx(1600.0)

    # Fill 3: Sell 50 shares @ 2000
    # Expected realized PnL: (2000 - 1600) * 50 = 20,000.0
    fill3 = TradeFill(
        order_id="o3",
        symbol="INFY",
        side=OrderSide.SELL,
        quantity=50,
        execution_date=date(2025, 1, 10),
        raw_price=2000.0,
        executed_price=2000.0,
        commission_and_fees=10.0,
    )
    pnl3 = pos.apply_fill(fill3)
    assert pnl3 == pytest.approx(20000.0)
    assert pos.quantity == 100
    assert pos.avg_cost == pytest.approx(1600.0)  # avg cost unchanged on sell

    # Attempting to sell more than held raises ValueError
    fill_oversell = TradeFill(
        order_id="o_err",
        symbol="INFY",
        side=OrderSide.SELL,
        quantity=200,
        execution_date=date(2025, 1, 15),
        raw_price=2000.0,
        executed_price=2000.0,
        commission_and_fees=10.0,
    )
    with pytest.raises(ValueError, match="Cannot sell 200 shares"):
        pos.apply_fill(fill_oversell)


def test_portfolio_cash_accounting_and_reconciliation():
    """Verify cash balance tracking and exact cash reconciliation."""
    portfolio = Portfolio(initial_capital=500_000.0)

    # Buy 100 shares of RELIANCE @ 2500 (turnover = 250,000, fee = 100)
    buy_fill = TradeFill(
        order_id="o1",
        symbol="RELIANCE",
        side=OrderSide.BUY,
        quantity=100,
        execution_date=date(2025, 1, 2),
        raw_price=2500.0,
        executed_price=2500.0,
        commission_and_fees=100.0,
    )
    portfolio.process_fill(buy_fill)
    expected_cash = 500_000.0 - 250_100.0
    assert portfolio.cash == pytest.approx(expected_cash)
    assert portfolio.get_position_quantity("RELIANCE") == 100

    # Cash reconciliation check
    is_reconciled, diff = portfolio.reconcile_cash()
    assert is_reconciled
    assert diff < 1e-4

    # Sell 50 shares @ 2700 (turnover = 135,000, fee = 60)
    sell_fill = TradeFill(
        order_id="o2",
        symbol="RELIANCE",
        side=OrderSide.SELL,
        quantity=50,
        execution_date=date(2025, 1, 10),
        raw_price=2700.0,
        executed_price=2700.0,
        commission_and_fees=60.0,
    )
    portfolio.process_fill(sell_fill)
    expected_cash += 135_000.0 - 60.0
    assert portfolio.cash == pytest.approx(expected_cash)
    assert portfolio.get_position_quantity("RELIANCE") == 50

    is_reconciled, diff = portfolio.reconcile_cash()
    assert is_reconciled


def test_insufficient_cash_prevents_unintended_leverage():
    """Portfolio rejects buy fill when required capital exceeds cash balance."""
    portfolio = Portfolio(initial_capital=10_000.0)
    large_buy = TradeFill(
        order_id="o_huge",
        symbol="HDFCBANK",
        side=OrderSide.BUY,
        quantity=100,
        execution_date=date(2025, 1, 2),
        raw_price=1600.0,
        executed_price=1600.0,  # Required 160,000 > 10,000
        commission_and_fees=50.0,
    )
    with pytest.raises(ValueError, match="Insufficient cash"):
        portfolio.process_fill(large_buy)


def test_stock_split_preserves_portfolio_value():
    """Verify stock split doubles shares, halves cost basis, and preserves continuous valuation."""
    portfolio = Portfolio(initial_capital=1_000_000.0)
    buy_fill = TradeFill(
        order_id="o1",
        symbol="ITC",
        side=OrderSide.BUY,
        quantity=100,
        execution_date=date(2025, 1, 2),
        raw_price=400.0,
        executed_price=400.0,
        commission_and_fees=0.0,
    )
    portfolio.process_fill(buy_fill)
    assert portfolio.positions["ITC"].quantity == 100
    assert portfolio.positions["ITC"].avg_cost == 400.0

    # Mark to market before split at pre-split price 400
    snap_before = portfolio.mark_to_market(date(2025, 1, 2), {"ITC": 400.0})
    val_before = snap_before.total_value

    # Process 1:2 split effective on 2025-01-03
    ca_split = CorporateActionEvent(
        symbol="ITC",
        action_type=CorporateActionType.SPLIT,
        ex_date=date(2025, 1, 3),
        ratio_numerator=2.0,
        ratio_denominator=1.0,
    )
    events = portfolio.process_corporate_actions(date(2025, 1, 3), [ca_split])
    assert len(events) == 1
    assert portfolio.positions["ITC"].quantity == 200
    assert portfolio.positions["ITC"].avg_cost == 200.0

    # Mark to market on ex-date at post-split unadjusted market price 200.0
    snap_after = portfolio.mark_to_market(date(2025, 1, 3), {"ITC": 200.0})
    val_after = snap_after.total_value

    # No artificial gain or loss! 200 * 200 == 100 * 400 == 40,000
    assert val_after == pytest.approx(val_before)


def test_bonus_issue_accounting():
    """Verify bonus share addition and cost basis adjustment."""
    portfolio = Portfolio(initial_capital=100_000.0)
    buy_fill = TradeFill(
        order_id="o1",
        symbol="WIPRO",
        side=OrderSide.BUY,
        quantity=100,
        execution_date=date(2025, 2, 1),
        raw_price=500.0,
        executed_price=500.0,
        commission_and_fees=0.0,
    )
    portfolio.process_fill(buy_fill)

    # 1:1 Bonus issue (ratio 1.0 -> 1 bonus share for every 1 held)
    ca_bonus = CorporateActionEvent(
        symbol="WIPRO",
        action_type=CorporateActionType.BONUS,
        ex_date=date(2025, 2, 5),
        ratio_numerator=1.0,
        ratio_denominator=1.0,
    )
    events = portfolio.process_corporate_actions(date(2025, 2, 5), [ca_bonus])
    assert len(events) == 1
    assert portfolio.positions["WIPRO"].quantity == 200
    assert portfolio.positions["WIPRO"].avg_cost == pytest.approx(250.0)


def test_cash_dividend_credits_portfolio_cash_exactly_once():
    """Verify dividend cash flow accounting without double counting."""
    portfolio = Portfolio(initial_capital=500_000.0)
    buy_fill = TradeFill(
        order_id="o1",
        symbol="COALINDIA",
        side=OrderSide.BUY,
        quantity=1000,
        execution_date=date(2025, 3, 1),
        raw_price=400.0,
        executed_price=400.0,
        commission_and_fees=0.0,
    )
    portfolio.process_fill(buy_fill)
    cash_before = portfolio.cash

    # Dividend ₹15 per share on 1000 shares = ₹15,000
    ca_div = CorporateActionEvent(
        symbol="COALINDIA",
        action_type=CorporateActionType.DIVIDEND,
        ex_date=date(2025, 3, 10),
        dividend_amount=15.0,
    )
    events = portfolio.process_corporate_actions(date(2025, 3, 10), [ca_div])
    assert len(events) == 1
    assert portfolio.cash == pytest.approx(cash_before + 15_000.0)
    assert portfolio.total_dividends_received == pytest.approx(15_000.0)

    # Calling again for next day does not re-apply dividend
    events2 = portfolio.process_corporate_actions(date(2025, 3, 11), [ca_div])
    assert len(events2) == 0
    assert portfolio.cash == pytest.approx(cash_before + 15_000.0)

    # Verify reconciliation with dividend
    is_rec, diff = portfolio.reconcile_cash()
    assert is_rec
    assert diff < 1e-4
