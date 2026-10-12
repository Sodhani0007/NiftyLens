"""Database connection, engine configuration, and session factory module."""

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from config.settings import get_settings
from niftylens.common.exceptions import DatabaseConnectionError


class Base(DeclarativeBase):
    """SQLAlchemy 2.0 declarative base for all NiftyLens ORM entities."""

    pass


def create_db_engine(database_url: str | None = None, echo: bool = False) -> Engine:
    """Create and configure a SQLAlchemy 2.x Engine.

    Args:
        database_url: Optional database URL. If omitted, loaded from application settings.
        echo: If True, logs executed SQL queries.

    Returns:
        Engine instance.

    Raises:
        DatabaseConnectionError: If URL format is invalid or engine creation fails.
    """
    url = database_url or get_settings().database_url

    try:
        if url.startswith("sqlite"):
            # Handle relative SQLite path parent directory creation
            if "///" in url:
                raw_path = url.split("///", 1)[1]
                if raw_path and raw_path != ":memory:":
                    db_file = Path(raw_path)
                    db_file.parent.mkdir(parents=True, exist_ok=True)

            engine = create_engine(
                url,
                echo=echo,
                connect_args={"check_same_thread": False},
            )
        elif url.startswith("postgresql"):
            engine = create_engine(
                url,
                echo=echo,
                pool_pre_ping=True,
                pool_size=10,
                max_overflow=20,
            )
        else:
            raise DatabaseConnectionError(
                f"Unsupported database dialect in URL: '{url}'. "
                "Only 'sqlite' and 'postgresql' are supported."
            )
        return engine
    except Exception as exc:
        raise DatabaseConnectionError(
            f"Failed to create database engine for '{url}': {exc}",
            details={"database_url": url},
        ) from exc


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    """Create a thread-safe sessionmaker factory for the given engine."""
    eng = engine or create_db_engine()
    return sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)


def verify_database_connection(engine: Engine) -> bool:
    """Verify that the database is reachable by executing a lightweight query.

    Args:
        engine: SQLAlchemy Engine instance.

    Returns:
        True if connection succeeded.

    Raises:
        DatabaseConnectionError: If connection fails or times out.
    """
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError as exc:
        raise DatabaseConnectionError(
            f"Database connectivity check failed for engine '{engine.url}': {exc}",
            details={"dialect": engine.dialect.name},
        ) from exc


@contextmanager
def get_db_session(
    session_factory: sessionmaker[Session] | None = None,
) -> Generator[Session, None, None]:
    """Context manager providing a transactional database session."""
    factory = session_factory or get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
