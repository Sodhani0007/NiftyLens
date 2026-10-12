"""Event-driven chronological backtest execution engine."""

from datetime import date

import pandas as pd

from niftylens.backtesting.config import BacktestConfig, ExecutionConvention
from niftylens.backtesting.costs import TransactionCostModel
from niftylens.backtesting.orders import Order, OrderSide, OrderStatus, TradeFill
from niftylens.backtesting.portfolio import Portfolio
from niftylens.backtesting.strategy import BaseStrategy, StrategyContext
from niftylens.etl.corporate_actions import CorporateActionEvent


class BacktestEngine:
    """Chronological event-driven backtesting execution engine.

    Guarantees:
        - Strict Point-in-Time execution: Signals generated at session T close only use data <= T.
        - Lookahead prevention: NEXT_OPEN convention executes orders at session T+1 Open.
        - Unleveraged long-only: Shorting is disallowed; cash cannot become negative.
        - Corporate actions: Splits, bonuses, and dividends are accounted for on overnight holdings.
        - Determinism: Executing identical configurations on identical data yields identical results.
    """

    def __init__(
        self,
        strategy: BaseStrategy,
        config: BacktestConfig,
        cost_model: TransactionCostModel | None = None,
        corporate_actions: list[CorporateActionEvent] | None = None,
        benchmark_series: pd.Series | None = None,
    ) -> None:
        self.strategy = strategy
        self.config = config
        self.cost_model = cost_model or TransactionCostModel.standard_indian_delivery()
        self.corporate_actions = corporate_actions or []

    def _validate_market_data(
        self, market_data: dict[str, pd.DataFrame]
    ) -> dict[str, pd.DataFrame]:
        """Validate input market data schema, reject duplicate dates, and normalize chronology."""
        if not market_data:
            raise ValueError("Cannot run backtest with empty market data")

        validated: dict[str, pd.DataFrame] = {}
        required_cols = {"trade_date", "open", "close"}

        for sym, df in market_data.items():
            if df is None or df.empty:
                raise ValueError(f"Market data for symbol '{sym}' is empty or None")

            missing = required_cols - set(df.columns)
            if missing:
                raise ValueError(f"Symbol '{sym}' is missing required columns: {sorted(missing)}")

            # Check for duplicate trade dates
            if df["trade_date"].duplicated().any():
                dup_dates = df[df["trade_date"].duplicated()]["trade_date"].tolist()
                raise ValueError(
                    f"Symbol '{sym}' contains duplicate trade_date entries: {dup_dates[:3]}"
                )

            # Ensure sorted by trade_date ascending
            df_sorted = df.sort_values(by="trade_date").reset_index(drop=True)
            validated[sym] = df_sorted

        return validated

    def run(self, market_data: dict[str, pd.DataFrame]) -> Portfolio:
        """Execute the chronological backtesting simulation across market_data.

        Args:
            market_data: Dict mapping symbol to normalized canonical price DataFrame.
                         Each DataFrame must contain 'trade_date', 'open', 'close'.

        Returns:
            Completed Portfolio instance containing all snapshots, fills, and logs.
        """
        validated_data = self._validate_market_data(market_data)

        # 1. Establish sorted simulation trading dates
        all_dates_set = set()
        for _sym, df in validated_data.items():
            all_dates_set.update(df["trade_date"].dropna().tolist())

        all_dates = sorted(all_dates_set)
        if self.config.start_date:
            all_dates = [d for d in all_dates if d >= self.config.start_date]
        if self.config.end_date:
            all_dates = [d for d in all_dates if d <= self.config.end_date]

        if not all_dates:
            raise ValueError("No trading dates found in market data matching date range")

        # Index data by symbol and trade_date for O(1) bar lookups
        bar_lookup: dict[tuple[str, date], dict[str, float]] = {}
        for sym, df in validated_data.items():
            for _, row in df.iterrows():
                d = row["trade_date"]
                bar_lookup[(sym, d)] = {
                    "open": float(row.get("open", 0.0)),
                    "close": float(row.get("close", 0.0)),
                    "high": float(row.get("high", 0.0)),
                    "low": float(row.get("low", 0.0)),
                    "adj_close": float(row.get("adj_close", row.get("close", 0.0))),
                }

        portfolio = Portfolio(initial_capital=self.config.initial_capital)
        pending_orders: list[Order] = []

        # Chronological session simulation loop
        for session_idx, current_date in enumerate(all_dates):
            # A. Process corporate actions for overnight holdings effective on current_date
            current_open_prices = {
                sym: bar_lookup[(sym, current_date)]["open"]
                for sym in validated_data
                if (sym, current_date) in bar_lookup and bar_lookup[(sym, current_date)]["open"] > 0
            }
            portfolio.process_corporate_actions(
                current_date, self.corporate_actions, current_open_prices
            )

            # B. Execute pending orders (if NEXT_OPEN convention)
            if self.config.execution_convention == ExecutionConvention.NEXT_OPEN and pending_orders:
                self._execute_orders(
                    orders=pending_orders,
                    portfolio=portfolio,
                    execution_date=current_date,
                    price_field="open",
                    bar_lookup=bar_lookup,
                )
                pending_orders = []

            # C. Mark portfolio to market at current_date Close
            # Collect closing prices for held positions and universe
            current_close_prices: dict[str, float] = {}
            for sym in market_data:
                bar = bar_lookup.get((sym, current_date))
                if bar and bar["close"] > 0:
                    current_close_prices[sym] = bar["close"]

            # Validate active holdings have market prices
            for held_sym, pos in portfolio.positions.items():
                if pos.quantity > 0 and held_sym not in current_close_prices:
                    # Look up last known close price
                    last_price = self._get_last_known_price(
                        held_sym, current_date, bar_lookup, all_dates[:session_idx]
                    )
                    if last_price is not None:
                        current_close_prices[held_sym] = last_price
                    else:
                        raise KeyError(
                            f"Missing price for active holding '{held_sym}' on {current_date}"
                        )

            portfolio.mark_to_market(current_date, current_close_prices)

            # D. Evaluate strategy decision at current_date Close
            # Identify active universe symbols on current_date
            active_symbols = [sym for sym in market_data if (sym, current_date) in bar_lookup]

            context = StrategyContext(
                as_of_date=current_date,
                portfolio=portfolio,
                session_index=session_idx,
                market_data=market_data,
                universe_symbols=active_symbols,
            )

            if self.strategy.is_rebalance_due(
                context=context,
                frequency=self.config.rebalance_frequency,
                interval_sessions=self.config.rebalance_interval_sessions,
            ):
                target_weights = self.strategy.generate_target_weights(context)
                new_orders = self._generate_orders(
                    target_weights=target_weights,
                    portfolio=portfolio,
                    current_date=current_date,
                    close_prices=current_close_prices,
                )

                if self.config.execution_convention == ExecutionConvention.SAME_CLOSE:
                    # Execute immediately at current session close
                    self._execute_orders(
                        orders=new_orders,
                        portfolio=portfolio,
                        execution_date=current_date,
                        price_field="close",
                        bar_lookup=bar_lookup,
                    )
                    # Re-mark to market after SAME_CLOSE execution
                    portfolio.daily_snapshots.pop()
                    portfolio.mark_to_market(current_date, current_close_prices)
                else:
                    # Queue for next session open
                    pending_orders.extend(new_orders)

        return portfolio

    def _generate_orders(
        self,
        target_weights: dict[str, float],
        portfolio: Portfolio,
        current_date: date,
        close_prices: dict[str, float],
    ) -> list[Order]:
        """Convert target portfolio weights into discrete integer-share orders.

        Applies:
            - Max position weight constraints.
            - Cash reserve buffer deduction.
            - Integer share sizing rounding.
        """
        orders: list[Order] = []
        total_equity = (
            portfolio.daily_snapshots[-1].total_value
            if portfolio.daily_snapshots
            else portfolio.initial_capital
        )

        # Normalize and constrain weights
        constrained_weights: dict[str, float] = {}
        for sym, w in target_weights.items():
            if w > 0:
                constrained_weights[sym] = min(w, self.config.max_position_pct)

        # Re-scale if sum exceeds (1.0 - cash_reserve_pct)
        sum_w = sum(constrained_weights.values())
        max_allowed_sum = 1.0 - self.config.cash_reserve_pct
        if sum_w > max_allowed_sum and sum_w > 0:
            scale = max_allowed_sum / sum_w
            constrained_weights = {s: w * scale for s, w in constrained_weights.items()}

        # 1. Determine target integer shares
        target_shares: dict[str, int] = {}
        for sym, weight in constrained_weights.items():
            price = close_prices.get(sym)
            if price and price > 0:
                dollar_alloc = total_equity * weight
                target_shares[sym] = int(dollar_alloc // price)

        # 2. Compare against current holdings to generate SELL orders first
        all_symbols = set(portfolio.positions.keys()).union(target_shares.keys())

        # Sell orders first
        for sym in sorted(all_symbols):
            current_qty = portfolio.get_position_quantity(sym)
            target_qty = target_shares.get(sym, 0)
            if target_qty < current_qty:
                sell_qty = current_qty - target_qty
                orders.append(
                    Order(
                        symbol=sym,
                        side=OrderSide.SELL,
                        quantity=sell_qty,
                        created_date=current_date,
                        target_weight=constrained_weights.get(sym, 0.0),
                    )
                )

        # Buy orders second
        for sym in sorted(all_symbols):
            current_qty = portfolio.get_position_quantity(sym)
            target_qty = target_shares.get(sym, 0)
            if target_qty > current_qty:
                buy_qty = target_qty - current_qty
                orders.append(
                    Order(
                        symbol=sym,
                        side=OrderSide.BUY,
                        quantity=buy_qty,
                        created_date=current_date,
                        target_weight=constrained_weights.get(sym, 0.0),
                    )
                )

        return orders

    def _execute_orders(
        self,
        orders: list[Order],
        portfolio: Portfolio,
        execution_date: date,
        price_field: str,
        bar_lookup: dict[tuple[str, date], dict[str, float]],
    ) -> None:
        """Execute orders against market prices on execution_date.

        Execution order:
            1. All SELL orders execute first to generate cash.
            2. BUY orders execute next, constrained by remaining available cash.
        """
        # Separate into sells and buys
        sells = [o for o in orders if o.side == OrderSide.SELL]
        buys = [o for o in orders if o.side == OrderSide.BUY]

        # 1. Process Sells
        for order in sells:
            bar = bar_lookup.get((order.symbol, execution_date))
            if not bar or bar.get(price_field, 0.0) <= 0:
                order.status = OrderStatus.REJECTED
                order.rejection_reason = f"Missing {price_field} price on {execution_date}"
                continue

            raw_price = bar[price_field]
            exec_price, _ = self.cost_model.calculate_execution_price(OrderSide.SELL, raw_price)
            costs = self.cost_model.calculate_costs(
                side=OrderSide.SELL,
                raw_price=raw_price,
                executed_price=exec_price,
                quantity=order.quantity,
            )

            fill = TradeFill(
                order_id=order.order_id,
                symbol=order.symbol,
                side=OrderSide.SELL,
                quantity=order.quantity,
                execution_date=execution_date,
                raw_price=raw_price,
                executed_price=exec_price,
                commission_and_fees=costs.total_fees,
                cost_breakdown=costs.to_dict(),
            )
            portfolio.process_fill(fill)
            order.status = OrderStatus.FILLED

        # 2. Process Buys
        for order in buys:
            bar = bar_lookup.get((order.symbol, execution_date))
            if not bar or bar.get(price_field, 0.0) <= 0:
                order.status = OrderStatus.REJECTED
                order.rejection_reason = f"Missing {price_field} price on {execution_date}"
                continue

            raw_price = bar[price_field]
            exec_price, _ = self.cost_model.calculate_execution_price(OrderSide.BUY, raw_price)

            # Check available cash buffer
            max_qty = self._calculate_max_affordable_shares(
                portfolio=portfolio,
                raw_price=raw_price,
                exec_price=exec_price,
                requested_qty=order.quantity,
            )

            if max_qty <= 0:
                order.status = OrderStatus.REJECTED
                order.rejection_reason = "Insufficient cash to execute buy order"
                continue

            actual_qty = min(order.quantity, max_qty)
            costs = self.cost_model.calculate_costs(
                side=OrderSide.BUY,
                raw_price=raw_price,
                executed_price=exec_price,
                quantity=actual_qty,
            )

            fill = TradeFill(
                order_id=order.order_id,
                symbol=order.symbol,
                side=OrderSide.BUY,
                quantity=actual_qty,
                execution_date=execution_date,
                raw_price=raw_price,
                executed_price=exec_price,
                commission_and_fees=costs.total_fees,
                cost_breakdown=costs.to_dict(),
            )
            portfolio.process_fill(fill)
            order.status = (
                OrderStatus.FILLED if actual_qty == order.quantity else OrderStatus.PARTIALLY_FILLED
            )

    def _calculate_max_affordable_shares(
        self,
        portfolio: Portfolio,
        raw_price: float,
        exec_price: float,
        requested_qty: int,
    ) -> int:
        """Determine maximum whole shares purchasable without exceeding spendable cash.

        Considers:
            - Required cash reserve buffer deduction from portfolio total equity.
            - Exact transaction fee and tax schedules.
        """
        total_equity = (
            portfolio.daily_snapshots[-1].total_value
            if portfolio.daily_snapshots
            else portfolio.initial_capital
        )
        reserved_cash = total_equity * self.config.cash_reserve_pct
        spendable_cash = max(0.0, portfolio.cash - reserved_cash)
        if spendable_cash <= 0 or exec_price <= 0:
            return 0

        # Exact theoretical upper bound: max shares even if fees were 0
        theoretical_max = int(spendable_cash // exec_price)
        if theoretical_max <= 0:
            return 0

        # Search downward from min(requested_qty, theoretical_max)
        test_qty = min(requested_qty, theoretical_max)
        while test_qty > 0:
            costs = self.cost_model.calculate_costs(
                side=OrderSide.BUY,
                raw_price=raw_price,
                executed_price=exec_price,
                quantity=test_qty,
            )
            total_req = (test_qty * exec_price) + costs.total_fees
            if total_req <= spendable_cash:
                return test_qty
            test_qty -= 1

        return 0

    def _get_last_known_price(
        self,
        symbol: str,
        current_date: date,
        bar_lookup: dict[tuple[str, date], dict[str, float]],
        prior_dates: list[date],
    ) -> float | None:
        """Find most recent closing price for symbol prior to current_date."""
        for d in reversed(prior_dates):
            bar = bar_lookup.get((symbol, d))
            if bar and bar["close"] > 0:
                return bar["close"]
        return None
