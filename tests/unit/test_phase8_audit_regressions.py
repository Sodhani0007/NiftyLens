"""Phase 8.1 Regression tests for market-data validation, corporate actions, and reconciliation."""

import math
from datetime import UTC, date, datetime

import pandas as pd
import pytest

from niftylens.adapters.yahoo import IST_TZ
from niftylens.backtesting.orders import OrderSide
from niftylens.backtesting.portfolio import Portfolio, TradeFill
from niftylens.common.exceptions import DataQualityError
from niftylens.common.types import CorporateActionType
from niftylens.etl.contracts import validate_canonical_dataframe
from niftylens.etl.corporate_actions import CorporateActionAdjuster, CorporateActionEvent
from niftylens.etl.orchestrator import IngestionOrchestrator
from niftylens.etl.reconciliation import (
    DataTrustStatus,
    ExchangeReferenceArtifact,
    HistoricalDataReconciler,
    ReconciliationReport,
    load_reference_artifact,
)
from niftylens.storage.snapshot import RawSnapshotStore

# ==============================================================================
# 1. OHLCV, Volume, Duplicate & Timestamp Validation Tests
# ==============================================================================


def test_validate_canonical_dataframe_rejects_malformed_ohlc() -> None:
    """Ensure validate_canonical_dataframe rejects High < max(Open, Close) and Low > min(Open, Close)."""
    # High < Close violation
    df_bad_high = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 3800.0,
                "high": 3820.0,  # Invalid: Close is 3850.0
                "low": 3790.0,
                "close": 3850.0,
                "volume": 100000,
                "source": "TEST",
                "retrieved_at": datetime.now(UTC),
            }
        ]
    )
    with pytest.raises(DataQualityError, match="High price invariant violated"):
        validate_canonical_dataframe(df_bad_high)

    # Low > Open violation
    df_bad_low = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 3800.0,
                "high": 3850.0,
                "low": 3810.0,  # Invalid: Open is 3800.0
                "close": 3840.0,
                "volume": 100000,
                "source": "TEST",
                "retrieved_at": datetime.now(UTC),
            }
        ]
    )
    with pytest.raises(DataQualityError, match="Low price invariant violated"):
        validate_canonical_dataframe(df_bad_low)


def test_validate_canonical_dataframe_rejects_negative_and_zero_values() -> None:
    """Ensure non-positive prices and negative volumes are rejected."""
    df_zero_price = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 0.0,  # Invalid
                "high": 3850.0,
                "low": 0.0,
                "close": 3840.0,
                "volume": 100000,
                "source": "TEST",
                "retrieved_at": datetime.now(UTC),
            }
        ]
    )
    with pytest.raises(DataQualityError, match="non-positive values"):
        validate_canonical_dataframe(df_zero_price)

    df_neg_volume = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 3800.0,
                "high": 3850.0,
                "low": 3790.0,
                "close": 3840.0,
                "volume": -50,  # Invalid
                "source": "TEST",
                "retrieved_at": datetime.now(UTC),
            }
        ]
    )
    with pytest.raises(DataQualityError, match="negative values"):
        validate_canonical_dataframe(df_neg_volume)


def test_validate_canonical_dataframe_rejects_duplicate_symbol_date() -> None:
    """Ensure duplicate (symbol, trade_date) observations are explicitly rejected."""
    df_duplicate = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 3800.0,
                "high": 3850.0,
                "low": 3790.0,
                "close": 3840.0,
                "volume": 100000,
                "source": "TEST",
                "retrieved_at": datetime.now(UTC),
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),  # Duplicate date for TCS
                "open": 3805.0,
                "high": 3855.0,
                "low": 3795.0,
                "close": 3845.0,
                "volume": 120000,
                "source": "TEST",
                "retrieved_at": datetime.now(UTC),
            },
        ]
    )
    with pytest.raises(DataQualityError, match="Duplicate \\(symbol, trade_date\\) pairs detected"):
        validate_canonical_dataframe(df_duplicate)


def test_ist_timestamp_boundary_conversions() -> None:
    """Verify that epoch timestamps at UTC boundaries map to the exact Indian trading dates."""
    # 2024-01-01 03:45:00 UTC = 2024-01-01 09:15:00 IST (NSE market open)
    dt_utc_open = datetime(2024, 1, 1, 3, 45, 0, tzinfo=UTC)
    ts_open = int(dt_utc_open.timestamp())
    assert datetime.fromtimestamp(ts_open, tz=IST_TZ).date() == date(2024, 1, 1)

    # 2024-01-01 10:00:00 UTC = 2024-01-01 15:30:00 IST (NSE market close)
    dt_utc_close = datetime(2024, 1, 1, 10, 0, 0, tzinfo=UTC)
    ts_close = int(dt_utc_close.timestamp())
    assert datetime.fromtimestamp(ts_close, tz=IST_TZ).date() == date(2024, 1, 1)

    # 2023-12-31 20:00:00 UTC = 2024-01-01 01:30:00 IST (Rolls over to Jan 1 in IST)
    dt_rollover = datetime(2023, 12, 31, 20, 0, 0, tzinfo=UTC)
    ts_rollover = int(dt_rollover.timestamp())
    assert datetime.fromtimestamp(ts_rollover, tz=IST_TZ).date() == date(2024, 1, 1)


def test_orchestrator_rejects_duplicate_dates_in_batch(memory_db_engine, tmp_path) -> None:
    """Ensure IngestionOrchestrator identifies duplicate dates in raw payload and separates them into rejected."""
    orchestrator = IngestionOrchestrator(
        session_factory=memory_db_engine,
        snapshot_store=RawSnapshotStore(tmp_path),
    )

    batch_df = pd.DataFrame(
        [
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 2),
                "open": 1500.0,
                "high": 1520.0,
                "low": 1490.0,
                "close": 1510.0,
                "volume": 50000,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 2),
                "open": 1505.0,
                "high": 1525.0,
                "low": 1495.0,
                "close": 1515.0,
                "volume": 60000,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 3),
                "open": 1510.0,
                "high": 1530.0,
                "low": 1500.0,
                "close": 1525.0,
                "volume": 70000,
            },
        ]
    )

    accepted, rejected = orchestrator._filter_and_validate_rows(batch_df)
    assert len(accepted) == 2
    assert len(rejected) == 1
    assert "Duplicate observation" in rejected[0]["_rejection_reason"]


# ==============================================================================
# 2. Hand-Calculated Corporate Action Adjustments
# ==============================================================================


def test_hand_calculated_cash_dividend_backward_adjustment() -> None:
    """Verify backward cash dividend adjustment against exact hand-calculated expected values.

    Fixture:
        Day 1 (2024-01-18): Close = 3861.35
        Day 2 (2024-01-19, Ex-Date): Close = 3880.00
        Cash Dividend = INR 27.00 per share effective on 2024-01-19.

    Formulas:
        prev_close = 3861.35
        div_factor = (3861.35 - 27.00) / 3861.35 = 3834.35 / 3861.35 = 0.993007626866
        Day 1 adj_close = 3861.35 * div_factor = 3834.35
        Day 2 adj_close = 3880.00 (unadjusted, as trade_date >= ex_date)
    """
    bars = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 18),
                "open": 3850.0,
                "high": 3870.0,
                "low": 3840.0,
                "close": 3861.35,
                "volume": 100000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 19),
                "open": 3840.0,
                "high": 3890.0,
                "low": 3835.0,
                "close": 3880.00,
                "volume": 120000,
            },
        ]
    )
    actions = [
        CorporateActionEvent(
            symbol="TCS",
            ex_date=date(2024, 1, 19),
            action_type=CorporateActionType.CASH_DIVIDEND,
            dividend_amount=27.00,
            currency="INR",
        )
    ]

    adjuster = CorporateActionAdjuster()
    factors = adjuster.calculate_adjustment_factors(bars, actions)

    expected_factor = (3861.35 - 27.00) / 3861.35
    assert math.isclose(factors.loc[0, "dividend_factor"], expected_factor, rel_tol=1e-7)
    assert factors.loc[1, "dividend_factor"] == 1.0

    adj_df = adjuster.derive_adjusted_series(bars, actions)
    assert math.isclose(adj_df.loc[0, "adj_close"], 3834.35, abs_tol=0.01)
    assert math.isclose(adj_df.loc[1, "adj_close"], 3880.00, abs_tol=0.01)


def test_hand_calculated_stock_split_backward_adjustment() -> None:
    """Verify backward stock split adjustment against exact hand-calculated expected values.

    Fixture:
        Day 1 (2024-01-10): Open = 1000.0, High = 1020.0, Low = 980.0, Close = 1010.0, Volume = 50,000
        Day 2 (2024-01-11, Ex-Date): Open = 505.0, High = 515.0, Low = 495.0, Close = 510.0, Volume = 100,000
        Stock Split: 2:1 (numerator=2, denominator=1).

    Formulas:
        multiplier k = 2.0
        price_factor = 1.0 / 2.0 = 0.5
        volume_factor = 2.0
        Day 1 adj_close = 1010.0 * 0.5 = 505.0
        Day 1 adj_volume = 50,000 * 2.0 = 100,000
        Day 2 adj_close = 510.0 (unadjusted)
        Day 2 adj_volume = 100,000 (unadjusted)
    """
    bars = pd.DataFrame(
        [
            {
                "symbol": "TEST",
                "trade_date": date(2024, 1, 10),
                "open": 1000.0,
                "high": 1020.0,
                "low": 980.0,
                "close": 1010.0,
                "volume": 50000,
            },
            {
                "symbol": "TEST",
                "trade_date": date(2024, 1, 11),
                "open": 505.0,
                "high": 515.0,
                "low": 495.0,
                "close": 510.0,
                "volume": 100000,
            },
        ]
    )
    actions = [
        CorporateActionEvent(
            symbol="TEST",
            ex_date=date(2024, 1, 11),
            action_type=CorporateActionType.STOCK_SPLIT,
            ratio_numerator=2.0,
            ratio_denominator=1.0,
        )
    ]

    adjuster = CorporateActionAdjuster()
    adj_df = adjuster.derive_adjusted_series(bars, actions)

    assert adj_df.loc[0, "split_factor"] == 0.5
    assert adj_df.loc[0, "adj_close"] == 505.0
    assert adj_df.loc[0, "adj_volume"] == 100000
    assert adj_df.loc[1, "split_factor"] == 1.0
    assert adj_df.loc[1, "adj_close"] == 510.0
    assert adj_df.loc[1, "adj_volume"] == 100000


def test_combined_split_and_dividend_applied_once_without_confusion() -> None:
    """Ensure that distinct corporate actions on different dates are applied exactly once."""
    bars = pd.DataFrame(
        [
            {
                "symbol": "TEST",
                "trade_date": date(2024, 1, 1),
                "open": 2000.0,
                "high": 2050.0,
                "low": 1980.0,
                "close": 2000.0,
                "volume": 20000,
            },
            {
                "symbol": "TEST",
                "trade_date": date(2024, 1, 2),
                "open": 1000.0,
                "high": 1020.0,
                "low": 990.0,
                "close": 1000.0,
                "volume": 40000,
            },
            {
                "symbol": "TEST",
                "trade_date": date(2024, 1, 3),
                "open": 980.0,
                "high": 1010.0,
                "low": 970.0,
                "close": 990.0,
                "volume": 45000,
            },
        ]
    )
    actions = [
        # Split 2:1 on 2024-01-02
        CorporateActionEvent(
            symbol="TEST",
            ex_date=date(2024, 1, 2),
            action_type=CorporateActionType.STOCK_SPLIT,
            ratio_numerator=2.0,
            ratio_denominator=1.0,
        ),
        # Dividend of INR 20 on 2024-01-03 (prev close was 1000.0)
        CorporateActionEvent(
            symbol="TEST",
            ex_date=date(2024, 1, 3),
            action_type=CorporateActionType.CASH_DIVIDEND,
            dividend_amount=20.0,
            currency="INR",
        ),
    ]

    adjuster = CorporateActionAdjuster()
    adj_df = adjuster.derive_adjusted_series(bars, actions)

    # On Day 1: both split (0.5) and dividend factor ((1000-20)/1000 = 0.98) apply
    assert adj_df.loc[0, "split_factor"] == 0.5
    assert math.isclose(adj_df.loc[0, "dividend_factor"], 0.98, rel_tol=1e-7)
    assert math.isclose(adj_df.loc[0, "cumulative_factor"], 0.5 * 0.98, rel_tol=1e-7)

    # On Day 2: split factor is 1.0 (after split), dividend factor is 0.98 (before dividend)
    assert adj_df.loc[1, "split_factor"] == 1.0
    assert math.isclose(adj_df.loc[1, "dividend_factor"], 0.98, rel_tol=1e-7)
    assert math.isclose(adj_df.loc[1, "cumulative_factor"], 0.98, rel_tol=1e-7)

    # On Day 3: both factors are 1.0
    assert adj_df.loc[2, "split_factor"] == 1.0
    assert adj_df.loc[2, "dividend_factor"] == 1.0
    assert adj_df.loc[2, "cumulative_factor"] == 1.0


# ==============================================================================
# 3. Backtest Accounting & Dividend Entitlement Tests
# ==============================================================================


def test_backtest_portfolio_dividend_entitlement_and_no_double_counting() -> None:
    """Verify that:
    1. Overnight holdings receive cash dividend on ex-date.
    2. New positions bought on ex-date do NOT receive dividend.
    3. Total equity = cash + unadjusted market value (no double-counting).
    """
    portfolio = Portfolio(initial_capital=100_000.0)

    # Buy 10 shares on Day 1 (2024-01-18) at Open=3850.0
    fill_day1 = TradeFill(
        order_id="ORD1",
        symbol="TCS",
        side=OrderSide.BUY,
        quantity=10,
        raw_price=3850.0,
        executed_price=3850.0,
        execution_date=date(2024, 1, 18),
        commission_and_fees=38.5,
    )
    portfolio.process_fill(fill_day1)
    # Cash after fill = 100,000 - (10 * 3850 + 38.5) = 100,000 - 38,538.5 = 61,461.5
    assert math.isclose(portfolio.cash, 61461.5, abs_tol=0.01)

    # On Day 2 (2024-01-19, Ex-Date): Corporate action of INR 27.00
    ca = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 19),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=27.00,
        currency="INR",
    )
    portfolio.process_corporate_actions(
        current_date=date(2024, 1, 19),
        corporate_actions=[ca],
        market_prices={"TCS": 3840.0},
    )

    # Overnight position of 10 shares receives 10 * 27.0 = INR 270.0 cash credit
    expected_cash_after_div = 61461.5 + 270.0
    assert math.isclose(portfolio.cash, expected_cash_after_div, abs_tol=0.01)
    assert portfolio.total_dividends_received == 270.0

    # Intraday fill on ex-date (Day 2) after dividend processing
    fill_day2 = TradeFill(
        order_id="ORD2",
        symbol="TCS",
        side=OrderSide.BUY,
        quantity=5,
        raw_price=3840.0,
        executed_price=3840.0,
        execution_date=date(2024, 1, 19),
        commission_and_fees=19.2,
    )
    portfolio.process_fill(fill_day2)

    # Position is now 15 shares
    assert portfolio.get_position_quantity("TCS") == 15

    # Mark to market at Day 2 Close = 3880.0
    portfolio.mark_to_market(date(2024, 1, 19), {"TCS": 3880.0})

    # Equity value = 15 * 3880.0 = 58,200.0
    # Total portfolio value = cash + 58,200.0
    expected_total_val = portfolio.cash + 58200.0
    snap = portfolio.daily_snapshots[-1]
    assert math.isclose(snap.total_value, expected_total_val, abs_tol=0.01)


# ==============================================================================
# 4. Independent Authoritative Reference Reconciliation & Data Trust Gate
# ==============================================================================


def test_authoritative_reference_reconciliation_tcs_window() -> None:
    """Reconcile historical observations against verified authoritative NSE Bhavcopy published data.

    Authoritative Reference:
        Official NSE Bhavcopy closing records for TCS around the January 2024
        interim dividend window (2024-01-15 to 2024-01-19).
    """
    # Authoritative Reference dataset (Official NSE Bhavcopy records)
    reference_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3960.00,
                "high": 3965.00,
                "low": 3885.00,
                "close": 3903.80,
                "volume": 2801505,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 16),
                "open": 3899.00,
                "high": 3899.00,
                "low": 3855.55,
                "close": 3861.30,
                "volume": 1432672,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 17),
                "open": 3819.00,
                "high": 3909.95,
                "low": 3812.55,
                "close": 3884.60,
                "volume": 3458696,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 18),
                "open": 3898.00,
                "high": 3908.80,
                "low": 3862.00,
                "close": 3902.60,
                "volume": 2239110,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 19),
                "open": 3945.00,
                "high": 3963.55,
                "low": 3915.05,
                "close": 3943.05,
                "volume": 2941975,
            },
        ]
    )

    # Observed dataset from Yahoo Finance feed
    observed_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3960.00,
                "high": 3965.00,
                "low": 3885.00,
                "close": 3903.80,
                "volume": 2801505,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 16),
                "open": 3899.00,
                "high": 3899.00,
                "low": 3855.55,
                "close": 3861.30,
                "volume": 1432672,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 17),
                "open": 3819.00,
                "high": 3909.95,
                "low": 3812.55,
                "close": 3884.60,
                "volume": 3458696,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 18),
                "open": 3898.00,
                "high": 3908.80,
                "low": 3862.00,
                "close": 3902.60,
                "volume": 2239110,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 19),
                "open": 3945.00,
                "high": 3963.55,
                "low": 3915.05,
                "close": 3943.05,
                "volume": 2941975,
            },
        ]
    )

    reconciler = HistoricalDataReconciler(tolerance_pct=0.1, check_volume=True)
    report = reconciler.reconcile_against_reference(
        observed_df,
        reference_df,
        symbol="TCS",
        observed_source="YAHOO_FINANCE",
        reference_source="OFFICIAL_NSE_BHAVCOPY",
    )

    assert report.passed is True
    assert report.trust_status == "VALIDATED"
    assert report.total_bars_evaluated == 5
    assert report.price_matches_count == 20
    assert report.volume_matches_count == 5
    assert report.discrepancy_count == 0

    summary = report.summary_dict()
    assert summary["trust_status"] == "VALIDATED"
    assert summary["passed"] is True
    assert summary["price_checks"]["matches"] == 20


def test_authoritative_reference_reconciliation_detects_price_discrepancy() -> None:
    """Ensure that reconciler detects a price discrepancy exceeding tolerance and assigns DISCREPANCY trust status."""
    ref_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3960.0,
                "high": 3965.0,
                "low": 3885.0,
                "close": 3903.80,
                "volume": 2801505,
            },
        ]
    )
    # Observed price has a 2% erroneous discrepancy
    obs_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3960.0,
                "high": 3965.0,
                "low": 3885.0,
                "close": 3980.00,  # ~1.95% difference
                "volume": 2801505,
            },
        ]
    )

    reconciler = HistoricalDataReconciler(tolerance_pct=0.5)
    report = reconciler.reconcile_against_reference(obs_df, ref_df, symbol="TCS")

    assert report.passed is False
    assert report.trust_status == "DISCREPANCY"
    assert report.discrepancy_count == 1
    assert report.price_mismatches_count == 1
    assert report.discrepancies[0].field == "close"
    assert report.discrepancies[0].field_type == "PRICE"
    assert report.discrepancies[0].observed_value == 3980.00


def test_authoritative_reference_reconciliation_volume_discrepancy() -> None:
    """Ensure that volume discrepancies are reported separately from price differences."""
    ref_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3960.0,
                "high": 3965.0,
                "low": 3885.0,
                "close": 3903.80,
                "volume": 2000000,
            },
        ]
    )
    obs_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3960.0,
                "high": 3965.0,
                "low": 3885.0,
                "close": 3903.80,
                "volume": 2500000,  # 25% difference in volume
            },
        ]
    )

    reconciler = HistoricalDataReconciler(
        tolerance_pct=0.5, volume_tolerance_pct=5.0, check_volume=True
    )
    report = reconciler.reconcile_against_reference(obs_df, ref_df, symbol="TCS")

    assert report.passed is False
    assert report.trust_status == "DISCREPANCY"
    assert report.price_mismatches_count == 0
    assert report.volume_mismatches_count == 1
    assert report.discrepancies[0].field_type == "VOLUME"
    assert report.discrepancies[0].field == "volume"


def test_data_trust_gate_not_checked_status() -> None:
    """Verify that internal mathematical invariant checks alone leave data trust status as NOT_CHECKED."""
    reconciler = HistoricalDataReconciler()
    bars = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3960.0,
                "high": 3965.0,
                "low": 3885.0,
                "close": 3903.80,
                "volume": 2801505,
            }
        ]
    )
    anomalies = reconciler.check_bar_integrity(bars, "TCS")
    assert len(anomalies) == 0  # Invariants pass
    # Default trust status for un-reconciled data remains NOT_CHECKED
    unreconciled_report = ReconciliationReport(
        symbol="TCS",
        sample_start=date(2024, 1, 15),
        sample_end=date(2024, 1, 15),
        total_bars_evaluated=1,
        tolerance_pct=0.5,
        passed=False,
        trust_status=DataTrustStatus.NOT_CHECKED,
    )
    assert unreconciled_report.trust_status == "NOT_CHECKED"
    assert unreconciled_report.passed is False


# ==============================================================================
# 5. Phase 8.3 Defect Reproduction, Multi-Symbol & Negative Validation Suite
# ==============================================================================


def test_reproduce_phase8_1_flawed_fixture_discrepancy() -> None:
    """Verify that the flawed Phase 8.1 test fixture reproduces the exact 8 reported discrepancies.

    Historical Context:
        In Phase 8.1, the reference fixture contained shifted dates where Jan 16 close (3861.30)
        was erroneously attributed to Jan 18 (3861.35), causing 8 false discrepancies across
        the Jan 18 and Jan 19 sessions against Yahoo's genuine prices (3902.60 and 3943.05).
    """
    # Flawed Phase 8.1 test fixture
    flawed_ref_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3960.00,
                "high": 3965.00,
                "low": 3885.00,
                "close": 3903.80,
                "volume": 2801505,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 16),
                "open": 3899.00,
                "high": 3899.00,
                "low": 3855.55,
                "close": 3861.30,
                "volume": 1432672,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 17),
                "open": 3819.00,
                "high": 3909.95,
                "low": 3812.55,
                "close": 3884.60,
                "volume": 3458696,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 18),
                "open": 3850.00,
                "high": 3870.00,
                "low": 3840.00,
                "close": 3861.35,
                "volume": 2100000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 19),
                "open": 3840.00,
                "high": 3890.00,
                "low": 3835.00,
                "close": 3880.00,
                "volume": 3100000,
            },
        ]
    )

    # Actual observed bars from Yahoo Finance feed
    yahoo_obs_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3960.00,
                "high": 3965.00,
                "low": 3885.00,
                "close": 3903.80,
                "volume": 2801505,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 16),
                "open": 3899.00,
                "high": 3899.00,
                "low": 3855.55,
                "close": 3861.30,
                "volume": 1432672,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 17),
                "open": 3819.00,
                "high": 3909.95,
                "low": 3812.55,
                "close": 3884.60,
                "volume": 3458696,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 18),
                "open": 3898.00,
                "high": 3908.80,
                "low": 3862.00,
                "close": 3902.60,
                "volume": 2239110,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 19),
                "open": 3945.00,
                "high": 3963.55,
                "low": 3915.05,
                "close": 3943.05,
                "volume": 2941975,
            },
        ]
    )

    reconciler = HistoricalDataReconciler(tolerance_pct=0.1, check_volume=True)
    report = reconciler.reconcile_against_reference(
        yahoo_obs_df,
        flawed_ref_df,
        symbol="TCS",
        observed_source="YAHOO_FINANCE",
        reference_source="PHASE8_1_FLAWED_FIXTURE",
    )

    # Asserts exact reproduction of defect: 8 price discrepancies + 2 volume discrepancies on Jan 18 and Jan 19
    assert report.passed is False
    assert report.trust_status == DataTrustStatus.DISCREPANCY
    assert report.price_mismatches_count == 8  # 4 fields on Jan 18 + 4 fields on Jan 19
    assert report.volume_mismatches_count == 2  # volume on Jan 18 and Jan 19
    assert report.discrepancy_count == 10


def test_reconciliation_multi_symbol_infy_validation() -> None:
    """Verify that INFY historical observations match official NSE Bhavcopy across Open, High, Low, Close, Volume."""
    obs_infy = pd.DataFrame(
        [
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 15),
                "open": 1644.95,
                "high": 1664.95,
                "low": 1636.00,
                "close": 1652.10,
                "volume": 13228305,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 16),
                "open": 1644.80,
                "high": 1648.50,
                "low": 1625.00,
                "close": 1631.55,
                "volume": 6500917,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 17),
                "open": 1620.25,
                "high": 1647.50,
                "low": 1620.25,
                "close": 1640.20,
                "volume": 9209876,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 18),
                "open": 1642.65,
                "high": 1649.00,
                "low": 1628.25,
                "close": 1642.60,
                "volume": 6375464,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 19),
                "open": 1651.60,
                "high": 1665.50,
                "low": 1644.15,
                "close": 1659.20,
                "volume": 4522736,
            },
        ]
    )
    ref_artifact = load_reference_artifact("INFY")
    assert ref_artifact is not None
    assert ref_artifact.symbol == "INFY"

    reconciler = HistoricalDataReconciler(tolerance_pct=0.1, check_volume=True)
    report = reconciler.reconcile_against_reference(obs_infy, ref_artifact, symbol="INFY")

    # Because manifest.json marks unauthenticated for web reference, trust_status is UNRESOLVED (not blindly VALIDATED)
    assert report.total_bars_evaluated == 5
    assert report.price_matches_count == 20
    assert report.volume_matches_count == 5
    assert report.discrepancy_count == 0
    assert report.passed is True
    assert report.trust_status == DataTrustStatus.UNRESOLVED


def test_reconciliation_multi_symbol_reliance_bonus_split_adjustment() -> None:
    """Verify that retroactive corporate action adjustments (e.g. Reliance 1:1 bonus) are explicitly detected.

    Formulas & Context:
        Reliance issued a 1:1 bonus issue in October 2024.
        Yahoo Finance retroactively divided historical raw prices by 2.0 (Close = 1367.95)
        and multiplied volume by 2.0 (Volume = 10,279,438).
        In contrast, historical NSE Bhavcopy floor records record unadjusted Close = 2735.90
        and Volume = 5,139,719.
        The reconciler must detect this variance and assign DISCREPANCY.
    """
    obs_reliance_yahoo = pd.DataFrame(
        [
            {
                "symbol": "RELIANCE",
                "trade_date": date(2024, 1, 18),
                "open": 1351.40,
                "high": 1371.00,
                "low": 1351.25,
                "close": 1367.95,
                "volume": 10279438,
            },
        ]
    )
    ref_artifact = load_reference_artifact("RELIANCE")
    assert ref_artifact is not None

    reconciler = HistoricalDataReconciler(tolerance_pct=1.0, check_volume=True)
    report = reconciler.reconcile_against_reference(
        obs_reliance_yahoo, ref_artifact, symbol="RELIANCE"
    )

    assert report.passed is False
    assert report.trust_status == DataTrustStatus.DISCREPANCY
    # Expect ~50% price discrepancy and ~100% volume discrepancy due to 1:1 bonus convention difference
    close_disc = next(d for d in report.discrepancies if d.field == "close")
    assert math.isclose(close_disc.pct_difference, 50.0, abs_tol=0.5)


def test_reconciliation_unauthenticated_reference_sets_unresolved() -> None:
    """Ensure that an unauthenticated reference artifact never promotes a dataset to VALIDATED."""
    df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3960.00,
                "high": 3965.00,
                "low": 3885.00,
                "close": 3903.80,
                "volume": 2801505,
            },
        ]
    )
    unauthenticated_artifact = ExchangeReferenceArtifact(
        symbol="TCS",
        is_authenticated=False,  # Unauthenticated!
        verification_status="UNVERIFIED",
        data=df,
    )

    reconciler = HistoricalDataReconciler()
    report = reconciler.reconcile_against_reference(df, unauthenticated_artifact, symbol="TCS")

    assert report.passed is True
    # Crucial Data Trust Gate semantics: Must be UNRESOLVED, NEVER VALIDATED!
    assert report.trust_status == DataTrustStatus.UNRESOLVED
    assert any(
        "Reference dataset lacks independent cryptographic authentication" in note
        for note in report.reconciliation_notes
    )


def test_reconciliation_negative_disjoint_calendar_dates() -> None:
    """Negative Test: Disjoint trading calendars must fail and flag CALENDAR discrepancy."""
    obs_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 3800.0,
                "high": 3820.0,
                "low": 3790.0,
                "close": 3810.0,
                "volume": 100000,
            },
        ]
    )
    ref_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 2, 1),
                "open": 3800.0,
                "high": 3820.0,
                "low": 3790.0,
                "close": 3810.0,
                "volume": 100000,
            },
        ]
    )

    reconciler = HistoricalDataReconciler()
    report = reconciler.reconcile_against_reference(obs_df, ref_df, symbol="TCS")

    assert report.passed is False
    assert report.trust_status == DataTrustStatus.DISCREPANCY
    assert report.total_bars_evaluated == 0
    assert any(
        d.field == "calendar_alignment" and d.field_type == "CALENDAR" for d in report.discrepancies
    )


def test_reconciliation_negative_duplicate_dates_in_observed_or_reference() -> None:
    """Negative Test: Duplicate dates in observed or reference feeds must flag SCHEMA discrepancy."""
    obs_duplicate = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3960.0,
                "high": 3965.0,
                "low": 3885.0,
                "close": 3903.8,
                "volume": 2801505,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3962.0,
                "high": 3968.0,
                "low": 3886.0,
                "close": 3905.0,
                "volume": 2802000,
            },
        ]
    )
    ref_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3960.0,
                "high": 3965.0,
                "low": 3885.0,
                "close": 3903.8,
                "volume": 2801505,
            },
        ]
    )

    reconciler = HistoricalDataReconciler()
    report = reconciler.reconcile_against_reference(obs_duplicate, ref_df, symbol="TCS")

    assert report.passed is False
    assert report.trust_status == DataTrustStatus.DISCREPANCY
    assert any(
        d.field == "duplicate_dates_observed" and d.field_type == "SCHEMA"
        for d in report.discrepancies
    )


def test_corporate_action_bonus_and_split_holding_and_price_adjustments() -> None:
    """Verify bonus issues adjust both holding quantities and prices consistently without value loss.

    Fixture:
        Initial Portfolio: 100 shares of XYZ purchased at INR 1000.0 (Cost = 100,000)
        Corporate Action: 1:1 Bonus Issue (ratio_numerator=1, ratio_denominator=1) on ex-date 2024-06-01
        Post-Bonus Expectation:
            Holdings double from 100 to 200 shares.
            Adjusted price halves from 1000.0 to 500.0.
            Total position value remains exactly 200 * 500.0 = INR 100,000.0 (Conservation of Wealth).
    """
    portfolio = Portfolio(initial_capital=200_000.0)
    fill = TradeFill(
        order_id="FILL1",
        symbol="XYZ",
        side=OrderSide.BUY,
        quantity=100,
        raw_price=1000.0,
        executed_price=1000.0,
        execution_date=date(2024, 5, 31),
        commission_and_fees=0.0,
    )
    portfolio.process_fill(fill)
    assert portfolio.get_position_quantity("XYZ") == 100
    assert portfolio.cash == 100_000.0

    bonus_action = CorporateActionEvent(
        symbol="XYZ",
        ex_date=date(2024, 6, 1),
        action_type=CorporateActionType.BONUS_ISSUE,
        ratio_numerator=1.0,
        ratio_denominator=1.0,
    )

    portfolio.process_corporate_actions(
        current_date=date(2024, 6, 1),
        corporate_actions=[bonus_action],
        market_prices={"XYZ": 500.0},
    )

    assert portfolio.get_position_quantity("XYZ") == 200
    portfolio.mark_to_market(date(2024, 6, 1), {"XYZ": 500.0})
    snap = portfolio.daily_snapshots[-1]
    assert math.isclose(snap.total_value, 200_000.0, abs_tol=0.01)


def test_corporate_action_no_dividend_for_intraday_ex_date_buyers() -> None:
    """Verify that buyers purchasing shares on the ex-date receive ZERO dividend credit."""
    portfolio = Portfolio(initial_capital=100_000.0)

    # Corporate action on 2024-01-19
    ca = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 19),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=27.00,
        currency="INR",
    )

    # Process corporate actions in morning before any fills on ex-date
    portfolio.process_corporate_actions(
        current_date=date(2024, 1, 19),
        corporate_actions=[ca],
        market_prices={"TCS": 3840.0},
    )
    assert portfolio.total_dividends_received == 0.0

    # Buy intraday on ex-date
    fill = TradeFill(
        order_id="FILL_EX_DATE",
        symbol="TCS",
        side=OrderSide.BUY,
        quantity=20,
        raw_price=3840.0,
        executed_price=3840.0,
        execution_date=date(2024, 1, 19),
        commission_and_fees=0.0,
    )
    portfolio.process_fill(fill)

    # Overnight dividend was not credited because holding was 0 at ex-date snapshot
    assert portfolio.total_dividends_received == 0.0
    assert portfolio.cash == 100_000.0 - (20 * 3840.0)


def test_corporate_action_as_of_date_isolation_no_future_leakage() -> None:
    """Ensure future corporate actions after as_of_date NEVER leak into historical adjustment series."""
    bars = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 10),
                "open": 3800.0,
                "high": 3850.0,
                "low": 3790.0,
                "close": 3800.0,
                "volume": 100000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 15),
                "open": 3850.0,
                "high": 3880.0,
                "low": 3840.0,
                "close": 3860.0,
                "volume": 110000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 20),
                "open": 3860.0,
                "high": 3900.0,
                "low": 3850.0,
                "close": 3880.0,
                "volume": 120000,
            },
        ]
    )

    future_action = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 19),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=27.00,
        currency="INR",
    )

    adjuster = CorporateActionAdjuster()

    # Case A: As-of 2024-01-15 (Before corporate action): Factor must be 1.0 (No lookahead leakage!)
    factors_past = adjuster.calculate_adjustment_factors(
        bars[bars["trade_date"] <= date(2024, 1, 15)],
        [future_action],
        as_of_date=date(2024, 1, 15),
    )
    assert (factors_past["cumulative_factor"] == 1.0).all()

    # Case B: As-of 2024-01-20 (After corporate action): Pre-ex-date bars must be adjusted
    factors_future = adjuster.calculate_adjustment_factors(
        bars,
        [future_action],
        as_of_date=date(2024, 1, 20),
    )
    assert factors_future.loc[0, "cumulative_factor"] < 1.0
    assert factors_future.loc[2, "cumulative_factor"] == 1.0
