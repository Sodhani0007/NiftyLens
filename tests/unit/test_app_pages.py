"""Automated integration tests for Streamlit pages and UI navigation using AppTest."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

from niftylens.app.components.metrics_cards import (
    format_currency,
    format_number,
    format_pct,
)

MAIN_APP_PATH = str(
    Path(__file__).resolve().parent.parent.parent / "src" / "niftylens" / "app" / "main.py"
)


def test_app_main_overview_page_loads_cleanly():
    """Ensure the default overview page renders with no exceptions."""
    at = AppTest.from_file(MAIN_APP_PATH, default_timeout=30)
    at.run()
    assert len(at.exception) == 0
    assert "NiftyLens" in at.title[0].value


def test_app_navigate_all_six_pages():
    """Verify clean navigation across all 6 required dashboard pages."""
    page_options = [
        "Overview",
        "Market Explorer",
        "Stock Screener",
        "Backtesting Lab",
        "Performance Analysis",
        "Trade & Portfolio Ledger",
    ]

    for page_name in page_options:
        at = AppTest.from_file(MAIN_APP_PATH, default_timeout=30)
        at.run()
        at.sidebar.radio[0].set_value(page_name).run()
        assert len(at.exception) == 0, (
            f"Page '{page_name}' threw exceptions: {[e.message for e in at.exception]}"
        )


def test_app_market_explorer_page_interactions():
    """Verify Market Explorer renders charts and disclaimers without exception."""
    at = AppTest.from_file(MAIN_APP_PATH, default_timeout=30)
    at.run()
    at.sidebar.radio[0].set_value("Market Explorer").run()
    assert len(at.exception) == 0


def test_app_stock_screener_page_interactions():
    """Verify Stock Screener page renders without exception."""
    at = AppTest.from_file(MAIN_APP_PATH, default_timeout=30)
    at.run()
    at.sidebar.radio[0].set_value("Stock Screener").run()
    assert len(at.exception) == 0


def test_app_backtest_lab_and_results_flow():
    """Verify Backtest Lab, Performance, and Ledger pages render without exception."""
    at = AppTest.from_file(MAIN_APP_PATH, default_timeout=30)
    at.run()
    at.sidebar.radio[0].set_value("Backtesting Lab").run()
    assert len(at.exception) == 0

    at.sidebar.radio[0].set_value("Performance Analysis").run()
    assert len(at.exception) == 0

    at.sidebar.radio[0].set_value("Trade & Portfolio Ledger").run()
    assert len(at.exception) == 0


def test_app_disclaimers_and_metric_cards_helpers():
    """Directly exercise formatting and edge cases."""
    # Test formatters with valid and invalid values
    assert format_pct(0.155) == "15.50%"
    assert format_pct(None) == "N/A"
    assert format_pct(float("nan")) == "N/A"

    assert "100,000" in format_currency(100000.0)
    assert format_currency(None) == "N/A"
    assert format_currency(float("nan")) == "N/A"

    assert format_number(1.234, precision=2) == "1.23"
    assert format_number(None) == "N/A"
    assert format_number(float("nan")) == "N/A"
