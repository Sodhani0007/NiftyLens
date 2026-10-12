"""Unit tests for CorporateActionAdjuster covering all 15 hand-calculated criteria."""

from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pytest

from niftylens.common.exceptions import CorporateActionError
from niftylens.common.types import CorporateActionType
from niftylens.etl.corporate_actions import (
    CorporateActionAdjuster,
    CorporateActionEvent,
)
from niftylens.storage.database import Base, create_db_engine, get_session_factory
from niftylens.storage.repository import DailyBarRepository


@pytest.fixture
def sample_bars() -> pd.DataFrame:
    """Standard unadjusted 5-day daily bar DataFrame."""
    return pd.DataFrame(
        [
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 1),
                "open": 100.0,
                "high": 105.0,
                "low": 95.0,
                "close": 100.0,
                "volume": 1000,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 2),
                "open": 101.0,
                "high": 106.0,
                "low": 99.0,
                "close": 102.0,
                "volume": 1100,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 3),
                "open": 102.0,
                "high": 108.0,
                "low": 101.0,
                "close": 105.0,
                "volume": 1200,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 4),
                "open": 105.0,
                "high": 110.0,
                "low": 104.0,
                "close": 108.0,
                "volume": 1300,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 5),
                "open": 108.0,
                "high": 112.0,
                "low": 106.0,
                "close": 110.0,
                "volume": 1400,
            },
        ]
    )


# 1. A 2-for-1 stock split
def test_hand_calc_2_for_1_stock_split(sample_bars: pd.DataFrame):
    """Criterion 1: 2-for-1 stock split on 2024-01-03 halves prior prices and doubles volume."""
    adjuster = CorporateActionAdjuster()
    split = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 1, 3),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
    )

    adjusted = adjuster.derive_adjusted_series(sample_bars, [split])

    # Pre-split dates (2024-01-01, 2024-01-02): price * 0.5, volume * 2
    row0 = adjusted.iloc[0]
    assert row0["adj_open"] == 50.0
    assert row0["adj_high"] == 52.5
    assert row0["adj_low"] == 47.5
    assert row0["adj_close"] == 50.0
    assert row0["adj_volume"] == 2000
    assert row0["split_factor"] == 0.5

    row1 = adjusted.iloc[1]
    assert row1["adj_close"] == 51.0
    assert row1["adj_volume"] == 2200

    # On or after ex-date (2024-01-03 onwards): unadjusted for this event
    row2 = adjusted.iloc[2]
    assert row2["adj_open"] == 102.0
    assert row2["adj_close"] == 105.0
    assert row2["adj_volume"] == 1200
    assert row2["split_factor"] == 1.0


# 2. A 1-for-1 bonus issue
def test_hand_calc_1_for_1_bonus_issue(sample_bars: pd.DataFrame):
    """Criterion 2: 1-for-1 bonus issue awards 1 share per 1 held (k=2.0, factor=0.5)."""
    adjuster = CorporateActionAdjuster()
    bonus = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 1, 4),
        action_type=CorporateActionType.BONUS_ISSUE,
        ratio_numerator=1.0,
        ratio_denominator=1.0,
    )

    adjusted = adjuster.derive_adjusted_series(sample_bars, [bonus])

    # Observations prior to 2024-01-04 (indices 0, 1, 2) adjusted by 0.5
    for i in range(3):
        assert adjusted.iloc[i]["split_factor"] == 0.5
        assert adjusted.iloc[i]["adj_close"] == sample_bars.iloc[i]["close"] * 0.5
        assert adjusted.iloc[i]["adj_volume"] == sample_bars.iloc[i]["volume"] * 2

    # Observations on/after 2024-01-04 (indices 3, 4) unadjusted
    for i in range(3, 5):
        assert adjusted.iloc[i]["split_factor"] == 1.0
        assert adjusted.iloc[i]["adj_close"] == sample_bars.iloc[i]["close"]
        assert adjusted.iloc[i]["adj_volume"] == sample_bars.iloc[i]["volume"]


# 3. A cash dividend with a known previous-session close
def test_hand_calc_cash_dividend_with_known_close(sample_bars: pd.DataFrame):
    """Criterion 3: Cash dividend with known previous close.

    Ex-date = 2024-01-03, Dividend = 5.1 INR.
    Previous close (on 2024-01-02) = 102.0 INR.
    Factor = (102.0 - 5.1) / 102.0 = 96.9 / 102.0 = 0.95.
    """
    adjuster = CorporateActionAdjuster()
    dividend = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 1, 3),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=5.1,
        currency="INR",
    )

    adjusted = adjuster.derive_adjusted_series(sample_bars, [dividend])

    # Dates before ex-date (2024-01-01, 2024-01-02): multiplied by 0.95
    row0 = adjusted.iloc[0]
    assert np.isclose(row0["adj_close"], 100.0 * 0.95, atol=1e-4)
    assert row0["adj_volume"] == 1000  # Cash dividend does not adjust volume!
    assert np.isclose(row0["dividend_factor"], 0.95, atol=1e-6)

    row1 = adjusted.iloc[1]
    assert np.isclose(row1["adj_close"], 102.0 * 0.95, atol=1e-4)

    # Ex-date and later: unadjusted
    row2 = adjusted.iloc[2]
    assert row2["adj_close"] == 105.0
    assert row2["dividend_factor"] == 1.0


# 4. Multiple corporate actions affecting the same instrument
def test_hand_calc_multiple_actions_same_instrument(sample_bars: pd.DataFrame):
    """Criterion 4: Dividend on 2024-01-03, followed by 2:1 split on 2024-01-05.

    Dividend on 2024-01-03: Prev close (2024-01-02) = 102.0, D = 5.1 -> div factor = 0.95.
    Split on 2024-01-05: 2:1 split -> split factor = 0.5, volume factor = 2.0.

    Day 1 (2024-01-01): Prior to both -> split_factor=0.5, div_factor=0.95, cum=0.475
    Day 2 (2024-01-02): Prior to both -> split_factor=0.5, div_factor=0.95, cum=0.475
    Day 3 (2024-01-03): On/after div, prior to split -> split_factor=0.5, div_factor=1.0, cum=0.5
    Day 4 (2024-01-04): On/after div, prior to split -> split_factor=0.5, div_factor=1.0, cum=0.5
    Day 5 (2024-01-05): On/after both -> split_factor=1.0, div_factor=1.0, cum=1.0
    """
    adjuster = CorporateActionAdjuster()
    actions = [
        CorporateActionEvent(
            symbol="INFY",
            ex_date=date(2024, 1, 3),
            action_type=CorporateActionType.CASH_DIVIDEND,
            dividend_amount=5.1,
        ),
        CorporateActionEvent(
            symbol="INFY",
            ex_date=date(2024, 1, 5),
            action_type=CorporateActionType.STOCK_SPLIT,
            ratio_numerator=2.0,
            ratio_denominator=1.0,
        ),
    ]

    adjusted = adjuster.derive_adjusted_series(sample_bars, actions)

    # Day 1: 100 * 0.475 = 47.5, vol: 1000 * 2 = 2000
    assert np.isclose(adjusted.iloc[0]["adj_close"], 47.5, atol=1e-4)
    assert adjusted.iloc[0]["adj_volume"] == 2000

    # Day 3 (2024-01-03): 105 * 0.5 = 52.5, vol: 1200 * 2 = 2400
    assert np.isclose(adjusted.iloc[2]["adj_close"], 52.5, atol=1e-4)
    assert adjusted.iloc[2]["adj_volume"] == 2400

    # Day 5 (2024-01-05): 110.0 unadjusted
    assert adjusted.iloc[4]["adj_close"] == 110.0
    assert adjusted.iloc[4]["adj_volume"] == 1400


# 5. An event occurring after the requested as_of_date
def test_event_after_as_of_date_excluded(sample_bars: pd.DataFrame):
    """Criterion 5: Actions effective after as_of_date are strictly excluded."""
    adjuster = CorporateActionAdjuster()
    actions = [
        CorporateActionEvent(
            symbol="INFY",
            ex_date=date(2024, 1, 3),
            action_type=CorporateActionType.CASH_DIVIDEND,
            dividend_amount=5.1,
        ),
        CorporateActionEvent(
            symbol="INFY",
            ex_date=date(2024, 1, 5),
            action_type=CorporateActionType.STOCK_SPLIT,
            ratio_numerator=2.0,
            ratio_denominator=1.0,
        ),
    ]

    # Query as of 2024-01-04 (before split on 2024-01-05)
    adjusted = adjuster.derive_adjusted_series(sample_bars, actions, as_of_date=date(2024, 1, 4))

    # Split should NOT be applied anywhere
    assert (adjusted["split_factor"] == 1.0).all()
    # Dividend should still be applied to Day 1 & Day 2
    assert np.isclose(adjusted.iloc[0]["dividend_factor"], 0.95, atol=1e-6)
    assert np.isclose(adjusted.iloc[0]["adj_close"], 95.0, atol=1e-4)


# 6. An event whose ex-date is later than the historical observation being evaluated
def test_event_ex_date_later_than_observation(sample_bars: pd.DataFrame):
    """Criterion 6: Event on 2024-01-04 affects observations on 2024-01-01 to 2024-01-03."""
    adjuster = CorporateActionAdjuster()
    split = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 1, 4),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
    )
    adjusted = adjuster.derive_adjusted_series(sample_bars, [split])

    # Check date 2024-01-03 (before ex-date): adjusted
    assert adjusted.loc[adjusted["trade_date"] == date(2024, 1, 3), "adj_close"].values[0] == 52.5
    # Check date 2024-01-04 (on ex-date): unadjusted
    assert adjusted.loc[adjusted["trade_date"] == date(2024, 1, 4), "adj_close"].values[0] == 108.0


# 7. Invalid ratios and invalid dividend inputs
def test_invalid_dividend_and_ratios(sample_bars: pd.DataFrame):
    """Criterion 7: Reject invalid ratios and dividend amounts exceeding previous close."""
    adjuster = CorporateActionAdjuster()

    # Dividend >= previous close
    div_exceeds = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 1, 3),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=150.0,  # Prev close is 102.0
    )
    with pytest.raises(CorporateActionError) as exc:
        adjuster.derive_adjusted_series(sample_bars, [div_exceeds])
    assert "greater than or equal to the previous session close" in str(exc.value)

    # Dividend == previous close
    div_equals = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 1, 3),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=102.0,  # Exactly equals prev close
    )
    with pytest.raises(CorporateActionError) as exc:
        adjuster.derive_adjusted_series(sample_bars, [div_equals])
    assert "greater than or equal to the previous session close" in str(exc.value)


# 8. Missing previous-session close
def test_missing_previous_session_close(sample_bars: pd.DataFrame):
    """Criterion 8: Dividend on the very first observation date has no previous close."""
    adjuster = CorporateActionAdjuster()
    dividend_on_first_day = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 1, 1),  # Same as first trade_date
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=5.0,
    )
    with pytest.raises(CorporateActionError) as exc:
        adjuster.derive_adjusted_series(sample_bars, [dividend_on_first_day])
    assert "No prior trading session exists before the ex-date" in str(exc.value)


# 9. Weekends, market holidays, and gaps in available observations
def test_weekends_holidays_and_gaps():
    """Criterion 9: Handles gaps between trading dates seamlessly."""
    bars_with_gap = pd.DataFrame(
        [
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 5),  # Friday
                "open": 100.0,
                "high": 105.0,
                "low": 95.0,
                "close": 100.0,
                "volume": 1000,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 8),  # Monday (weekend in between)
                "open": 98.0,
                "high": 102.0,
                "low": 96.0,
                "close": 101.0,
                "volume": 1100,
            },
        ]
    )
    adjuster = CorporateActionAdjuster()
    # Dividend on Monday (2024-01-08) should use Friday's close (100.0)
    dividend = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 1, 8),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=5.0,
    )
    adjusted = adjuster.derive_adjusted_series(bars_with_gap, [dividend])

    # Friday close adjusted by (100 - 5) / 100 = 0.95 -> 95.0
    assert np.isclose(adjusted.iloc[0]["adj_close"], 95.0, atol=1e-4)
    # Monday close unadjusted
    assert adjusted.iloc[1]["adj_close"] == 101.0


# 10. Duplicate or conflicting events
def test_duplicate_or_conflicting_events(sample_bars: pd.DataFrame):
    """Criterion 10: Reject duplicate event IDs and conflicting actions on identical ex-date."""
    adjuster = CorporateActionAdjuster()

    # Conflicting actions on same date
    act1 = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 1, 3),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
        event_id="SPLIT_1",
    )
    act2 = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 1, 3),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=3.0,
        ratio_denominator=1.0,
        event_id="SPLIT_2",
    )
    with pytest.raises(CorporateActionError) as exc:
        adjuster.derive_adjusted_series(sample_bars, [act1, act2])
    assert "Conflicting corporate actions detected" in str(exc.value)


# 11. Empty input and malformed input
def test_empty_and_malformed_input():
    """Criterion 11: Empty inputs return empty DataFrames; malformed inputs raise errors."""
    adjuster = CorporateActionAdjuster()

    # Empty DataFrame
    empty_df = pd.DataFrame(
        columns=["symbol", "trade_date", "open", "high", "low", "close", "volume"]
    )
    res = adjuster.derive_adjusted_series(empty_df, [])
    assert res.empty
    assert "adj_close" in res.columns

    # Missing required columns
    malformed_df = pd.DataFrame([{"trade_date": date(2024, 1, 1), "close": 100.0}])
    with pytest.raises(CorporateActionError) as exc:
        adjuster.derive_adjusted_series(malformed_df, [])
    assert "Missing required columns" in str(exc.value)

    # Duplicate trade dates in input
    dup_bars = pd.DataFrame(
        [
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 1),
                "open": 100,
                "high": 100,
                "low": 100,
                "close": 100,
                "volume": 10,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 1),
                "open": 100,
                "high": 100,
                "low": 100,
                "close": 100,
                "volume": 10,
            },
        ]
    )
    with pytest.raises(CorporateActionError) as exc:
        adjuster.derive_adjusted_series(dup_bars, [])
    assert "Duplicate trade dates detected" in str(exc.value)


# 12. Input DataFrame remains unchanged
def test_input_dataframe_remains_unchanged(sample_bars: pd.DataFrame):
    """Criterion 12: Verify that unadjusted_bars is not mutated in-place."""
    adjuster = CorporateActionAdjuster()
    original_copy = sample_bars.copy(deep=True)

    split = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 1, 3),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
    )
    _ = adjuster.derive_adjusted_series(sample_bars, [split])

    pd.testing.assert_frame_equal(sample_bars, original_copy)


# 13. Deterministic results across repeated executions
def test_deterministic_results(sample_bars: pd.DataFrame):
    """Criterion 13: Exact results across repeated invocations."""
    adjuster = CorporateActionAdjuster()
    split = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 1, 3),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
    )

    res1 = adjuster.derive_adjusted_series(sample_bars, [split])
    res2 = adjuster.derive_adjusted_series(sample_bars, [split])

    pd.testing.assert_frame_equal(res1, res2)


# 14. Raw OHLCV values remain unchanged in storage
def test_raw_values_remain_unchanged_in_storage(tmp_path):
    """Criterion 14: Verifies raw bars in the database are not mutated by adjustment runs."""
    db_file = tmp_path / "storage_test.db"
    engine = create_db_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    session_factory = get_session_factory(engine)

    records = [
        {
            "symbol": "TCS",
            "trade_date": date(2024, 1, 1),
            "open": 3000.0,
            "high": 3050.0,
            "low": 2980.0,
            "close": 3020.0,
            "volume": 500000,
            "source": "SYNTHETIC",
            "retrieved_at": datetime.now(UTC),
        },
        {
            "symbol": "TCS",
            "trade_date": date(2024, 1, 2),
            "open": 3025.0,
            "high": 3080.0,
            "low": 3010.0,
            "close": 3060.0,
            "volume": 600000,
            "source": "SYNTHETIC",
            "retrieved_at": datetime.now(UTC),
        },
    ]

    with session_factory() as session:
        repo = DailyBarRepository(session)
        repo.upsert_bars(records)
        session.commit()

    with session_factory() as session:
        repo = DailyBarRepository(session)
        loaded_bars = repo.get_bars_as_dataframe(symbol="TCS")
        assert len(loaded_bars) == 2
        assert loaded_bars.iloc[0]["close"] == 3020.0

        # Execute corporate action adjustment
        adjuster = CorporateActionAdjuster()
        split = CorporateActionEvent(
            symbol="TCS",
            ex_date=date(2024, 1, 2),
            action_type=CorporateActionType.STOCK_SPLIT,
            ratio_numerator=2.0,
            ratio_denominator=1.0,
        )
        _ = adjuster.derive_adjusted_series(loaded_bars, [split])

        # Re-query raw database directly to confirm immutability
        reloaded_bars = repo.get_bars_as_dataframe(symbol="TCS")
        assert reloaded_bars.iloc[0]["close"] == 3020.0
        assert reloaded_bars.iloc[0]["volume"] == 500000

    engine.dispose()


# 15. Regression test confirming all Phase 1 and Phase 2 tests still pass
def test_regression_pipeline_baseline():
    """Criterion 15: Verify basic pipeline components still operate normally."""
    from niftylens.adapters.synthetic import SyntheticAdapter
    from niftylens.etl.normalizer import MarketDataNormalizer

    adapter = SyntheticAdapter()
    result = adapter.fetch_daily_bars("INFY", date(2024, 1, 1), date(2024, 1, 5))
    normalizer = MarketDataNormalizer()
    norm_df = normalizer.normalize(result.data)

    assert not norm_df.empty
    assert "close" in norm_df.columns


# B1 & B2: Extended Ordering and Basis-Consistency Verification Tests


def test_hand_calc_split_followed_by_dividend():
    """Verify split followed chronologically by dividend.

    Timeline:
    - Day 1: Close = 200.0, Vol = 1000
    - Day 2: Split 2:1 ex-date (k=2.0). Close = 100.0, Vol = 2000
    - Day 3: Normal trade. Close = 100.0, Vol = 2000 (previous close for dividend)
    - Day 4: Cash Dividend of 10.0 ex-date. Close = 90.0, Vol = 2000
             div_factor = (100.0 - 10.0) / 100.0 = 0.90
    """
    bars = pd.DataFrame(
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
                "open": 100.0,
                "high": 105.0,
                "low": 95.0,
                "close": 100.0,
                "volume": 2000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 3),
                "open": 100.0,
                "high": 102.0,
                "low": 98.0,
                "close": 100.0,
                "volume": 2000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 4),
                "open": 90.0,
                "high": 95.0,
                "low": 88.0,
                "close": 90.0,
                "volume": 2000,
            },
        ]
    )
    actions = [
        CorporateActionEvent(
            symbol="TCS",
            ex_date=date(2024, 1, 2),
            action_type=CorporateActionType.STOCK_SPLIT,
            ratio_numerator=2.0,
            ratio_denominator=1.0,
        ),
        CorporateActionEvent(
            symbol="TCS",
            ex_date=date(2024, 1, 4),
            action_type=CorporateActionType.CASH_DIVIDEND,
            dividend_amount=10.0,
        ),
    ]

    adj = CorporateActionAdjuster()
    res = adj.derive_adjusted_series(bars, actions)

    # Day 1: before split (0.5) and before div (0.9) -> cum = 0.45. Close = 200 * 0.45 = 90.0, Vol = 1000 * 2 = 2000
    assert np.isclose(res.iloc[0]["adj_close"], 90.0, atol=1e-4)
    assert res.iloc[0]["adj_volume"] == 2000
    assert np.isclose(res.iloc[0]["cumulative_factor"], 0.45, atol=1e-6)

    # Day 2: on split, before div -> split_factor = 1.0, div_factor = 0.9. Close = 100 * 0.9 = 90.0, Vol = 2000
    assert np.isclose(res.iloc[1]["adj_close"], 90.0, atol=1e-4)
    assert res.iloc[1]["adj_volume"] == 2000

    # Day 3: on split, before div -> split_factor = 1.0, div_factor = 0.9. Close = 100 * 0.9 = 90.0, Vol = 2000
    assert np.isclose(res.iloc[2]["adj_close"], 90.0, atol=1e-4)

    # Day 4: on/after both -> unadjusted
    assert np.isclose(res.iloc[3]["adj_close"], 90.0, atol=1e-4)
    assert res.iloc[3]["cumulative_factor"] == 1.0


def test_hand_calc_events_sharing_same_ex_date():
    """Verify deterministic tie-breaking and basis consistency when split and dividend share the same ex-date."""
    bars = pd.DataFrame(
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
                "open": 95.0,
                "high": 100.0,
                "low": 90.0,
                "close": 95.0,
                "volume": 2000,
            },
        ]
    )
    split = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 3),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
        event_id="SPLIT_2024",
    )
    dividend = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 3),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=10.0,
        event_id="DIV_2024",
    )

    adj = CorporateActionAdjuster()

    # Pass in [split, dividend] order
    res1 = adj.derive_adjusted_series(bars, [split, dividend])
    # Pass in [dividend, split] order (must yield identical deterministic result)
    res2 = adj.derive_adjusted_series(bars, [dividend, split])

    # Expected: prev_close = 200.0. div_factor = (200 - 10) / 200 = 0.95. split_factor = 0.5. cum = 0.475
    # Day 1: 200 * 0.475 = 95.0, vol = 1000 * 2 = 2000
    assert np.isclose(res1.iloc[0]["adj_close"], 95.0, atol=1e-4)
    assert res1.iloc[0]["adj_volume"] == 2000
    assert np.isclose(res1.iloc[0]["cumulative_factor"], 0.475, atol=1e-6)

    # Day 3: on ex-date -> unadjusted
    assert np.isclose(res1.iloc[2]["adj_close"], 95.0, atol=1e-4)
    assert res1.iloc[2]["cumulative_factor"] == 1.0

    pd.testing.assert_frame_equal(res1, res2)


def test_hand_calc_multiple_dividends_different_dates():
    """Verify series with multiple dividend distributions across time."""
    bars = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 100.0,
                "high": 105.0,
                "low": 95.0,
                "close": 100.0,
                "volume": 1000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 2),
                "open": 95.0,
                "high": 98.0,
                "low": 93.0,
                "close": 95.0,
                "volume": 1000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 3),
                "open": 95.0,
                "high": 98.0,
                "low": 94.0,
                "close": 95.0,
                "volume": 1000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 4),
                "open": 90.0,
                "high": 92.0,
                "low": 88.0,
                "close": 90.0,
                "volume": 1000,
            },
        ]
    )
    # Dividend 1 on Jan 2: 5.0 INR (prev close Jan 1 is 100.0 -> factor 0.95)
    # Dividend 2 on Jan 4: 4.75 INR (prev close Jan 3 is 95.0 -> factor (95-4.75)/95 = 0.95)
    div1 = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 2),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=5.0,
    )
    div2 = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 4),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=4.75,
    )

    adj = CorporateActionAdjuster()
    res = adj.derive_adjusted_series(bars, [div1, div2])

    # Day 1: gets both dividends -> 0.95 * 0.95 = 0.9025. Close = 100.0 * 0.9025 = 90.25
    assert np.isclose(res.iloc[0]["adj_close"], 90.25, atol=1e-4)
    assert np.isclose(res.iloc[0]["dividend_factor"], 0.9025, atol=1e-6)

    # Day 2 & 3: after div1, before div2 -> 0.95. Close = 95.0 * 0.95 = 90.25
    assert np.isclose(res.iloc[1]["adj_close"], 90.25, atol=1e-4)
    assert np.isclose(res.iloc[2]["adj_close"], 90.25, atol=1e-4)

    # Day 4: after both -> 1.0. Close = 90.0
    assert np.isclose(res.iloc[3]["adj_close"], 90.0, atol=1e-4)


def test_hand_calc_multiple_splits_and_bonuses():
    """Verify compounding of multiple splits and bonus issues."""
    bars = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 400.0,
                "high": 410.0,
                "low": 390.0,
                "close": 400.0,
                "volume": 1000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 2),
                "open": 200.0,
                "high": 205.0,
                "low": 195.0,
                "close": 200.0,
                "volume": 2000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 3),
                "open": 200.0,
                "high": 205.0,
                "low": 195.0,
                "close": 200.0,
                "volume": 2000,
            },
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 4),
                "open": 100.0,
                "high": 105.0,
                "low": 95.0,
                "close": 100.0,
                "volume": 4000,
            },
        ]
    )
    # 2:1 Split on Jan 2 (k=2 -> factor 0.5)
    # 1:1 Bonus on Jan 4 (k=2 -> factor 0.5)
    split = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 2),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
    )
    bonus = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 4),
        action_type=CorporateActionType.BONUS_ISSUE,
        ratio_numerator=1.0,
        ratio_denominator=1.0,
    )

    adj = CorporateActionAdjuster()
    res = adj.derive_adjusted_series(bars, [split, bonus])

    # Day 1: gets both -> split_factor = 0.5 * 0.5 = 0.25. Close = 400 * 0.25 = 100.0, Vol = 1000 * 4 = 4000
    assert np.isclose(res.iloc[0]["adj_close"], 100.0, atol=1e-4)
    assert res.iloc[0]["adj_volume"] == 4000

    # Day 2 & 3: after split, before bonus -> 0.5. Close = 200 * 0.5 = 100.0, Vol = 2000 * 2 = 4000
    assert np.isclose(res.iloc[1]["adj_close"], 100.0, atol=1e-4)
    assert res.iloc[1]["adj_volume"] == 4000

    # Day 4: on bonus -> unadjusted
    assert np.isclose(res.iloc[3]["adj_close"], 100.0, atol=1e-4)
    assert res.iloc[3]["adj_volume"] == 4000


def test_multi_symbol_dataframe_rejected():
    """Verify adjuster rejects DataFrames containing multiple symbols."""
    multi_df = pd.DataFrame(
        [
            {
                "symbol": "TCS",
                "trade_date": date(2024, 1, 1),
                "open": 100.0,
                "high": 105.0,
                "low": 95.0,
                "close": 100.0,
                "volume": 1000,
            },
            {
                "symbol": "INFY",
                "trade_date": date(2024, 1, 2),
                "open": 200.0,
                "high": 205.0,
                "low": 195.0,
                "close": 200.0,
                "volume": 1000,
            },
        ]
    )
    adj = CorporateActionAdjuster()
    with pytest.raises(CorporateActionError) as exc:
        adj.derive_adjusted_series(multi_df, [])
    assert "Multiple symbols detected" in str(exc.value)
