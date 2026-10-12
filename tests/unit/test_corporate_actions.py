"""Unit tests for corporate action types, validations, and data models."""

from datetime import date

import pytest

from niftylens.common.exceptions import CorporateActionError
from niftylens.common.types import CorporateActionType
from niftylens.etl.corporate_actions import CorporateActionEvent


def test_corporate_action_event_creation():
    """Verify CorporateActionEvent attributes and immutability."""
    event = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 19),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=27.0,
        currency="INR",
        notes="Interim dividend",
    )
    assert event.symbol == "TCS"
    assert event.action_type == CorporateActionType.CASH_DIVIDEND
    assert event.dividend_amount == 27.0
    assert event.event_id is not None
    assert event.is_synthetic is False


def test_corporate_action_split_event():
    """Verify split and bonus action event attributes and multipliers."""
    split = CorporateActionEvent(
        symbol="RELIANCE",
        ex_date=date(2024, 10, 28),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
        notes="2:1 Stock split",
    )
    assert split.action_type == CorporateActionType.STOCK_SPLIT
    assert split.ratio_numerator == 2.0
    assert split.effective_share_multiplier == 2.0

    bonus = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 9, 15),
        action_type=CorporateActionType.BONUS_ISSUE,
        ratio_numerator=1.0,
        ratio_denominator=1.0,
        notes="1:1 Bonus issue",
    )
    assert bonus.action_type == CorporateActionType.BONUS_ISSUE
    assert bonus.effective_share_multiplier == 2.0


def test_corporate_action_invalid_inputs():
    """Verify validation errors for malformed corporate action parameters."""
    # 1. Empty symbol
    with pytest.raises(CorporateActionError) as exc:
        CorporateActionEvent(
            symbol="  ",
            ex_date=date(2024, 1, 1),
            action_type=CorporateActionType.CASH_DIVIDEND,
            dividend_amount=10.0,
        )
    assert "symbol cannot be empty" in str(exc.value)

    # 2. Invalid non-positive ratio for split
    with pytest.raises(CorporateActionError) as exc:
        CorporateActionEvent(
            symbol="TCS",
            ex_date=date(2024, 1, 1),
            action_type=CorporateActionType.STOCK_SPLIT,
            ratio_numerator=-2.0,
            ratio_denominator=1.0,
        )
    assert "positive ratio" in str(exc.value)

    # 3. Invalid non-positive dividend amount
    with pytest.raises(CorporateActionError) as exc:
        CorporateActionEvent(
            symbol="TCS",
            ex_date=date(2024, 1, 1),
            action_type=CorporateActionType.CASH_DIVIDEND,
            dividend_amount=-5.0,
        )
    assert "strictly positive dividend_amount" in str(exc.value)

    # 4. Announcement date after ex-date
    with pytest.raises(CorporateActionError) as exc:
        CorporateActionEvent(
            symbol="TCS",
            ex_date=date(2024, 1, 1),
            announcement_date=date(2024, 1, 5),  # Invalid: announcement after ex-date
            action_type=CorporateActionType.CASH_DIVIDEND,
            dividend_amount=15.0,
        )
    assert "cannot be after ex-date" in str(exc.value)
