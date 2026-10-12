"""Shared pytest fixtures for NiftyLens test suite."""

from datetime import date

import pytest
from sqlalchemy import Engine

from config.settings import Settings
from niftylens.adapters.synthetic import SyntheticAdapter
from niftylens.storage.database import create_db_engine


@pytest.fixture
def test_settings() -> Settings:
    """Fixture providing isolated test settings."""
    return Settings(
        app_env="testing",
        database_url="sqlite:///:memory:",
        log_level="DEBUG",
        default_data_provider="SYNTHETIC",
    )


@pytest.fixture
def memory_db_engine() -> Engine:
    """Fixture providing an in-memory SQLite SQLAlchemy engine."""
    return create_db_engine("sqlite:///:memory:")


@pytest.fixture
def synthetic_adapter() -> SyntheticAdapter:
    """Fixture providing a deterministic SyntheticAdapter."""
    return SyntheticAdapter(seed=42)


@pytest.fixture
def standard_date_range() -> tuple[date, date]:
    """Standard 1-month test date range."""
    return date(2024, 1, 1), date(2024, 1, 31)
