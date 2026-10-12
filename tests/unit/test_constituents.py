"""Unit tests for PointInTimeUniverseManager and constituent survivorship-bias handling."""

from datetime import date

from niftylens.screening.constituents import (
    ConstituentMembershipRecord,
    PointInTimeUniverseManager,
    UniverseType,
)


def test_point_in_time_effective_dating():
    records = [
        # RELIANCE was added in 2000 and has no exit
        ConstituentMembershipRecord(
            index_symbol="NIFTY_50",
            symbol="RELIANCE",
            effective_from=date(2000, 1, 1),
            effective_to=None,
        ),
        # TATAMOTORS was removed on 2021-03-31
        ConstituentMembershipRecord(
            index_symbol="NIFTY_50",
            symbol="TATAMOTORS",
            effective_from=date(2010, 1, 1),
            effective_to=date(2021, 3, 31),
            exclusion_reason="Semi-annual index rebalance exclusion",
        ),
        # ZOMATO was added on 2023-09-29
        ConstituentMembershipRecord(
            index_symbol="NIFTY_50",
            symbol="ZOMATO",
            effective_from=date(2023, 9, 29),
            effective_to=None,
            inclusion_reason="Inclusion during semi-annual rebalance",
        ),
    ]

    manager = PointInTimeUniverseManager(records=records)

    # Historical membership check
    assert manager.has_historical_membership("NIFTY_50") is True
    assert manager.has_historical_membership("NIFTY_BANK") is False

    # As of 2020-01-01: RELIANCE and TATAMOTORS should be active; ZOMATO not yet added
    active_2020 = manager.get_constituents(index_symbol="NIFTY_50", as_of_date=date(2020, 1, 1))
    assert sorted(active_2020) == ["RELIANCE", "TATAMOTORS"]

    # As of 2022-01-01: TATAMOTORS exited, ZOMATO not yet added -> only RELIANCE
    active_2022 = manager.get_constituents(index_symbol="NIFTY_50", as_of_date=date(2022, 1, 1))
    assert active_2022 == ["RELIANCE"]

    # As of 2024-01-01: RELIANCE and ZOMATO are active; TATAMOTORS excluded
    active_2024 = manager.get_constituents(index_symbol="NIFTY_50", as_of_date=date(2024, 1, 1))
    assert sorted(active_2024) == ["RELIANCE", "ZOMATO"]


def test_membership_record_activity_evaluation():
    rec = ConstituentMembershipRecord(
        index_symbol="NIFTY_50",
        symbol="INFY",
        effective_from=date(2020, 1, 1),
        effective_to=date(2023, 12, 31),
    )
    assert rec.is_active_on(date(2019, 12, 31)) is False
    assert rec.is_active_on(date(2020, 1, 1)) is True
    assert rec.is_active_on(date(2022, 6, 15)) is True
    assert rec.is_active_on(date(2023, 12, 31)) is True
    assert rec.is_active_on(date(2024, 1, 1)) is False


def test_survivorship_bias_warning():
    fixed_warn = PointInTimeUniverseManager.get_survivorship_bias_warning(
        UniverseType.STATIC_FIXED_UNIVERSE
    )
    pit_warn = PointInTimeUniverseManager.get_survivorship_bias_warning(
        UniverseType.POINT_IN_TIME_DYNAMIC
    )

    assert "SURVIVORSHIP BIAS WARNING" in fixed_warn
    assert "POINT-IN-TIME UNIVERSE" in pit_warn
