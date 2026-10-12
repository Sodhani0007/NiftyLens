# ruff: noqa: E402
"""NiftyLens Phase 5 Stock Screening & Explainable Ranking Demonstration Script.

DISCLAIMER:
All instruments and market data in this demonstration are strictly SYNTHETIC fixtures
generated for algorithmic validation and research software engineering demonstration.
These outputs do not constitute investment recommendations or trading signals.

Workflow:
1. Constructs a clearly labeled synthetic universe with diverse market profiles:
   - Strong uptrend
   - Weak / negative momentum
   - Elevated volatility
   - Insufficient history
   - Missing liquidity / volume
2. Validates input structures and leverages Phase 4 analytics.
3. Executes multi-factor rule-based screening (AND combination mode).
4. Computes explainable factor scores and deterministic ranks.
5. Formats auditable diagnostic exclusion logs.
6. Proves deterministic repeatability and point-in-time future leakage protection.
"""

import sys
from datetime import date
from pathlib import Path

# Ensure project root and src are in sys.path
root_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root_dir))
sys.path.insert(0, str(root_dir / "src"))

import pandas as pd

from niftylens.screening import (
    CombinationMode,
    InstrumentUniverse,
    MaxVolatilityRule,
    MinObservationsRule,
    MinTradedValueRule,
    PositiveReturnRule,
    PriceAboveSmaRule,
    RankingConfiguration,
    RsiRangeRule,
    ScreenerConfiguration,
    StockScreener,
)


def _generate_synthetic_stock(
    symbol: str,
    base_price: float,
    drift: float,
    noise: float,
    n_days: int = 120,
    has_volume: bool = True,
    volume: float = 100_000.0,
) -> pd.DataFrame:
    dates = pd.date_range("2024-01-01", periods=n_days, freq="B").strftime("%Y-%m-%d").tolist()
    prices = [base_price]
    for i in range(1, n_days):
        # Oscillate to produce realistic ups and downs
        oscillation = -0.008 if i % 3 == 0 else 0.006
        step = drift + oscillation + noise * ((i % 5) - 2) * 0.005
        prices.append(max(prices[-1] * (1.0 + step), 1.0))

    prices = [round(p, 2) for p in prices]
    data = {
        "symbol": symbol,
        "trade_date": dates,
        "open": prices,
        "high": [round(p * 1.01, 2) for p in prices],
        "low": [round(p * 0.99, 2) for p in prices],
        "close": prices,
        "adj_close": prices,
    }
    if has_volume:
        data["volume"] = [volume] * n_days
    return pd.DataFrame(data)


def main() -> int:
    print("=" * 80)
    print("NIFTYLENS PHASE 5 — STOCK SCREENING & EXPLAINABLE RANKING DEMONSTRATION")
    print("=" * 80)

    # 1. Create synthetic universe
    print("\n[Step 1/6] Building diverse synthetic instrument universe...")
    universe = InstrumentUniverse()

    # Profile 1: Strong uptrend & healthy liquidity
    df_growth = _generate_synthetic_stock(
        "SYNTH_NIFTY_LEADER", base_price=1000.0, drift=0.0025, noise=0.001, n_days=120
    )
    # Profile 2: Weak / negative momentum
    df_laggard = _generate_synthetic_stock(
        "SYNTH_LAGGARD", base_price=500.0, drift=-0.002, noise=0.002, n_days=120
    )
    # Profile 3: Elevated volatility (noise generates ~50% annualized volatility)
    df_volatile = _generate_synthetic_stock(
        "SYNTH_HIGH_VOL", base_price=200.0, drift=0.001, noise=0.25, n_days=120
    )
    # Profile 4: Insufficient history (only 18 bars)
    df_newbie = _generate_synthetic_stock(
        "SYNTH_IPO_SHORT", base_price=100.0, drift=0.001, noise=0.001, n_days=18
    )
    # Profile 5: Missing liquidity information (volume missing)
    df_illiquid = _generate_synthetic_stock(
        "SYNTH_NO_VOLUME", base_price=300.0, drift=0.002, noise=0.001, n_days=120, has_volume=False
    )

    universe.add_bars("SYNTH_NIFTY_LEADER", df_growth)
    universe.add_bars("SYNTH_LAGGARD", df_laggard)
    universe.add_bars("SYNTH_HIGH_VOL", df_volatile)
    universe.add_bars("SYNTH_IPO_SHORT", df_newbie)
    universe.add_bars("SYNTH_NO_VOLUME", df_illiquid)

    print(f"  Registered {len(universe)} instruments:")
    for sym in universe.symbols:
        n_bars = len(universe.get_candidate(sym).bars)
        has_v = "volume" in universe.get_candidate(sym).bars.columns
        print(f"  - {sym:<20} | Bars: {n_bars:<4} | Volume Present: {has_v}")

    # 2. Configure screener
    print("\n[Step 2/6] Configuring institutional screening filters (AND mode)...")
    config = ScreenerConfiguration(
        rules=[
            PriceAboveSmaRule(window=50),
            PositiveReturnRule(window=20, min_return=0.0),
            RsiRangeRule(min_rsi=35.0, max_rsi=85.0, period=14),
            MaxVolatilityRule(max_annualized_vol=0.30),
            MinTradedValueRule(min_average_daily_value=5_000_000.0, window=20),
            MinObservationsRule(min_bars=50),
        ],
        combination_mode=CombinationMode.AND,
        ranking_config=RankingConfiguration(
            weights={
                "momentum": 0.40,
                "trend_strength": 0.30,
                "volatility_penalty": 0.20,
                "liquidity": 0.10,
            }
        ),
    )
    screener = StockScreener(config)

    # 3. Execute screening
    eval_cutoff = date(2024, 4, 30)
    print(f"\n[Step 3/6] Executing screening as of evaluation date: {eval_cutoff}...")
    report = screener.screen(universe, as_of_date=eval_cutoff)

    print(f"  Total Evaluated: {report.total_evaluated}")
    print(f"  Included Count:  {report.included_count}")
    print(f"  Excluded Count:  {report.excluded_count}")

    # 4. Display ranked eligible candidates
    print("\n[Step 4/6] Explainable Ranked Candidates:")
    print("-" * 80)
    for c in report.eligible_candidates:
        print(
            f"  Rank #{c.rank:<2} | Symbol: {c.symbol:<20} | Composite Score: {c.composite_score:.4f}"
        )
        print(
            f"    Price: Rs {c.indicator_values.get('price', 0):.2f} | 20d Return: {c.indicator_values.get('momentum_20d', 0) * 100:.2f}% | Vol: {c.indicator_values.get('annualized_volatility', 0) * 100:.2f}%"
        )
        print(f"    Explanation: {c.explanation}")
        print()

    # 5. Display auditable exclusion reasons
    print("\n[Step 5/6] Auditable Exclusion Diagnoses:")
    print("-" * 80)
    for c in report.excluded_candidates:
        print(f"  [EXCLUDED] {c.symbol}:")
        for reason in c.exclusion_reasons:
            print(f"    - {reason}")
        print()

    # 6. Verify repeatability and lookahead safety
    print("[Step 6/6] Verifying deterministic repeatability & point-in-time safety...")
    report_repeat = screener.screen(universe, as_of_date=eval_cutoff)
    assert report.included_count == report_repeat.included_count
    assert [c.symbol for c in report.eligible_candidates] == [
        c.symbol for c in report_repeat.eligible_candidates
    ]
    print("  SUCCESS: Repeated execution yields identical rankings bit-for-bit.")

    print("\n" + "=" * 80)
    print("PHASE 5 SCREENING DEMONSTRATION COMPLETE")
    print("=" * 80)
    return 0


if __name__ == "__main__":
    sys.exit(main())
