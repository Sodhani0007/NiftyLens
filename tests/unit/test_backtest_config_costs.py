"""Unit tests for backtest configuration and transaction cost models."""

import pytest

from niftylens.backtesting.config import (
    BacktestConfig,
    ExecutionConvention,
    RebalanceFrequency,
)
from niftylens.backtesting.costs import TransactionCostModel
from niftylens.backtesting.orders import Order, OrderSide, OrderStatus, TradeFill


def test_backtest_config_validation():
    """Verify configuration validation rules and defaults."""
    cfg = BacktestConfig()
    assert cfg.initial_capital == 1_000_000.0
    assert cfg.cash_reserve_pct == 0.01
    assert cfg.max_position_pct == 0.25
    assert cfg.execution_convention == ExecutionConvention.NEXT_OPEN
    assert cfg.rebalance_frequency == RebalanceFrequency.MONTHLY

    with pytest.raises(ValueError, match="initial_capital must be strictly positive"):
        BacktestConfig(initial_capital=0)

    with pytest.raises(ValueError, match="cash_reserve_pct must be in range"):
        BacktestConfig(cash_reserve_pct=1.0)

    with pytest.raises(ValueError, match="max_position_pct must be in range"):
        BacktestConfig(max_position_pct=0.0)

    with pytest.raises(ValueError, match="max_positions must be >= 1"):
        BacktestConfig(max_positions=0)

    with pytest.raises(ValueError, match="rebalance_interval_sessions must be >= 1"):
        BacktestConfig(rebalance_interval_sessions=0)


def test_order_and_trade_fill_contracts():
    """Test Order and TradeFill data structure validations."""
    from datetime import date

    order = Order(
        symbol="TCS",
        side=OrderSide.BUY,
        quantity=100,
        created_date=date(2025, 1, 10),
    )
    assert order.status == OrderStatus.PENDING
    assert order.order_id.startswith("ord_")

    with pytest.raises(ValueError, match="Order quantity must be strictly positive"):
        Order(symbol="TCS", side=OrderSide.BUY, quantity=0, created_date=date(2025, 1, 10))

    fill = TradeFill(
        order_id=order.order_id,
        symbol="TCS",
        side=OrderSide.BUY,
        quantity=100,
        execution_date=date(2025, 1, 11),
        raw_price=3500.0,
        executed_price=3501.75,
        commission_and_fees=50.0,
    )
    assert fill.gross_turnover == 100 * 3501.75
    # For BUY: net cash flow = -(turnover + fees)
    assert fill.net_cash_flow == -(100 * 3501.75 + 50.0)

    sell_fill = TradeFill(
        order_id="ord_sell",
        symbol="TCS",
        side=OrderSide.SELL,
        quantity=50,
        execution_date=date(2025, 1, 15),
        raw_price=3600.0,
        executed_price=3598.2,
        commission_and_fees=30.0,
    )
    # For SELL: net cash flow = turnover - fees
    assert sell_fill.net_cash_flow == (50 * 3598.2 - 30.0)


def test_transaction_cost_model_slippage():
    """Verify adverse execution slippage behavior."""
    cost_model = TransactionCostModel(slippage_bps=10.0)  # 10 bps = 0.0010 = 0.1%

    # BUY executes at higher price
    buy_exec, delta_buy = cost_model.calculate_execution_price(OrderSide.BUY, 1000.0)
    assert buy_exec == pytest.approx(1001.0)
    assert delta_buy == pytest.approx(1.0)

    # SELL executes at lower price
    sell_exec, delta_sell = cost_model.calculate_execution_price(OrderSide.SELL, 1000.0)
    assert sell_exec == pytest.approx(999.0)
    assert delta_sell == pytest.approx(1.0)


def test_standard_indian_delivery_costs_calculation():
    """Verify hand-calculated Indian delivery transaction taxes and brokerage."""
    model = TransactionCostModel.standard_indian_delivery()
    raw_price = 1000.0
    exec_price = 1000.5  # 5 bps slippage
    quantity = 100
    turnover = exec_price * quantity  # 100,050.0

    # BUY
    buy_costs = model.calculate_costs(OrderSide.BUY, raw_price, exec_price, quantity)
    assert buy_costs.gross_turnover == pytest.approx(turnover)

    # Brokerage: min(100,050 * 0.0003 = 30.015, cap 20.0) -> 20.0
    assert buy_costs.brokerage == pytest.approx(20.0)

    # STT on buy: 100,050 * 0.001 = 100.05
    assert buy_costs.stt == pytest.approx(100.05)

    # Stamp duty on buy: 100,050 * 0.00015 = 15.0075
    assert buy_costs.stamp_duty == pytest.approx(15.0075)

    # Exchange fees: 100,050 * 0.0000345 = 3.451725
    assert buy_costs.exchange_fees == pytest.approx(3.451725)

    # GST on (brokerage + exchange + sebi): (20.0 + 3.451725 + 0.10005) * 0.18
    taxable_services = 20.0 + 3.451725 + (100050 * 0.000001)
    expected_gst = taxable_services * 0.18
    assert buy_costs.gst == pytest.approx(expected_gst)

    assert buy_costs.total_fees > 130.0
    assert buy_costs.slippage_cost == pytest.approx(50.0)

    # Convert to dict
    d = buy_costs.to_dict()
    assert "brokerage" in d
    assert "stt" in d
    assert "total_fees" in d


def test_zero_cost_model():
    """Verify zero cost model generates 0 fees and 0 slippage."""
    model = TransactionCostModel.zero_cost()
    exec_price, delta = model.calculate_execution_price(OrderSide.BUY, 500.0)
    assert exec_price == 500.0
    assert delta == 0.0

    costs = model.calculate_costs(OrderSide.BUY, 500.0, 500.0, 200)
    assert costs.total_fees == 0.0
    assert costs.slippage_cost == 0.0
