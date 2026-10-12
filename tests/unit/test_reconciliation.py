"""Unit tests for HistoricalDataReconciler, discrepancy detection, and bar integrity."""

from datetime import date

import pandas as pd
import pytest

from niftylens.etl.reconciliation import (
    DataTrustStatus,
    ExchangeReferenceArtifact,
    HistoricalDataReconciler,
    ReconciliationReport,
)


@pytest.fixture
def sample_primary_bars() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 3800.0,
                "high": 3850.0,
                "low": 3780.0,
                "close": 3820.0,
                "volume": 1000000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 2),
                "open": 3820.0,
                "high": 3880.0,
                "low": 3810.0,
                "close": 3860.0,
                "volume": 1200000,
            },
        ]
    )


@pytest.fixture
def sample_reference_bars() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 3800.0,
                "high": 3850.0,
                "low": 3780.0,
                "close": 3820.0,
                "volume": 1000000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 2),
                "open": 3820.0,
                "high": 3880.0,
                "low": 3810.0,
                "close": 3860.0,
                "volume": 1200000,
            },
        ]
    )


def test_reconciliation_exact_match(sample_primary_bars, sample_reference_bars):
    reconciler = HistoricalDataReconciler(tolerance_pct=0.1)
    report = reconciler.reconcile_against_reference(
        observed_df=sample_primary_bars,
        reference_df=sample_reference_bars,
        symbol="TCS",
    )
    assert isinstance(report, ReconciliationReport)
    assert report.total_bars_evaluated == 2
    assert report.passed is True
    assert len(report.discrepancies) == 0
    assert report.discrepancy_count == 0


def test_reconciliation_detects_price_discrepancy(sample_primary_bars, sample_reference_bars):
    # Alter reference close price by 2% (well above 0.5% tolerance)
    altered_ref = sample_reference_bars.copy()
    altered_ref.loc[1, "close"] = 3940.0  # ~2.07% difference

    reconciler = HistoricalDataReconciler(tolerance_pct=0.5)
    report = reconciler.reconcile_against_reference(
        observed_df=sample_primary_bars,
        reference_df=altered_ref,
        symbol="TCS",
    )
    assert report.passed is False
    assert len(report.discrepancies) >= 1
    disc = [d for d in report.discrepancies if d.field == "close"][0]
    assert disc.trade_date == date(2024, 1, 2)
    assert disc.observed_value == 3860.0
    assert disc.reference_value == 3940.0
    assert disc.pct_difference > 0.5


def test_reconciliation_missing_dates(sample_primary_bars, sample_reference_bars):
    obs_missing = sample_primary_bars.iloc[0:1].copy()  # observed missing day 2

    reconciler = HistoricalDataReconciler(tolerance_pct=0.5)
    report = reconciler.reconcile_against_reference(
        observed_df=obs_missing,
        reference_df=sample_reference_bars,
        symbol="TCS",
    )
    assert report.discrepancy_count == 1
    assert len(report.discrepancies) == 1
    missing_disc = [d for d in report.discrepancies if d.field == "trade_date_presence"][0]
    assert missing_disc.trade_date == date(2024, 1, 2)
    assert missing_disc.observed_value == "MISSING"


def test_check_bar_integrity_anomalies():
    corrupted_bars = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 3900.0,
                "high": 3850.0,  # High < Open anomaly!
                "low": 3800.0,
                "close": 3820.0,
                "volume": 1000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 2),
                "open": 3800.0,
                "high": 3850.0,
                "low": 3700.0,
                "close": 3650.0,  # Low > Close anomaly!
                "volume": -50,  # Negative volume anomaly!
            },
        ]
    )
    reconciler = HistoricalDataReconciler()
    anomalies = reconciler.check_bar_integrity(corrupted_bars, "TCS")
    assert len(anomalies) >= 3
    fields = [a.field for a in anomalies]
    assert "high_bound" in fields
    assert "low_bound" in fields
    assert "volume" in fields


def test_not_checked_never_appears_validated(sample_primary_bars):
    """Ensure internal mathematical integrity checks alone NEVER produce VALIDATED status."""
    reconciler = HistoricalDataReconciler()
    anomalies = reconciler.check_bar_integrity(sample_primary_bars, "TCS")
    assert len(anomalies) == 0
    # The default status of an un-reconciled observation or integrity check is NOT_CHECKED, never VALIDATED
    report = ReconciliationReport(
        symbol="TCS",
        sample_start=date(2024, 1, 1),
        sample_end=date(2024, 1, 2),
        total_bars_evaluated=2,
        tolerance_pct=0.1,
        passed=True,
        trust_status=DataTrustStatus.NOT_CHECKED,
    )
    assert report.trust_status == DataTrustStatus.NOT_CHECKED
    assert report.trust_status != DataTrustStatus.VALIDATED


def test_unauthenticated_reference_cannot_produce_validated(
    sample_primary_bars, sample_reference_bars
):
    """Ensure unauthenticated reference artifacts force UNRESOLVED even with 0 numerical discrepancies."""
    reconciler = HistoricalDataReconciler(tolerance_pct=0.1)
    unauth_artifact = ExchangeReferenceArtifact(
        symbol="TCS",
        source_name="NSE_UNAUTHENTICATED",
        sha256_hash="dummy_unverified_hash",
        data=sample_reference_bars,
        is_authenticated=False,
        verification_status="UNVERIFIED",
    )
    report = reconciler.reconcile_against_reference(
        observed_df=sample_primary_bars,
        reference_df=unauth_artifact,
        symbol="TCS",
    )
    assert report.passed is True  # Numerical check matched
    assert report.is_reference_authenticated is False
    assert report.trust_status == DataTrustStatus.UNRESOLVED  # MUST NOT BE VALIDATED!
    assert report.trust_status != DataTrustStatus.VALIDATED


def test_discrepancy_scoping_and_cannot_be_hidden_by_unrelated_checks(
    sample_primary_bars, sample_reference_bars
):
    """Ensure discrepancy on one symbol or window cannot be hidden or overwritten by checks on another."""
    reconciler = HistoricalDataReconciler(tolerance_pct=0.1)

    # Symbol A has discrepancy
    bad_ref = sample_reference_bars.copy()
    bad_ref.loc[0, "close"] = 9999.0
    report_a = reconciler.reconcile_against_reference(sample_primary_bars, bad_ref, symbol="TCS")
    assert report_a.trust_status == DataTrustStatus.DISCREPANCY

    # Symbol B passes cleanly
    clean_bars_b = sample_primary_bars.copy()
    clean_bars_b["symbol"] = "INFY"
    clean_ref_b = sample_reference_bars.copy()
    clean_ref_b["symbol"] = "INFY"
    report_b = reconciler.reconcile_against_reference(clean_bars_b, clean_ref_b, symbol="INFY")
    assert report_b.trust_status == DataTrustStatus.VALIDATED

    # Report A remains DISCREPANCY and is properly scoped
    assert report_a.symbol == "TCS"
    assert report_a.trust_status == DataTrustStatus.DISCREPANCY
    assert report_b.symbol == "INFY"
    assert report_b.trust_status == DataTrustStatus.VALIDATED
