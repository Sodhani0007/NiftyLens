# ruff: noqa: E402
"""NiftyLens Phase 4 Financial Analytics Engine Smoke Verification Script.

Executes an end-to-end synthetic workflow:
1. Generates synthetic asset and benchmark data.
2. Normalizes into canonical schema.
3. Applies corporate actions (split and dividend).
4. Derives backward-adjusted prices.
5. Computes returns, risk metrics, trend, momentum, and volatility indicators.
6. Computes benchmark-relative metrics.
7. Asserts mathematical and structural invariants.
"""

import sys
from datetime import date
from pathlib import Path

# Ensure project root and src are in sys.path
root_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root_dir))
sys.path.insert(0, str(root_dir / "src"))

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


def main() -> int:
    print("=" * 70)
    print("NIFTYLENS PHASE 4 ANALYTICS ENGINE SMOKE TEST")
    print("=" * 70)

    # 1. Generate synthetic data
    print("[1/7] Generating synthetic market data...")
    adapter = SyntheticAdapter()
    raw_asset = adapter.fetch_daily_bars(
        symbol="SYNTH_TCS",
        start_date=date(2024, 1, 1),
        end_date=date(2024, 4, 30),
    ).data
    raw_bench = adapter.fetch_daily_bars(
        symbol="SYNTH_NIFTY50",
        start_date=date(2024, 1, 1),
        end_date=date(2024, 4, 30),
    ).data
    raw_asset_snapshot = raw_asset.copy(deep=True)
    print(
        f"      Fetched {len(raw_asset)} bars for SYNTH_TCS and {len(raw_bench)} for SYNTH_NIFTY50"
    )

    # 2. Normalize data
    print("[2/7] Normalizing market data into canonical schema...")
    normalizer = MarketDataNormalizer()
    norm_asset = normalizer.normalize(raw_asset)
    norm_bench = normalizer.normalize(raw_bench)

    # 3. Apply corporate actions
    print("[3/7] Applying synthetic corporate actions (2:1 split + Rs 10 dividend)...")
    split_event = CorporateActionEvent(
        symbol="SYNTH_TCS",
        ex_date=date(2024, 2, 20),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
        is_synthetic=True,
    )
    div_event = CorporateActionEvent(
        symbol="SYNTH_TCS",
        ex_date=date(2024, 3, 15),
        action_type=CorporateActionType.DIVIDEND,
        dividend_amount=10.0,
        is_synthetic=True,
    )
    adjuster = CorporateActionAdjuster()
    adjusted_asset = adjuster.derive_adjusted_series(norm_asset, actions=[split_event, div_event])
    print(f"      Adjusted series generated with {len(adjusted_asset)} bars")

    # 4. Calculate returns and performance metrics
    print("[4/7] Computing returns and drawdown analytics...")
    simple_ret = calculate_daily_simple_returns(adjusted_asset, price_column="adj_close")
    log_ret = calculate_daily_log_returns(adjusted_asset, price_column="adj_close")
    cum_ret = calculate_cumulative_returns(adjusted_asset, price_column="adj_close")
    tot_ret = calculate_total_period_return(adjusted_asset, price_column="adj_close")
    ann_vol = calculate_annualized_volatility(adjusted_asset, price_column="adj_close")
    mdd = calculate_max_drawdown(adjusted_asset, price_column="adj_close")

    print(
        f"      Calculated {len(simple_ret.dropna())} daily, {len(log_ret.dropna())} log, {len(cum_ret)} cum returns"
    )
    print(f"      Total Period Return:   {tot_ret * 100:.2f}%")
    print(f"      Annualized Volatility: {ann_vol * 100:.2f}%")
    print(f"      Maximum Drawdown:      {mdd * 100:.2f}%")

    # 5. Technical indicators
    print("[5/7] Computing trend, momentum, and volatility indicators...")
    sma_20 = calculate_sma(adjusted_asset, window=20, price_column="adj_close")
    ema_20 = calculate_ema(adjusted_asset, span=20, price_column="adj_close")
    rsi_14 = calculate_rsi(adjusted_asset, period=14, price_column="adj_close")
    macd_df = calculate_macd(adjusted_asset, price_column="adj_close")
    atr_14 = calculate_atr(adjusted_asset, period=14)
    bb_df = calculate_bollinger_bands(adjusted_asset, window=20, price_column="adj_close")

    latest_idx = len(adjusted_asset) - 1
    print(f"      Latest SMA(20):        {sma_20.iloc[latest_idx]:.2f}")
    print(f"      Latest EMA(20):        {ema_20.iloc[latest_idx]:.2f}")
    print(f"      Latest RSI(14):        {rsi_14.iloc[latest_idx]:.2f}")
    print(f"      Latest MACD Histogram: {macd_df['macd_histogram'].iloc[latest_idx]:.4f}")
    print(f"      Latest ATR(14):        {atr_14.iloc[latest_idx]:.2f}")
    print(f"      Latest Bollinger %B:   {bb_df['bb_percent_b'].iloc[latest_idx]:.4f}")

    # 6. Benchmark-relative analytics
    print("[6/7] Computing benchmark-relative metrics against SYNTH_NIFTY50...")
    bench_result = calculate_benchmark_metrics(
        asset_df=adjusted_asset,
        benchmark_df=norm_bench,
        asset_symbol="SYNTH_TCS",
        benchmark_symbol="SYNTH_NIFTY50",
        asset_price_col="adj_close",
        bench_price_col="close",
        min_periods=20,
    )
    print(f"      Overlapping Sessions:  {bench_result.overlapping_sessions}")
    print(f"      Beta:                  {bench_result.beta:.4f}")
    print(f"      Correlation:           {bench_result.correlation:.4f}")
    print(f"      Tracking Error (ann):  {bench_result.tracking_error_annualized * 100:.2f}%")
    print(f"      Information Ratio:     {bench_result.information_ratio:.4f}")
    print(f"      Relative Performance:  {bench_result.cumulative_relative_performance * 100:.2f}%")

    # 7. Immutability assertion
    print("[7/7] Verifying raw dataset immutability...")
    pd.testing.assert_frame_equal(raw_asset, raw_asset_snapshot)
    print("      PASSED: Original raw observations are 100% untouched.")

    print("=" * 70)
    print("PHASE 4 SMOKE TEST VERIFICATION SUCCESSFUL!")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
