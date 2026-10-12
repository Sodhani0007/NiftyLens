"""Data normalizer for converting raw provider data into canonical structure."""

from datetime import UTC, datetime

import pandas as pd

from niftylens.common.exceptions import DataQualityError, IngestionError
from niftylens.etl.contracts import CANONICAL_COLUMNS, validate_canonical_dataframe


class MarketDataNormalizer:
    """Normalizes raw market provider data to the canonical OHLCV schema."""

    @staticmethod
    def normalize_daily_bars(
        raw_df: pd.DataFrame,
        source_name: str = "SYNTHETIC",
        retrieved_at: datetime | None = None,
    ) -> pd.DataFrame:
        """Standardize a provider's raw daily bars DataFrame into canonical form.

        Args:
            raw_df: Raw DataFrame from adapter.
            source_name: Identifier for the data source.
            retrieved_at: UTC timestamp of ingestion.

        Returns:
            Standardized, validated canonical DataFrame.

        Raises:
            IngestionError: If the input is empty or cannot be normalized.
            DataQualityError: If normalized data fails contract invariants.
        """
        if raw_df is None or raw_df.empty:
            raise IngestionError(f"Cannot normalize empty or None DataFrame from {source_name}")

        df = raw_df.copy()
        ts = retrieved_at or datetime.now(UTC)

        # Standardize column names to lower case
        df.columns = [str(c).strip().lower() for c in df.columns]

        # 1. Symbol normalization
        if "symbol" in df.columns:
            df["symbol"] = df["symbol"].astype(str).str.strip().str.upper()

        # 2. Date normalization
        if "trade_date" in df.columns:
            df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
        elif "date" in df.columns:
            df["trade_date"] = pd.to_datetime(df["date"]).dt.date
        else:
            raise IngestionError("Source data lacks 'trade_date' or 'date' column")

        # 3. Numeric price and volume coercion
        for col in ["open", "high", "low", "close"]:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce").round(2)
            else:
                raise IngestionError(f"Mandatory price column '{col}' missing from source data")

        if "volume" in df.columns:
            df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0).astype(int)
        else:
            raise IngestionError("Mandatory 'volume' column missing from source data")

        # 4. Source and timestamp audit fields
        df["source"] = source_name
        df["retrieved_at"] = ts

        # 5. Optional columns (turnover, vwap)
        for opt_col in ["turnover", "vwap"]:
            if opt_col in df.columns:
                df[opt_col] = pd.to_numeric(df[opt_col], errors="coerce").round(2)

        # Filter and order columns according to canonical schema + existing optional fields
        selected_cols = [c for c in CANONICAL_COLUMNS if c in df.columns]
        for opt in ["turnover", "vwap"]:
            if opt in df.columns:
                selected_cols.append(opt)

        normalized_df = df[selected_cols].sort_values("trade_date").reset_index(drop=True)

        # Check for duplicate trade dates
        if normalized_df["trade_date"].duplicated().any():
            dup_dates = normalized_df[normalized_df["trade_date"].duplicated()][
                "trade_date"
            ].tolist()
            raise DataQualityError(
                f"Duplicate trade dates detected in raw data: {dup_dates}",
                details={"duplicate_dates": dup_dates},
            )

        # Run strict contract validation
        validate_canonical_dataframe(normalized_df)

        return normalized_df

    # Convenience alias
    normalize = normalize_daily_bars
