"""Smoke test for Phase 3: Corporate actions adjustment and point-in-time calculation."""

import sys
from datetime import date
from pathlib import Path

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from niftylens.common.types import CorporateActionType
from niftylens.etl.corporate_actions import CorporateActionAdjuster, CorporateActionEvent
from niftylens.storage.database import Base, create_db_engine, get_session_factory
from niftylens.storage.repository import CorporateActionRepository


def run_smoke_test() -> None:
    print("=== NiftyLens Phase 3 Corporate Action Smoke Test ===")

    # 1. Setup isolated database
    engine = create_db_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = get_session_factory(engine)

    # 2. Raw unadjusted bars
    raw_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 200.0,
                "high": 205.0,
                "low": 195.0,
                "close": 200.0,
                "volume": 1000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 2),
                "open": 200.0,
                "high": 205.0,
                "low": 195.0,
                "close": 200.0,
                "volume": 1000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 3),
                "open": 102.0,
                "high": 105.0,
                "low": 100.0,
                "close": 105.0,
                "volume": 2000,
            },
        ]
    )

    # 3. Define actions:
    # Dividend of 10.0 on 2024-01-02 (prev close = 200.0 -> factor = 190/200 = 0.95)
    # 2:1 Split on 2024-01-03 (k=2.0 -> price factor = 0.5, volume factor = 2.0)
    actions = [
        CorporateActionEvent(
            symbol="TCS",
            ex_date=date(2024, 1, 2),
            action_type=CorporateActionType.CASH_DIVIDEND,
            dividend_amount=10.0,
            notes="Interim Dividend",
        ),
        CorporateActionEvent(
            symbol="TCS",
            ex_date=date(2024, 1, 3),
            action_type=CorporateActionType.STOCK_SPLIT,
            ratio_numerator=2.0,
            ratio_denominator=1.0,
            notes="2:1 Stock Split",
        ),
    ]

    # 4. Persist to repository
    with session_factory() as session:
        corp_repo = CorporateActionRepository(session)
        count = corp_repo.upsert_actions(actions)
        session.commit()
        print(f"Persisted {count} corporate actions to repository.")

    # 5. Execute point-in-time adjustment as of 2024-01-02 (before split)
    adjuster = CorporateActionAdjuster()
    as_of_jan2 = adjuster.derive_adjusted_series(raw_df, actions, as_of_date=date(2024, 1, 2))
    print("\n--- Point-in-Time Result (as_of_date = 2024-01-02, split excluded) ---")
    print(
        as_of_jan2[
            [
                "trade_date",
                "close",
                "adj_close",
                "volume",
                "adj_volume",
                "split_factor",
                "dividend_factor",
                "cumulative_factor",
            ]
        ].to_string(index=False)
    )

    # Hand-calculated assertions:
    # Day 1: close 200 * 0.95 = 190.0, split_factor = 1.0, vol = 1000
    assert as_of_jan2.iloc[0]["adj_close"] == 190.0
    assert as_of_jan2.iloc[0]["split_factor"] == 1.0
    assert as_of_jan2.iloc[0]["dividend_factor"] == 0.95

    # 6. Execute full adjustment as of 2024-01-03 (both applied)
    as_of_jan3 = adjuster.derive_adjusted_series(raw_df, actions, as_of_date=date(2024, 1, 3))
    print("\n--- Full Cumulative Result (as_of_date = 2024-01-03, both applied) ---")
    print(
        as_of_jan3[
            [
                "trade_date",
                "close",
                "adj_close",
                "volume",
                "adj_volume",
                "split_factor",
                "dividend_factor",
                "cumulative_factor",
            ]
        ].to_string(index=False)
    )

    # Hand-calculated assertions:
    # Day 1: close 200 * (0.5 * 0.95) = 200 * 0.475 = 95.0, vol = 1000 * 2 = 2000
    assert as_of_jan3.iloc[0]["adj_close"] == 95.0
    assert as_of_jan3.iloc[0]["adj_volume"] == 2000
    assert as_of_jan3.iloc[0]["cumulative_factor"] == 0.475

    # Day 2: after dividend (div_factor = 1.0), before split (split_factor = 0.5)
    # close 200 * 0.5 = 100.0, vol = 1000 * 2 = 2000
    assert as_of_jan3.iloc[1]["adj_close"] == 100.0
    assert as_of_jan3.iloc[1]["adj_volume"] == 2000
    assert as_of_jan3.iloc[1]["cumulative_factor"] == 0.5

    # Day 3: on/after split (split_factor = 1.0, div_factor = 1.0)
    # close 105.0 unadjusted, vol 2000 unadjusted
    assert as_of_jan3.iloc[2]["adj_close"] == 105.0
    assert as_of_jan3.iloc[2]["adj_volume"] == 2000
    assert as_of_jan3.iloc[2]["cumulative_factor"] == 1.0

    # 7. Non-mutation of raw input
    assert raw_df.iloc[0]["close"] == 200.0
    assert "adj_close" not in raw_df.columns

    print("\n[SUCCESS] All hand-calculated assertions and point-in-time constraints passed!")
    engine.dispose()


if __name__ == "__main__":
    run_smoke_test()
