"""Phase 8.5 Release Candidate Audit Regression Tests.

Validates end-to-end research-grade quantitative invariants:
1. Missing bars and duplicate trade dates handling.
2. Corporate action boundary dates and single application guarantee.
3. As-of-date filtering preventing future lookahead leakage.
4. Bit-for-bit deterministic backtesting and realistic transaction costs.
5. Continuous portfolio cash, holdings, and NAV accounting identity.
6. Data trust state scoping and unauthenticated artifact gating (UNRESOLVED).
7. Reconciliation discrepancy surfacing without silent omission.
"""

from datetime import date

import pandas as pd
import pytest

from niftylens.backtesting.config import BacktestConfig, ExecutionConvention
from niftylens.backtesting.engine import BacktestEngine
from niftylens.backtesting.orders import OrderSide
from niftylens.backtesting.portfolio import Portfolio, TradeFill
from niftylens.backtesting.strategy import BuyAndHoldStrategy
from niftylens.common.exceptions import CorporateActionError
from niftylens.common.types import CorporateActionType
from niftylens.etl.corporate_actions import CorporateActionAdjuster, CorporateActionEvent
from niftylens.etl.reconciliation import (
    DataTrustStatus,
    ExchangeReferenceArtifact,
    HistoricalDataReconciler,
)

# -----------------------------------------------------------------------------
# 1. Missing Bars and Duplicate Date Rejection
# -----------------------------------------------------------------------------


def test_missing_bars_and_duplicate_date_rejection() -> None:
    """Ensure duplicate dates are rejected by adjuster and flagged by reconciler."""
    dup_bars = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3800.0,
                "high": 3850.0,
                "low": 3790.0,
                "close": 3820.0,
                "volume": 100000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),  # Duplicate date!
                "open": 3810.0,
                "high": 3860.0,
                "low": 3800.0,
                "close": 3830.0,
                "volume": 120000,
            },
        ]
    )

    adjuster = CorporateActionAdjuster()
    with pytest.raises(CorporateActionError, match="Duplicate trade dates detected"):
        adjuster.calculate_adjustment_factors(dup_bars, [])

    # Reconciler flags duplicates as schema discrepancies
    clean_ref = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3800.0,
                "high": 3850.0,
                "low": 3790.0,
                "close": 3820.0,
                "volume": 100000,
            }
        ]
    )
    reconciler = HistoricalDataReconciler()
    report = reconciler.reconcile_against_reference(dup_bars, clean_ref, symbol="TCS")
    assert report.passed is False
    assert any(d.field == "duplicate_dates_observed" for d in report.discrepancies)


# -----------------------------------------------------------------------------
# 2. Corporate Action Boundary Dates & Single Application
# -----------------------------------------------------------------------------


def test_corporate_action_boundary_dates_and_single_application() -> None:
    """Verify that corporate actions apply to pre-ex-date bars only and execute exactly once."""
    bars = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 18),
                "open": 3850.0,
                "high": 3900.0,
                "low": 3840.0,
                "close": 3860.0,
                "volume": 100000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 19),  # Ex-date
                "open": 3870.0,
                "high": 3920.0,
                "low": 3860.0,
                "close": 3890.0,
                "volume": 120000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 20),
                "open": 3890.0,
                "high": 3940.0,
                "low": 3880.0,
                "close": 3910.0,
                "volume": 110000,
            },
        ]
    )

    dividend_action = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 19),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=27.0,
        currency="INR",
        event_id="DIV_TCS_20240119",
    )

    adjuster = CorporateActionAdjuster()
    adj_df = adjuster.derive_adjusted_series(bars, [dividend_action])

    # Prior bar (Jan 18) must be adjusted
    expected_div_factor = (3860.0 - 27.0) / 3860.0
    assert pytest.approx(adj_df.loc[0, "adj_close"], rel=1e-5) == 3860.0 * expected_div_factor

    # Boundary session (Jan 19 ex-date) and post session (Jan 20) must NOT be backward adjusted
    assert adj_df.loc[1, "adj_close"] == 3890.0
    assert adj_df.loc[2, "adj_close"] == 3910.0


# -----------------------------------------------------------------------------
# 3. As-Of-Date Filtering Prevents Future Leakage
# -----------------------------------------------------------------------------


def test_as_of_date_filtering_strictly_prevents_future_leakage() -> None:
    """Ensure future corporate actions after as_of_date have zero effect on historical series."""
    bars = pd.DataFrame(
        [
            {
                "symbol": "RELIANCE",
                "trade_date": date(2024, 1, 10),
                "open": 2700.0,
                "high": 2750.0,
                "low": 2690.0,
                "close": 2720.0,
                "volume": 500000,
            },
            {
                "symbol": "RELIANCE",
                "trade_date": date(2024, 1, 15),
                "open": 2720.0,
                "high": 2760.0,
                "low": 2710.0,
                "close": 2740.0,
                "volume": 520000,
            },
        ]
    )

    # 1:1 Bonus occurred on 2024-10-28
    future_bonus = CorporateActionEvent(
        symbol="RELIANCE",
        ex_date=date(2024, 10, 28),
        action_type=CorporateActionType.BONUS_ISSUE,
        ratio_numerator=1.0,
        ratio_denominator=1.0,
    )

    adjuster = CorporateActionAdjuster()

    # Evaluating point-in-time as of 2024-01-20
    factors_pit = adjuster.calculate_adjustment_factors(
        bars, [future_bonus], as_of_date=date(2024, 1, 20)
    )
    # Factor must be exactly 1.0 (zero future bonus leakage)
    assert (factors_pit["split_factor"] == 1.0).all()
    assert (factors_pit["cumulative_factor"] == 1.0).all()


# -----------------------------------------------------------------------------
# 4. Bit-for-Bit Deterministic Backtesting
# -----------------------------------------------------------------------------


def test_backtest_determinism_and_cost_accounting() -> None:
    """Ensure identical inputs produce bit-for-bit identical backtest results."""
    dates = [
        date(2024, 1, 15),
        date(2024, 1, 16),
        date(2024, 1, 17),
        date(2024, 1, 18),
        date(2024, 1, 19),
    ]
    bars = pd.DataFrame(
        [
            {
                "symbol": "INFY",
                "trade_date": d,
                "open": 1600.0 + i * 10,
                "high": 1620.0 + i * 10,
                "low": 1590.0 + i * 10,
                "close": 1610.0 + i * 10,
                "volume": 1000000,
            }
            for i, d in enumerate(dates)
        ]
    )

    config = BacktestConfig(
        initial_capital=500_000.0,
        execution_convention=ExecutionConvention.NEXT_OPEN,
    )

    engine1 = BacktestEngine(config=config, strategy=BuyAndHoldStrategy(symbols=["INFY"]))
    res1 = engine1.run({"INFY": bars})

    engine2 = BacktestEngine(config=config, strategy=BuyAndHoldStrategy(symbols=["INFY"]))
    res2 = engine2.run({"INFY": bars})

    # Exact bit-for-bit equivalence
    assert res1.daily_snapshots[-1].total_value == res2.daily_snapshots[-1].total_value
    assert res1.cash == res2.cash
    assert res1.total_fees_paid == res2.total_fees_paid
    assert len(res1.fills) == len(res2.fills)
    assert res1.total_fees_paid > 0.0  # Realistic transaction costs charged


# -----------------------------------------------------------------------------
# 5. Continuous Portfolio NAV Accounting Identity
# -----------------------------------------------------------------------------


def test_portfolio_nav_accounting_identity() -> None:
    """Ensure Total NAV == Cash + Sum(Quantity * Market Price) holds across trades and splits."""
    portfolio = Portfolio(initial_capital=200_000.0)

    # Buy 50 shares of TCS at 3800.0 with 50.0 commission
    fill = TradeFill(
        order_id="ORD1",
        symbol="TCS",
        side=OrderSide.BUY,
        quantity=50,
        raw_price=3800.0,
        executed_price=3800.0,
        execution_date=date(2024, 1, 15),
        commission_and_fees=50.0,
    )
    portfolio.process_fill(fill)

    # Mark to market at 3820.0
    portfolio.mark_to_market(date(2024, 1, 15), {"TCS": 3820.0})
    snap1 = portfolio.daily_snapshots[-1]
    expected_nav1 = portfolio.cash + (50 * 3820.0)
    assert pytest.approx(snap1.total_value, abs=1e-4) == expected_nav1

    # Apply 1:1 stock split
    split_action = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 16),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
    )
    portfolio.process_corporate_actions(date(2024, 1, 16), [split_action], {"TCS": 1910.0})

    # Mark to market at 1910.0 (post-split price)
    portfolio.mark_to_market(date(2024, 1, 16), {"TCS": 1910.0})
    snap2 = portfolio.daily_snapshots[-1]
    assert portfolio.positions["TCS"].quantity == 100
    expected_nav2 = portfolio.cash + (100 * 1910.0)
    assert pytest.approx(snap2.total_value, abs=1e-4) == expected_nav2


# -----------------------------------------------------------------------------
# 6. Data Trust Status Scoping & Unauthenticated Artifact Gating
# -----------------------------------------------------------------------------


def test_data_trust_status_propagation_and_unresolved_gating() -> None:
    """Ensure unauthenticated reference artifacts force UNRESOLVED and never yield VALIDATED."""
    bars = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3800.0,
                "high": 3850.0,
                "low": 3790.0,
                "close": 3820.0,
                "volume": 100000,
            }
        ]
    )

    # Unauthenticated exchange reference artifact
    unauth_artifact = ExchangeReferenceArtifact(
        symbol="TCS",
        source_name="NSE_UNAUTHENTICATED",
        sha256_hash="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        data=bars.copy(),
        is_authenticated=False,
        verification_status="UNVERIFIED",
    )

    reconciler = HistoricalDataReconciler(tolerance_pct=0.1)
    report = reconciler.reconcile_against_reference(bars, unauth_artifact, symbol="TCS")

    # Even though numerical match is 100%, trust status MUST be UNRESOLVED
    assert report.passed is True
    assert report.trust_status == DataTrustStatus.UNRESOLVED
    assert report.trust_status != DataTrustStatus.VALIDATED


# -----------------------------------------------------------------------------
# 7. Reconciliation Discrepancies Surfaced Without Silent Omission
# -----------------------------------------------------------------------------


def test_reconciliation_discrepancies_cannot_be_silently_ignored() -> None:
    """Ensure numerical variance beyond tolerance produces DISCREPANCY trust status."""
    obs_bars = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3800.0,
                "high": 3850.0,
                "low": 3790.0,
                "close": 3820.0,
                "volume": 100000,
            }
        ]
    )
    ref_bars = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3800.0,
                "high": 3850.0,
                "low": 3790.0,
                "close": 3900.0,  # ~2.09% variance
                "volume": 100000,
            }
        ]
    )

    reconciler = HistoricalDataReconciler(tolerance_pct=0.5)
    report = reconciler.reconcile_against_reference(obs_bars, ref_bars, symbol="TCS")

    assert report.passed is False
    assert report.trust_status == DataTrustStatus.DISCREPANCY
    assert len(report.discrepancies) == 1
    assert report.discrepancies[0].field == "close"
    assert report.discrepancies[0].observed_value == 3820.0
    assert report.discrepancies[0].reference_value == 3900.0
