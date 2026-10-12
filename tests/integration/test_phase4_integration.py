"""Phase 4 integration and end-to-end analytics pipeline test with synthetic data."""

from datetime import date

import pandas as pd

from niftylens.adapters.synthetic import SyntheticAdapter
from niftylens.analytics import (
    calculate_annualized_volatility,
    calculate_atr,
    calculate_benchmark_metrics,
    calculate_bollinger_bands,
    calculate_cumulative_returns,
    calculate_daily_log_returns,
    calculate_daily_simple_returns,
    calculate_drawdown_series,
    calculate_ema,
    calculate_macd,
    calculate_max_drawdown,
    calculate_rsi,
    calculate_sma,
    calculate_total_period_return,
)
from niftylens.etl.corporate_actions import (
    CorporateActionAdjuster,
    CorporateActionEvent,
    CorporateActionType,
)
from niftylens.etl.normalizer import MarketDataNormalizer


def test_phase4_end_to_end_analytics_pipeline():
    """End-to-end synthetic analytics workflow satisfying C9 requirements.

    Workflow steps:
    1. Produce clearly labeled synthetic OHLCV data for asset and benchmark.
    2. Validate and normalize input into canonical schema.
    3. Apply a documented set of synthetic corporate actions (split + dividend).
    4. Generate backward-adjusted price series.
    5. Calculate returns, indicators, and risk metrics.
    6. Calculate benchmark-relative metrics.
    7. Validate output schemas and numerical properties.
    8. Demonstrate that raw observations remain unchanged.
    """
    # Step 1: Generate synthetic asset and benchmark data
    adapter = SyntheticAdapter()
    raw_asset = adapter.fetch_daily_bars(
        symbol="SYNTH_RELIANCE",
        start_date=date(2024, 1, 1),
        end_date=date(2024, 3, 31),
    ).data
    raw_bench = adapter.fetch_daily_bars(
        symbol="SYNTH_NIFTY50",
        start_date=date(2024, 1, 1),
        end_date=date(2024, 3, 31),
    ).data

    # Preserve exact raw copy for immutability assertion
    raw_asset_snapshot = raw_asset.copy(deep=True)

    # Step 2: Validate and normalize input
    normalizer = MarketDataNormalizer()
    norm_asset = normalizer.normalize(raw_asset)
    norm_bench = normalizer.normalize(raw_bench)

    assert len(norm_asset) >= 50
    assert len(norm_bench) >= 50

    # Step 3: Apply documented synthetic corporate actions
    # Split 2:1 on 2024-02-15 and Dividend of Rs 5.0 on 2024-03-01
    split_event = CorporateActionEvent(
        symbol="SYNTH_RELIANCE",
        ex_date=date(2024, 2, 15),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
        is_synthetic=True,
    )
    div_event = CorporateActionEvent(
        symbol="SYNTH_RELIANCE",
        ex_date=date(2024, 3, 1),
        action_type=CorporateActionType.DIVIDEND,
        dividend_amount=5.0,
        is_synthetic=True,
    )

    adjuster = CorporateActionAdjuster()
    actions = [split_event, div_event]

    # Step 4: Generate backward-adjusted price series
    adjusted_asset = adjuster.derive_adjusted_series(norm_asset, actions=actions)

    assert "adj_close" in adjusted_asset.columns
    assert "split_factor" in adjusted_asset.columns
    assert "dividend_factor" in adjusted_asset.columns

    # Verify backward adjustment direction:
    # Observations before 2024-02-15 must have adj_close < raw close (due to 2:1 split)
    pre_split_mask = adjusted_asset["trade_date"] < date(2024, 2, 15)
    assert (
        adjusted_asset.loc[pre_split_mask, "adj_close"]
        < adjusted_asset.loc[pre_split_mask, "close"]
    ).all()

    # Step 5: Calculate returns, indicators, and risk metrics on adj_close
    simple_ret = calculate_daily_simple_returns(adjusted_asset, price_column="adj_close")
    log_ret = calculate_daily_log_returns(adjusted_asset, price_column="adj_close")
    cum_ret = calculate_cumulative_returns(adjusted_asset, price_column="adj_close")
    tot_ret = calculate_total_period_return(adjusted_asset, price_column="adj_close")
    ann_vol = calculate_annualized_volatility(adjusted_asset, price_column="adj_close")
    dd_df = calculate_drawdown_series(adjusted_asset, price_column="adj_close")
    mdd = calculate_max_drawdown(adjusted_asset, price_column="adj_close")

    sma_20 = calculate_sma(adjusted_asset, window=20, price_column="adj_close")
    ema_20 = calculate_ema(adjusted_asset, span=20, price_column="adj_close")
    rsi_14 = calculate_rsi(adjusted_asset, period=14, price_column="adj_close")
    macd_df = calculate_macd(adjusted_asset, price_column="adj_close")
    atr_14 = calculate_atr(adjusted_asset, period=14)
    bb_df = calculate_bollinger_bands(adjusted_asset, window=20, price_column="adj_close")

    # Step 6: Benchmark-relative metrics
    bench_result = calculate_benchmark_metrics(
        asset_df=adjusted_asset,
        benchmark_df=norm_bench,
        asset_symbol="SYNTH_RELIANCE",
        benchmark_symbol="SYNTH_NIFTY50",
        asset_price_col="adj_close",
        bench_price_col="close",
        min_periods=20,
    )

    # Step 7: Validate output schemas and numerical properties
    assert len(simple_ret) == len(adjusted_asset)
    assert len(log_ret) == len(adjusted_asset)
    assert len(cum_ret) == len(adjusted_asset)
    assert len(dd_df) == len(adjusted_asset)
    assert isinstance(tot_ret, float)
    assert ann_vol > 0.0
    assert mdd <= 0.0
    assert -1.0 <= mdd <= 0.0

    assert not sma_20.iloc[20:].isna().any()
    assert not ema_20.iloc[20:].isna().any()
    assert (rsi_14.dropna() >= 0.0).all() and (rsi_14.dropna() <= 100.0).all()
    assert list(macd_df.columns) == ["macd_line", "signal_line", "macd_histogram"]
    assert (atr_14.dropna() > 0.0).all()
    assert (bb_df["bb_upper"].dropna() >= bb_df["bb_lower"].dropna()).all()

    assert bench_result.overlapping_sessions >= 20
    assert isinstance(bench_result.beta, float)
    assert -1.0 <= bench_result.correlation <= 1.0

    # Step 8: Assert original raw observations remain completely unchanged
    pd.testing.assert_frame_equal(raw_asset, raw_asset_snapshot)
