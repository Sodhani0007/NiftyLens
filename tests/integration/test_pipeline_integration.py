"""Integration test verifying end-to-end ingestion, normalization, validation, and storage connectivity."""

from datetime import date

from sqlalchemy import text

from niftylens.adapters.synthetic import SyntheticAdapter
from niftylens.common.types import IngestionStatus
from niftylens.etl.contracts import validate_canonical_dataframe
from niftylens.etl.normalizer import MarketDataNormalizer
from niftylens.storage.database import (
    create_db_engine,
    get_db_session,
    get_session_factory,
    verify_database_connection,
)


def test_end_to_end_synthetic_to_db_flow():
    """Verify flow: Synthetic Ingestion -> Normalization -> Contract Validation -> Storage."""
    # 1. Ingestion
    adapter = SyntheticAdapter(seed=777)
    start_date = date(2024, 1, 1)
    end_date = date(2024, 1, 15)

    ingest_result = adapter.fetch_daily_bars("RELIANCE", start_date, end_date)
    assert ingest_result.status == IngestionStatus.SUCCESS
    assert ingest_result.record_count > 0

    # 2. Normalization
    normalized_df = MarketDataNormalizer.normalize_daily_bars(
        ingest_result.data,
        source_name=ingest_result.provider,
        retrieved_at=ingest_result.retrieved_at,
    )
    assert len(normalized_df) == ingest_result.record_count

    # 3. Contract Validation
    validate_canonical_dataframe(normalized_df)

    # 4. Storage Integration (SQLite in-memory)
    engine = create_db_engine("sqlite:///:memory:")
    try:
        assert verify_database_connection(engine) is True
        session_factory = get_session_factory(engine)
        with get_db_session(session_factory) as session:
            # Simulate inserting an ingestion audit tracking row
            session.execute(
                text(
                    "CREATE TABLE ingestion_audit ("
                    "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    "  provider TEXT,"
                    "  symbol TEXT,"
                    "  record_count INTEGER,"
                    "  status TEXT"
                    ")"
                )
            )
            session.execute(
                text(
                    "INSERT INTO ingestion_audit (provider, symbol, record_count, status) "
                    "VALUES (:provider, :symbol, :record_count, :status)"
                ),
                {
                    "provider": ingest_result.provider,
                    "symbol": ingest_result.symbol,
                    "record_count": ingest_result.record_count,
                    "status": ingest_result.status.value,
                },
            )
            count = session.execute(text("SELECT count(*) FROM ingestion_audit")).scalar()
            assert count == 1
    finally:
        engine.dispose()
