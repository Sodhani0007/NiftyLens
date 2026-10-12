"""Order and trade execution data structures for backtesting simulation."""

import uuid
from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class OrderSide(StrEnum):
    """Direction of the trade order."""

    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(StrEnum):
    """Lifecycle status of a simulated order."""

    PENDING = "PENDING"
    FILLED = "FILLED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


@dataclass
class Order:
    """Trade order submitted by a strategy.

    Attributes:
        symbol: NSE equity symbol (e.g. 'RELIANCE').
        side: Direction of the order (BUY or SELL).
        quantity: Share quantity requested.
        created_date: Date on which the order signal was generated.
        order_id: Unique identifier for tracking order lifecycle.
        target_weight: Intended target portfolio weight if model-driven.
        status: Current order status (default: PENDING).
        rejection_reason: Explanatory note if order is rejected or cancelled.
    """

    symbol: str
    side: OrderSide
    quantity: int
    created_date: date
    order_id: str = ""
    target_weight: float | None = None
    status: OrderStatus = OrderStatus.PENDING
    rejection_reason: str | None = None

    def __post_init__(self) -> None:
        if not self.order_id:
            self.order_id = f"ord_{uuid.uuid4().hex[:8]}"
        if self.quantity <= 0:
            raise ValueError(f"Order quantity must be strictly positive. Got {self.quantity}")


@dataclass
class TradeFill:
    """Execution fill record representing an executed trade.

    Attributes:
        order_id: Identifier of the initiating order.
        symbol: NSE equity symbol.
        side: OrderSide (BUY or SELL).
        quantity: Executed share quantity.
        execution_date: Date on which execution occurred.
        raw_price: Unadjusted market price before slippage.
        executed_price: Realized price after applying adverse slippage.
        commission_and_fees: Total transaction costs (brokerage + taxes + levies).
        fill_id: Unique fill identifier.
        cost_breakdown: Optional detailed dictionary or breakdown of fee components.
    """

    order_id: str
    symbol: str
    side: OrderSide
    quantity: int
    execution_date: date
    raw_price: float
    executed_price: float
    commission_and_fees: float
    fill_id: str = ""
    cost_breakdown: dict[str, float] | None = None
    realized_pnl: float | None = None

    def __post_init__(self) -> None:
        if not self.fill_id:
            self.fill_id = f"fill_{uuid.uuid4().hex[:8]}"
        if self.quantity <= 0:
            raise ValueError(f"Fill quantity must be strictly positive. Got {self.quantity}")
        if self.executed_price <= 0:
            raise ValueError(f"Executed price must be positive. Got {self.executed_price}")

    @property
    def gross_turnover(self) -> float:
        """Gross value of the transaction before fees."""
        return self.quantity * self.executed_price

    @property
    def net_cash_flow(self) -> float:
        """Net cash impact on portfolio cash balance.

        For BUY: -(gross_turnover + commission_and_fees)
        For SELL: +(gross_turnover - commission_and_fees)
        """
        if self.side == OrderSide.BUY:
            return -(self.gross_turnover + self.commission_and_fees)
        else:
            return self.gross_turnover - self.commission_and_fees
