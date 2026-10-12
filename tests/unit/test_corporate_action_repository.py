"""Unit tests for CorporateActionRepository."""

from datetime import date

import pytest

from niftylens.common.types import CorporateActionType
from niftylens.etl.corporate_actions import CorporateActionEvent
from niftylens.storage.database import Base, create_db_engine, get_session_factory
from niftylens.storage.repository import CorporateActionRepository


@pytest.fixture
def session_factory(tmp_path):
    """Provide a clean SQLite database sessionmaker."""
    db_file = tmp_path / "corp_action_repo_test.db"
    engine = create_db_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)
    try:
        yield factory
    finally:
        engine.dispose()


def test_upsert_and_get_actions(session_factory):
    """Test upserting corporate actions and retrieving them."""
    event1 = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 1, 15),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=27.5,
        currency="INR",
        notes="Interim Dividend",
    )
    event2 = CorporateActionEvent(
        symbol="TCS",
        ex_date=date(2024, 5, 20),
        action_type=CorporateActionType.STOCK_SPLIT,
        ratio_numerator=2.0,
        ratio_denominator=1.0,
        notes="2:1 Stock Split",
    )
    event3 = CorporateActionEvent(
        symbol="INFY",
        ex_date=date(2024, 2, 10),
        action_type=CorporateActionType.BONUS_ISSUE,
        ratio_numerator=1.0,
        ratio_denominator=1.0,
    )

    with session_factory() as session:
        repo = CorporateActionRepository(session)
        # Bulk upsert
        count = repo.upsert_actions([event1, event2, event3])
        assert count == 3
        session.commit()

    with session_factory() as session:
        repo = CorporateActionRepository(session)
        # Query all TCS actions
        tcs_actions = repo.get_actions(symbol="TCS")
        assert len(tcs_actions) == 2
        assert tcs_actions[0].ex_date == date(2024, 1, 15)
        assert tcs_actions[0].dividend_amount == 27.5
        assert tcs_actions[1].ex_date == date(2024, 5, 20)
        assert tcs_actions[1].ratio_numerator == 2.0

        # Query with point-in-time as_of_date
        pit_actions = repo.get_actions(symbol="TCS", as_of_date=date(2024, 3, 1))
        assert len(pit_actions) == 1
        assert pit_actions[0].action_type == CorporateActionType.CASH_DIVIDEND

        # Query by action_type
        split_actions = repo.get_actions(symbol="TCS", action_type=CorporateActionType.STOCK_SPLIT)
        assert len(split_actions) == 1
        assert split_actions[0].ratio_numerator == 2.0


def test_upsert_existing_action_updates_record(session_factory):
    """Test that upserting with an existing event_id updates the record."""
    event = CorporateActionEvent(
        symbol="RELIANCE",
        ex_date=date(2024, 10, 28),
        action_type=CorporateActionType.BONUS_ISSUE,
        ratio_numerator=1.0,
        ratio_denominator=1.0,
        event_id="REL_BONUS_2024",
        notes="Original Note",
    )
    with session_factory() as session:
        repo = CorporateActionRepository(session)
        repo.upsert_action(event)
        session.commit()

    updated_event = CorporateActionEvent(
        symbol="RELIANCE",
        ex_date=date(2024, 10, 28),
        action_type=CorporateActionType.BONUS_ISSUE,
        ratio_numerator=1.0,
        ratio_denominator=1.0,
        event_id="REL_BONUS_2024",
        notes="Updated Note",
    )
    with session_factory() as session:
        repo = CorporateActionRepository(session)
        repo.upsert_action(updated_event)
        session.commit()

    with session_factory() as session:
        repo = CorporateActionRepository(session)
        actions = repo.get_actions(symbol="RELIANCE")
        assert len(actions) == 1
        assert actions[0].notes == "Updated Note"


def test_delete_action(session_factory):
    """Test deleting an action by event_id."""
    event = CorporateActionEvent(
        symbol="HDFCBANK",
        ex_date=date(2024, 6, 1),
        action_type=CorporateActionType.CASH_DIVIDEND,
        dividend_amount=19.5,
        event_id="HDFC_DIV_2024",
    )
    with session_factory() as session:
        repo = CorporateActionRepository(session)
        repo.upsert_action(event)
        session.commit()

    with session_factory() as session:
        repo = CorporateActionRepository(session)
        assert len(repo.get_actions(symbol="HDFCBANK")) == 1

        deleted = repo.delete_action("HDFC_DIV_2024")
        assert deleted is True
        session.commit()

    with session_factory() as session:
        repo = CorporateActionRepository(session)
        assert len(repo.get_actions(symbol="HDFCBANK")) == 0

        # Non-existent ID returns False
        assert repo.delete_action("NON_EXISTENT") is False


def test_to_model_missing_event_id_raises():
    """Test that _to_model raises if event_id is somehow missing."""
    engine = create_db_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)
    with factory() as session:
        repo = CorporateActionRepository(session)
        event = CorporateActionEvent(
            symbol="INFY",
            ex_date=date(2024, 1, 1),
            action_type=CorporateActionType.STOCK_SPLIT,
            ratio_numerator=2.0,
            ratio_denominator=1.0,
        )
        object.__setattr__(event, "event_id", None)
        with pytest.raises(ValueError):
            repo._to_model(event)
    engine.dispose()
