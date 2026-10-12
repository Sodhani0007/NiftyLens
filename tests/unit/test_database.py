"""Unit tests for database engine configuration and SQLite connectivity."""

from pathlib import Path

import pytest
from sqlalchemy import text

from niftylens.common.exceptions import DatabaseConnectionError
from niftylens.storage.database import (
    create_db_engine,
    get_db_session,
    get_session_factory,
    verify_database_connection,
)


def test_sqlite_in_memory_engine():
    """Verify SQLite in-memory engine creation and basic connectivity."""
    engine = create_db_engine("sqlite:///:memory:")
    try:
        assert engine.dialect.name == "sqlite"
        assert verify_database_connection(engine) is True
    finally:
        engine.dispose()


def test_sqlite_file_engine_creates_directory(tmp_path: Path):
    """Verify SQLite file engine automatically creates parent directories."""
    db_file = tmp_path / "subdir" / "test.db"
    engine = create_db_engine(f"sqlite:///{db_file}")
    try:
        assert db_file.parent.exists()
        assert verify_database_connection(engine) is True
    finally:
        engine.dispose()


def test_unsupported_database_dialect():
    """Verify DatabaseConnectionError is raised for unsupported dialect."""
    with pytest.raises(DatabaseConnectionError) as exc_info:
        create_db_engine("oracle://user:pass@localhost/xe")
    assert "Unsupported database dialect" in str(exc_info.value)


def test_session_lifecycle_with_sqlite():
    """Verify sessionmaker and session context manager transaction execution."""
    engine = create_db_engine("sqlite:///:memory:")
    try:
        session_factory = get_session_factory(engine)
        with get_db_session(session_factory) as session:
            result = session.execute(text("SELECT 42 AS val")).scalar()
            assert result == 42
    finally:
        engine.dispose()


def test_verify_database_connection_failure():
    """Verify DatabaseConnectionError when connection verification fails."""
    # Point to a closed or invalid SQLite URI format
    with pytest.raises(DatabaseConnectionError):
        # Passing an invalid dialect or malformed configuration
        engine = create_db_engine("sqlite:////non_existent_drive_XYZ:/invalid.db")
        try:
            verify_database_connection(engine)
        finally:
            engine.dispose()
