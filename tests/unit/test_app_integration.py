"""Unit and integration tests for Phase 7 Streamlit research dashboard."""

from datetime import date, timedelta
from unittest.mock import patch

import pandas as pd
import pytest

from niftylens.app.components.charts import (
    plot_drawdown_underwater,
    plot_equity_curve_and_benchmark,
    plot_macd_oscillator,
    plot_ohlcv_with_indicators,
    plot_rsi_oscillator,
)
from niftylens.app.components.metrics_cards import (
    format_currency,
    format_number,
    format_pct,
)
from niftylens.app.state import (
    get_available_symbols,
    get_database_status,
    init_session_state,
    load_market_data_for_universe,
)
from niftylens.backtesting.config import BacktestConfig, ExecutionConvention
from niftylens.backtesting.costs import TransactionCostModel
from niftylens.backtesting.engine import BacktestEngine
from niftylens.backtesting.reporting import BacktestResult
from niftylens.backtesting.strategy import BuyAndHoldStrategy
from niftylens.screening.engine import ScreenerConfiguration, StockScreener
from niftylens.screening.filters import PriceAboveSmaRule
from niftylens.screening.models import CombinationMode
from niftylens.screening.ranking import RankingConfiguration
from niftylens.screening.universe import InstrumentUniverse


def test_format_helpers_safe_na():
    """Verify formatting helpers return 'N/A' for None rather than misleading zeros."""
    assert format_pct(None) == "N/A"
    assert format_currency(None) == "N/A"
    assert format_number(None) == "N/A"

    assert format_pct(0.1234) == "12.34%"
    assert format_currency(1234.50) == "₹1,234.50"
    assert format_number(1.856) == "1.86"


def test_session_state_initialization():
    """Verify session state initializes required keys safely."""
    dummy_session = {}
    with patch("streamlit.session_state", dummy_session):
        init_session_state()
        assert "backtest_result" in dummy_session
        assert "screener_report" in dummy_session
        assert "is_synthetic_mode" in dummy_session
        assert dummy_session["backtest_result"] is None


def test_get_database_status():
    """Verify database status probe returns structured schema metadata."""
    stat = get_database_status()
    assert "connected" in stat
    assert "total_bars" in stat
    assert "symbols" in stat
    assert isinstance(stat["symbols"], list)


def test_get_available_symbols():
    """Verify available symbols list contains supported instruments."""
    syms = get_available_symbols()
    assert len(syms) > 0
    assert "TCS" in syms or "RELIANCE" in syms or "ALPHA_TECH" in syms


def test_load_market_data_for_universe():
    """Verify market data loading returns sorted canonical DataFrames with adjusted series."""
    symbols = ["TCS", "INFY"]
    today = date.today()
    start_d = today - timedelta(days=30)

    data_map, ca_map = load_market_data_for_universe(
        symbols=symbols,
        start_date=start_d,
        end_date=today,
        fallback_to_synthetic=True,
    )

    assert "TCS" in data_map
    assert "INFY" in data_map

    df_tcs = data_map["TCS"]
    assert not df_tcs.empty
    assert "trade_date" in df_tcs.columns
    assert "open" in df_tcs.columns
    assert "close" in df_tcs.columns
    assert "adj_close" in df_tcs.columns

    # Check chronological ordering
    dates = df_tcs["trade_date"].tolist()
    assert dates == sorted(dates)


def test_chart_components_produce_valid_plotly_figures():
    """Verify Plotly chart builders generate valid figure objects without errors."""
    dates = [date(2025, 1, i) for i in range(1, 10)]
    df = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [100.0 + i for i in range(9)],
            "high": [105.0 + i for i in range(9)],
            "low": [95.0 + i for i in range(9)],
            "close": [102.0 + i for i in range(9)],
            "volume": [10_000] * 9,
            "adj_close": [102.0 + i for i in range(9)],
        }
    )

    # 1. Main Candlestick chart
    fig_ohlc = plot_ohlcv_with_indicators(df, symbol="TEST_SYM")
    assert fig_ohlc is not None
    assert len(fig_ohlc.data) >= 2  # Candlestick + Volume

    # 2. RSI oscillator chart
    rsi_series = pd.Series([50.0] * 9)
    fig_rsi = plot_rsi_oscillator(rsi_series, dates)
    assert fig_rsi is not None

    # 3. MACD oscillator chart
    macd_df = pd.DataFrame(
        {
            "macd_line": [1.0] * 9,
            "signal_line": [0.8] * 9,
            "histogram": [0.2] * 9,
        }
    )
    fig_macd = plot_macd_oscillator(macd_df, dates)
    assert fig_macd is not None

    # 4. Equity and Drawdown charts
    equity_df = pd.DataFrame(
        {
            "trade_date": dates,
            "cash": [10_000.0] * 9,
            "total_value": [100_000.0 + (i * 1000.0) for i in range(9)],
        }
    )
    fig_eq = plot_equity_curve_and_benchmark(equity_df)
    assert fig_eq is not None

    fig_dd = plot_drawdown_underwater(equity_df)
    assert fig_dd is not None


def test_screener_service_integration():
    """Verify screener page integration uses StockScreener and returns ScreeningReport."""
    dates = [date(2025, 1, i) for i in range(1, 30)]
    df_a = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [100.0 + i for i in range(len(dates))],
            "high": [105.0 + i for i in range(len(dates))],
            "low": [95.0 + i for i in range(len(dates))],
            "close": [102.0 + (i * 2) for i in range(len(dates))],
            "volume": [50_000] * len(dates),
            "adj_close": [102.0 + (i * 2) for i in range(len(dates))],
        }
    )
    universe = InstrumentUniverse.from_dataframe_dict({"SYM_A": df_a})

    screener_cfg = ScreenerConfiguration(
        rules=[PriceAboveSmaRule(window=10)],
        combination_mode=CombinationMode.AND,
        ranking_config=RankingConfiguration(weights={"momentum_score": 1.0}),
    )
    screener = StockScreener(screener_cfg)
    report = screener.screen_universe(universe=universe, as_of_date=dates[-1])

    assert report.total_evaluated == 1
    assert report.included_count == 1
    assert report.candidates[0].symbol == "SYM_A"
    assert report.candidates[0].rank == 1


def test_backtest_lab_service_integration():
    """Verify backtesting lab integration runs BacktestEngine and produces reconciled BacktestResult."""
    dates = [date(2025, 1, i) for i in range(1, 10)]
    df_tcs = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [3500.0 + i * 10 for i in range(9)],
            "high": [3550.0 + i * 10 for i in range(9)],
            "low": [3480.0 + i * 10 for i in range(9)],
            "close": [3520.0 + i * 10 for i in range(9)],
            "volume": [100_000] * 9,
            "adj_close": [3520.0 + i * 10 for i in range(9)],
        }
    )
    market_data = {"TCS": df_tcs}

    cfg = BacktestConfig(
        initial_capital=500_000.0,
        execution_convention=ExecutionConvention.NEXT_OPEN,
    )
    cost_model = TransactionCostModel.zero_cost()
    strategy = BuyAndHoldStrategy(["TCS"])

    engine = BacktestEngine(strategy=strategy, config=cfg, cost_model=cost_model)
    portfolio = engine.run(market_data)

    result = BacktestResult.from_run(
        strategy_name="Test Strategy",
        config=cfg,
        portfolio=portfolio,
        universe_symbols=["TCS"],
    )

    assert result.metrics.final_portfolio_value > 0.0
    assert len(result.portfolio.fills) == 1

    # Cash reconciliation check
    is_rec, diff = result.portfolio.reconcile_cash()
    assert is_rec
    assert diff == pytest.approx(0.0)

    # Check export tables
    fills_table = result.trades_table
    assert not fills_table.empty
    assert "symbol" in fills_table.columns
    assert "executed_price" in fills_table.columns

    equity_curve = result.equity_curve
    assert len(equity_curve) == 9
    assert "total_value" in equity_curve.columns
