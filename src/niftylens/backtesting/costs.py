"""Configurable transaction cost models and slippage calculations for equity simulation."""

from dataclasses import dataclass

from niftylens.backtesting.orders import OrderSide


@dataclass
class CostBreakdown:
    """Detailed itemization of transaction fees, taxes, and slippage.

    Attributes:
        gross_turnover: Total monetary transaction turnover (quantity * executed_price).
        brokerage: Brokerage commission charged.
        stt: Securities Transaction Tax (STT) charged.
        exchange_fees: NSE/BSE transaction and turnover fees.
        sebi_turnover_fee: Regulatory fee for SEBI.
        stamp_duty: State stamp duty applicable to trade delivery.
        gst: Goods and Services Tax applicable on brokerage and exchange/SEBI fees.
        slippage_cost: Estimated monetary difference due to adverse price slippage.
        total_fees: Sum of all non-slippage fees and taxes.
    """

    gross_turnover: float
    brokerage: float
    stt: float
    exchange_fees: float
    sebi_turnover_fee: float
    stamp_duty: float
    gst: float
    slippage_cost: float
    total_fees: float

    def to_dict(self) -> dict[str, float]:
        """Convert cost breakdown to a serializable dictionary."""
        return {
            "gross_turnover": round(self.gross_turnover, 2),
            "brokerage": round(self.brokerage, 2),
            "stt": round(self.stt, 2),
            "exchange_fees": round(self.exchange_fees, 2),
            "sebi_turnover_fee": round(self.sebi_turnover_fee, 2),
            "stamp_duty": round(self.stamp_duty, 2),
            "gst": round(self.gst, 2),
            "slippage_cost": round(self.slippage_cost, 2),
            "total_fees": round(self.total_fees, 2),
        }


@dataclass
class TransactionCostModel:
    """Configurable transaction cost model parameterized for equity cash delivery.

    Assumptions & Disclaimers:
        This model implements standard Indian equity delivery cost structures (or user-customized rates).
        Real-world execution entails variable market impact, auction penalties for short deliveries,
        exchange tariff tiering, and depository participant (DP) charges on debit. These synthetic
        schedules represent research approximations, not guarantees of real-market broker execution.

    Attributes:
        brokerage_pct: Percentage brokerage on turnover (e.g., 0.0005 -> 5 bps).
        brokerage_flat_per_order: Fixed rupee charge per order (e.g. ₹20 flat discount broker).
        brokerage_max_per_order: Maximum cap on per-order brokerage if both pct and flat apply.
        stt_buy_pct: Securities Transaction Tax on delivery buys (e.g., 0.001 -> 0.1%).
        stt_sell_pct: Securities Transaction Tax on delivery sells (e.g., 0.001 -> 0.1%).
        exchange_fee_pct: NSE exchange transaction charges (e.g., 0.0000345 -> ~0.345 bps).
        sebi_turnover_fee_pct: SEBI regulatory turnover charges (e.g., 0.000001 -> ~0.01 bps).
        stamp_duty_buy_pct: Stamp duty on delivery buys (e.g., 0.00015 -> 1.5 bps).
        stamp_duty_sell_pct: Stamp duty on delivery sells (default 0.0 for India equity cash).
        gst_pct: GST applicable on brokerage + exchange fee + sebi fee (e.g., 0.18 -> 18%).
        slippage_bps: Adverse execution slippage in basis points (1 bp = 0.0001 = 0.01%).
    """

    brokerage_pct: float = 0.0005  # 5 bps
    brokerage_flat_per_order: float = 0.0
    brokerage_max_per_order: float | None = 20.0
    stt_buy_pct: float = 0.0010  # 0.10% delivery STT
    stt_sell_pct: float = 0.0010  # 0.10% delivery STT
    exchange_fee_pct: float = 0.0000345
    sebi_turnover_fee_pct: float = 0.0000010
    stamp_duty_buy_pct: float = 0.00015  # 0.015%
    stamp_duty_sell_pct: float = 0.0
    gst_pct: float = 0.18  # 18% GST on brokerage + exchange + SEBI
    slippage_bps: float = 5.0  # 5 bps adverse price slippage

    def calculate_execution_price(self, side: OrderSide, raw_price: float) -> tuple[float, float]:
        """Calculate execution price with adverse slippage applied.

        Buys execute at higher price: raw_price * (1 + slippage_pct).
        Sells execute at lower price: raw_price * (1 - slippage_pct).

        Returns:
            Tuple of (executed_price, per_share_slippage_delta).
        """
        if raw_price <= 0:
            raise ValueError(f"Price must be strictly positive. Got {raw_price}")

        slippage_fraction = (self.slippage_bps / 10_000.0) if self.slippage_bps > 0 else 0.0
        if side == OrderSide.BUY:
            executed_price = raw_price * (1.0 + slippage_fraction)
            slippage_delta = executed_price - raw_price
        else:
            executed_price = raw_price * (1.0 - slippage_fraction)
            slippage_delta = raw_price - executed_price

        return executed_price, slippage_delta

    def calculate_costs(
        self,
        side: OrderSide,
        raw_price: float,
        executed_price: float,
        quantity: int,
    ) -> CostBreakdown:
        """Calculate complete breakdown of transaction costs for an executed trade."""
        if quantity <= 0:
            raise ValueError(f"Quantity must be strictly positive. Got {quantity}")

        gross_turnover = executed_price * quantity

        # Brokerage calculation
        calc_brokerage = (gross_turnover * self.brokerage_pct) + self.brokerage_flat_per_order
        if self.brokerage_max_per_order is not None and self.brokerage_max_per_order > 0:
            calc_brokerage = min(calc_brokerage, self.brokerage_max_per_order)

        # STT calculation
        stt_rate = self.stt_buy_pct if side == OrderSide.BUY else self.stt_sell_pct
        stt = gross_turnover * stt_rate

        # Exchange & SEBI fees
        exchange_fees = gross_turnover * self.exchange_fee_pct
        sebi_fees = gross_turnover * self.sebi_turnover_fee_pct

        # Stamp duty
        stamp_rate = self.stamp_duty_buy_pct if side == OrderSide.BUY else self.stamp_duty_sell_pct
        stamp_duty = gross_turnover * stamp_rate

        # GST on service components (brokerage + exchange fee + SEBI fee)
        gst_taxable_services = calc_brokerage + exchange_fees + sebi_fees
        gst = gst_taxable_services * self.gst_pct

        # Total fees and slippage monetary cost
        total_fees = calc_brokerage + stt + exchange_fees + sebi_fees + stamp_duty + gst
        slippage_cost = abs(executed_price - raw_price) * quantity

        return CostBreakdown(
            gross_turnover=gross_turnover,
            brokerage=calc_brokerage,
            stt=stt,
            exchange_fees=exchange_fees,
            sebi_turnover_fee=sebi_fees,
            stamp_duty=stamp_duty,
            gst=gst,
            slippage_cost=slippage_cost,
            total_fees=total_fees,
        )

    @classmethod
    def zero_cost(cls) -> "TransactionCostModel":
        """Factory for a zero-cost, zero-slippage ideal simulation model."""
        return cls(
            brokerage_pct=0.0,
            brokerage_flat_per_order=0.0,
            brokerage_max_per_order=None,
            stt_buy_pct=0.0,
            stt_sell_pct=0.0,
            exchange_fee_pct=0.0,
            sebi_turnover_fee_pct=0.0,
            stamp_duty_buy_pct=0.0,
            stamp_duty_sell_pct=0.0,
            gst_pct=0.0,
            slippage_bps=0.0,
        )

    @classmethod
    def standard_indian_delivery(cls) -> "TransactionCostModel":
        """Factory for realistic Indian equity cash delivery cost schedule."""
        return cls(
            brokerage_pct=0.0003,  # 3 bps or ₹20 max discount broker
            brokerage_flat_per_order=0.0,
            brokerage_max_per_order=20.0,
            stt_buy_pct=0.0010,  # 0.1% on buy
            stt_sell_pct=0.0010,  # 0.1% on sell
            exchange_fee_pct=0.0000345,  # 0.00345% NSE
            sebi_turnover_fee_pct=0.0000010,  # 0.0001% SEBI
            stamp_duty_buy_pct=0.00015,  # 0.015% state stamp duty
            stamp_duty_sell_pct=0.0,
            gst_pct=0.18,  # 18% GST
            slippage_bps=5.0,  # 5 bps slippage
        )
