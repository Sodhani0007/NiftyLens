"""Integration test verifying end-to-end multi-instrument screening and ranking pipeline."""

import pandas as pd

from niftylens.screening import (
    CombinationMode,
    InstrumentUniverse,
    MaxVolatilityRule,
    MinObservationsRule,
    MinTradedValueRule,
    PositiveReturnRule,
    PriceAboveSmaRule,
    ScreenerConfiguration,
    StockScreener,
)


def _generate_synthetic_stock(
    symbol: str,
    base_price: float,
    drift: float,
    noise: float,
    n_days: int = 100,
    volume: float = 100_000.0,
) -> pd.DataFrame:
    dates = pd.date_range("2024-01-01", periods=n_days, freq="B").strftime("%Y-%m-%d").tolist()
    prices = [base_price]
    for i in range(1, n_days):
        # Deterministic variation
        step = drift + noise * ((i % 5) - 2) * 0.10
        prices.append(max(prices[-1] * (1.0 + step), 1.0))

    prices = [round(p, 2) for p in prices]
    return pd.DataFrame(
        {
            "symbol": symbol,
            "trade_date": dates,
            "open": prices,
            "high": [round(p * 1.01, 2) for p in prices],
            "low": [round(p * 0.99, 2) for p in prices],
            "close": prices,
            "adj_close": prices,
            "volume": [volume] * n_days,
        }
    )


def test_end_to_end_screening_pipeline():
    # 1. Build synthetic universe with 5 distinct archetypes
    universe = InstrumentUniverse()

    # Archetype A: Strong uptrend, low vol, high liquidity
    df_strong = _generate_synthetic_stock(
        "SYNTH_ALPHA", base_price=100.0, drift=0.003, noise=0.001, n_days=100
    )
    # Archetype B: Moderate uptrend
    df_mod = _generate_synthetic_stock(
        "SYNTH_BETA", base_price=100.0, drift=0.001, noise=0.002, n_days=100
    )
    # Archetype C: Extreme volatility (noise=0.30 -> annualized vol > 50%)
    df_high_vol = _generate_synthetic_stock(
        "SYNTH_VOLATILE", base_price=100.0, drift=0.001, noise=0.30, n_days=100
    )
    # Archetype D: Sustained downtrend
    df_down = _generate_synthetic_stock(
        "SYNTH_BEAR", base_price=200.0, drift=-0.003, noise=0.001, n_days=100
    )
    # Archetype E: Insufficient history (only 15 bars)
    df_short = _generate_synthetic_stock(
        "SYNTH_NEWBIE", base_price=50.0, drift=0.002, noise=0.001, n_days=15
    )

    universe.add_bars("SYNTH_ALPHA", df_strong)
    universe.add_bars("SYNTH_BETA", df_mod)
    universe.add_bars("SYNTH_VOLATILE", df_high_vol)
    universe.add_bars("SYNTH_BEAR", df_down)
    universe.add_bars("SYNTH_NEWBIE", df_short)

    raw_alpha_snapshot = df_strong.copy(deep=True)

    # 2. Configure screener with institutional-grade filters
    config = ScreenerConfiguration(
        rules=[
            PriceAboveSmaRule(window=50),
            PositiveReturnRule(window=20, min_return=0.0),
            MaxVolatilityRule(max_annualized_vol=0.35),
            MinTradedValueRule(min_average_daily_value=1_000_000.0, window=20),
            MinObservationsRule(min_bars=50),
        ],
        combination_mode=CombinationMode.AND,
    )
    screener = StockScreener(config)

    # 3. Execute screening
    report = screener.screen(universe)

    # 4. Assert candidate outcomes
    assert report.total_evaluated == 5
    assert report.included_count == 2
    assert report.excluded_count == 3

    eligible = report.eligible_candidates
    symbols_included = [c.symbol for c in eligible]
    assert "SYNTH_ALPHA" in symbols_included
    assert "SYNTH_BETA" in symbols_included

    # SYNTH_ALPHA has stronger momentum and trend -> should be Rank 1
    assert eligible[0].symbol == "SYNTH_ALPHA"
    assert eligible[0].rank == 1
    assert eligible[1].symbol == "SYNTH_BETA"
    assert eligible[1].rank == 2

    # Verify exclusions and audit trails
    excluded_map = {c.symbol: c for c in report.excluded_candidates}
    assert "SYNTH_VOLATILE" in excluded_map
    assert any("MaxVolatility" in r for r in excluded_map["SYNTH_VOLATILE"].exclusion_reasons)

    assert "SYNTH_BEAR" in excluded_map
    assert any("PriceAboveSma" in r for r in excluded_map["SYNTH_BEAR"].exclusion_reasons)

    assert "SYNTH_NEWBIE" in excluded_map
    assert any("MinObservations" in r for r in excluded_map["SYNTH_NEWBIE"].exclusion_reasons)

    # 5. Raw input immutability assertion
    pd.testing.assert_frame_equal(df_strong, raw_alpha_snapshot)
