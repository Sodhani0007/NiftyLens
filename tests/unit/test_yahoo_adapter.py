"""Unit tests for YahooFinanceAdapter, HistoricalDataReconciler, and PointInTimeUniverseManager."""

from datetime import date
from unittest.mock import MagicMock

import pandas as pd
import pytest
import requests

from niftylens.adapters.yahoo import YahooFinanceAdapter
from niftylens.common.exceptions import (
    ProviderConnectionError,
    ProviderDataNotFoundError,
    ProviderRateLimitError,
)
from niftylens.common.types import CorporateActionType, IngestionStatus
from niftylens.etl.reconciliation import HistoricalDataReconciler
from niftylens.screening.constituents import (
    ConstituentMembershipRecord,
    PointInTimeUniverseManager,
    UniverseType,
)


def test_yahoo_adapter_symbol_mapping():
    """Verify Indian ticker symbols and benchmarks are correctly mapped to Yahoo conventions."""
    adapter = YahooFinanceAdapter()
    assert adapter.map_symbol_to_ticker("TCS") == "TCS.NS"
    assert adapter.map_symbol_to_ticker("reliance") == "RELIANCE.NS"
    assert adapter.map_symbol_to_ticker("^NSEI") == "^NSEI"
    assert adapter.map_symbol_to_ticker("INFY.NS") == "INFY.NS"
    assert adapter.map_symbol_to_ticker("SBIN.BO") == "SBIN.BO"


def test_yahoo_adapter_successful_fetch_with_events():
    """Verify YahooFinanceAdapter parses quotes, timestamps, and corporate actions into canonical schema."""
    mock_session = MagicMock(spec=requests.Session)
    mock_response = MagicMock(spec=requests.Response)
    mock_response.status_code = 200

    # Mock Yahoo Finance v8 chart JSON
    mock_payload = {
        "chart": {
            "result": [
                {
                    "meta": {
                        "currency": "INR",
                        "symbol": "TCS.NS",
                        "exchangeName": "NSI",
                        "timezone": "IST",
                    },
                    "timestamp": [1705290600, 1705377000],  # 2024-01-15, 2024-01-16
                    "indicators": {
                        "quote": [
                            {
                                "open": [3800.0, 3820.0],
                                "high": [3850.0, 3860.0],
                                "low": [3780.0, 3800.0],
                                "close": [3830.0, 3840.0],
                                "volume": [1200000, 1500000],
                            }
                        ]
                    },
                    "events": {
                        "dividends": {
                            "1705290600": {
                                "amount": 27.0,
                                "date": 1705290600,
                            }
                        },
                        "splits": {
                            "1705377000": {
                                "numerator": 2.0,
                                "denominator": 1.0,
                                "date": 1705377000,
                            }
                        },
                    },
                }
            ],
            "error": None,
        }
    }
    mock_response.json.return_value = mock_payload
    mock_session.get.return_value = mock_response

    adapter = YahooFinanceAdapter(session=mock_session)
    result = adapter.fetch_daily_bars(
        symbol="TCS",
        start_date=date(2024, 1, 1),
        end_date=date(2024, 1, 31),
    )

    assert result.status == IngestionStatus.SUCCESS
    assert result.symbol == "TCS"
    assert result.provider == "YAHOO_FINANCE"
    assert result.is_synthetic is False
    assert result.record_count == 2
    assert "open" in result.data.columns
    assert "close" in result.data.columns

    # Verify corporate actions extraction
    cas = result.metadata.get("corporate_actions", [])
    assert len(cas) == 2
    div_action = next(a for a in cas if a.action_type == CorporateActionType.CASH_DIVIDEND)
    split_action = next(a for a in cas if a.action_type == CorporateActionType.STOCK_SPLIT)
    assert div_action.dividend_amount == 27.0
    assert split_action.ratio_numerator == 2.0
    assert split_action.ratio_denominator == 1.0


def test_yahoo_adapter_empty_result():
    """Verify YahooFinanceAdapter returns EMPTY status when 0 observations exist."""
    mock_session = MagicMock(spec=requests.Session)
    mock_response = MagicMock(spec=requests.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {"chart": {"result": None, "error": None}}
    mock_session.get.return_value = mock_response

    adapter = YahooFinanceAdapter(session=mock_session)
    result = adapter.fetch_daily_bars(
        symbol="TCS",
        start_date=date(2024, 1, 1),
        end_date=date(2024, 1, 31),
    )
    assert result.status == IngestionStatus.EMPTY
    assert result.record_count == 0
    assert result.data.empty


def test_yahoo_adapter_error_handling():
    """Verify YahooFinanceAdapter raises structured domain exceptions on HTTP errors."""
    mock_session = MagicMock(spec=requests.Session)

    # 1. Rate Limit 429
    res_429 = MagicMock(status_code=429)
    mock_session.get.return_value = res_429
    adapter = YahooFinanceAdapter(session=mock_session)
    with pytest.raises(ProviderRateLimitError):
        adapter.fetch_daily_bars("TCS", date(2024, 1, 1), date(2024, 1, 31))

    # 2. Not Found 404
    res_404 = MagicMock(status_code=404)
    mock_session.get.return_value = res_404
    with pytest.raises(ProviderDataNotFoundError):
        adapter.fetch_daily_bars("INVALID_SYM", date(2024, 1, 1), date(2024, 1, 31))

    # 3. Connection Error
    mock_session.get.side_effect = requests.exceptions.ConnectionError("Network down")
    with pytest.raises(ProviderConnectionError):
        adapter.fetch_daily_bars("TCS", date(2024, 1, 1), date(2024, 1, 31))


def test_historical_data_reconciler_bar_integrity():
    """Verify reconciler detects bar invariant anomalies (high < low, negative prices)."""
    reconciler = HistoricalDataReconciler(tolerance_pct=0.5)

    clean_df = pd.DataFrame(
        {
            "trade_date": [date(2025, 1, 1)],
            "open": [100.0],
            "high": [105.0],
            "low": [98.0],
            "close": [102.0],
            "volume": [1000],
        }
    )
    assert len(reconciler.check_bar_integrity(clean_df, "TEST")) == 0

    corrupted_df = pd.DataFrame(
        {
            "trade_date": [date(2025, 1, 1)],
            "open": [100.0],
            "high": [95.0],  # Invalid: high < open
            "low": [90.0],
            "close": [92.0],
            "volume": [-50],  # Invalid: negative volume
        }
    )
    anomalies = reconciler.check_bar_integrity(corrupted_df, "TEST")
    assert len(anomalies) >= 2


def test_historical_data_reconciler_reference_comparison():
    """Verify reconciler compares observed values against authoritative reference."""
    reconciler = HistoricalDataReconciler(tolerance_pct=1.0)
    dates = [date(2025, 1, 1), date(2025, 1, 2)]

    obs_df = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [100.0, 105.0],
            "high": [105.0, 110.0],
            "low": [95.0, 100.0],
            "close": [102.0, 108.0],
        }
    )
    ref_df = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [100.0, 105.0],
            "high": [105.0, 110.0],
            "low": [95.0, 100.0],
            "close": [102.0, 115.0],  # 115 vs 108 is > 1% mismatch
        }
    )

    report = reconciler.reconcile_against_reference(obs_df, ref_df, "TEST")
    assert report.total_bars_evaluated == 2
    assert report.discrepancy_count == 1
    assert report.discrepancies[0].field == "close"


def test_point_in_time_universe_manager():
    """Verify PointInTimeUniverseManager respects historical tenure and survivorship bias flags."""
    manager = PointInTimeUniverseManager()
    manager.add_membership_record(
        ConstituentMembershipRecord(
            index_symbol="NIFTY_50",
            symbol="TCS",
            effective_from=date(2004, 8, 25),
        )
    )
    manager.add_membership_record(
        ConstituentMembershipRecord(
            index_symbol="NIFTY_50",
            symbol="OLD_CORP",
            effective_from=date(2010, 1, 1),
            effective_to=date(2018, 12, 31),
        )
    )

    # In 2015, both were active
    c_2015 = manager.get_constituents("NIFTY_50", as_of_date=date(2015, 6, 1))
    assert "TCS" in c_2015
    assert "OLD_CORP" in c_2015

    # In 2025, OLD_CORP is dropped
    c_2025 = manager.get_constituents("NIFTY_50", as_of_date=date(2025, 1, 1))
    assert "TCS" in c_2025
    assert "OLD_CORP" not in c_2025

    # Survivorship bias warnings
    warning = manager.get_survivorship_bias_warning(UniverseType.STATIC_FIXED_UNIVERSE)
    assert "SURVIVORSHIP BIAS WARNING" in warning
