"""Event-driven quantitative backtesting engine and portfolio accounting package."""

from niftylens.backtesting.config import (
    BacktestConfig,
    ExecutionConvention,
    RebalanceFrequency,
)
from niftylens.backtesting.costs import (
    CostBreakdown,
    TransactionCostModel,
)
from niftylens.backtesting.engine import BacktestEngine
from niftylens.backtesting.metrics import (
    BacktestMetrics,
    calculate_portfolio_metrics,
)
from niftylens.backtesting.orders import (
    Order,
    OrderSide,
    OrderStatus,
    TradeFill,
)
from niftylens.backtesting.portfolio import (
    Portfolio,
    PortfolioSnapshot,
    Position,
)
from niftylens.backtesting.reporting import BacktestResult
from niftylens.backtesting.strategy import (
    BaseStrategy,
    BuyAndHoldStrategy,
    EqualWeightPeriodicRebalanceStrategy,
    ScreeningStrategy,
    StrategyContext,
)

__all__ = [
    "BacktestConfig",
    "BacktestEngine",
    "BacktestMetrics",
    "BacktestResult",
    "BaseStrategy",
    "BuyAndHoldStrategy",
    "CostBreakdown",
    "EqualWeightPeriodicRebalanceStrategy",
    "ExecutionConvention",
    "Order",
    "OrderSide",
    "OrderStatus",
    "Portfolio",
    "PortfolioSnapshot",
    "Position",
    "RebalanceFrequency",
    "ScreeningStrategy",
    "StrategyContext",
    "TradeFill",
    "TransactionCostModel",
    "calculate_portfolio_metrics",
]
