"""Raw snapshot archival storage module for NiftyLens.

Preserves unmodified data provider output prior to normalization and cleaning,
providing auditability, provenance, and deterministic reproduction.
"""

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass, is_dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from config.settings import get_settings
from niftylens.common.exceptions import DataQualityError, IngestionError
from niftylens.common.logger import sanitize_record
from niftylens.common.types import IngestionResult, IngestionStatus


def _snapshot_json_default(obj: Any) -> Any:
    """Helper serializer for objects in raw snapshot metadata or payloads."""
    if is_dataclass(obj) and not isinstance(obj, type):
        return asdict(obj)
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if hasattr(obj, "value"):
        return obj.value
    if hasattr(obj, "__dict__"):
        return obj.__dict__
    return str(obj)


@dataclass(frozen=True)
class RawSnapshotMetadata:
    """Audit and provenance metadata recorded for each raw snapshot."""

    schema_version: str
    snapshot_id: str
    provider: str
    symbol: str
    start_date: str
    end_date: str
    retrieved_at: str
    record_count: int
    is_synthetic: bool
    sha256_checksum: str
    file_path: str
    extra_metadata: dict[str, Any]


@dataclass
class RawSnapshot:
    """In-memory representation of an archived raw snapshot."""

    metadata: RawSnapshotMetadata
    data: pd.DataFrame

    def to_ingestion_result(self) -> IngestionResult:
        """Reconstruct an IngestionResult from this archived raw snapshot."""
        return IngestionResult(
            provider=self.metadata.provider,
            symbol=self.metadata.symbol,
            start_date=date.fromisoformat(self.metadata.start_date),
            end_date=date.fromisoformat(self.metadata.end_date),
            retrieved_at=datetime.fromisoformat(self.metadata.retrieved_at),
            status=IngestionStatus.SUCCESS if not self.data.empty else IngestionStatus.EMPTY,
            record_count=self.metadata.record_count,
            data=self.data.copy(),
            is_synthetic=self.metadata.is_synthetic,
            metadata=self.metadata.extra_metadata,
        )


class RawSnapshotStore:
    """Manages writing, reading, and checksum verification of raw historical snapshots."""

    SCHEMA_VERSION = "1.0"

    def __init__(self, base_dir: Path | None = None) -> None:
        """Initialize snapshot store with target storage directory.

        Args:
            base_dir: Directory where snapshots will be saved. Defaults to
                      settings.raw_data_dir.
        """
        self.base_dir = Path(base_dir or get_settings().raw_data_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _generate_filename(
        self, provider: str, symbol: str, start_date: date, end_date: date, snapshot_id: str
    ) -> str:
        """Generate safe, deterministic filename for a snapshot."""
        safe_provider = "".join(c for c in provider if c.isalnum() or c in ("-", "_")).lower()
        safe_symbol = "".join(c for c in symbol if c.isalnum() or c in ("-", "_")).upper()
        return f"{safe_provider}_{safe_symbol}_{start_date.isoformat()}_{end_date.isoformat()}_{snapshot_id}.json"

    def save(self, result: IngestionResult) -> RawSnapshot:
        """Archive an IngestionResult as a serialized JSON snapshot with SHA-256 verification.

        Args:
            result: The IngestionResult returned by a BaseDataSourceAdapter.

        Returns:
            RawSnapshot containing metadata, SHA-256 checksum, and data.

        Raises:
            IngestionError: If serialization fails or file conflict occurs.
        """
        snapshot_id = uuid.uuid4().hex[:12]
        filename = self._generate_filename(
            provider=result.provider,
            symbol=result.symbol,
            start_date=result.start_date,
            end_date=result.end_date,
            snapshot_id=snapshot_id,
        )
        file_path = self.base_dir / filename

        if file_path.exists():
            raise IngestionError(
                f"Snapshot file collision: '{file_path.name}' already exists. Refusing to overwrite silently.",
                details={"file_path": str(file_path)},
            )

        # Convert DataFrame records to serializable dicts
        records = []
        if not result.data.empty:
            df = result.data.copy()
            # Convert dates and datetimes to ISO strings
            for col in df.columns:
                if pd.api.types.is_datetime64_any_dtype(df[col]):
                    df[col] = df[col].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                elif (
                    df[col].dtype == object
                    and len(df) > 0
                    and isinstance(df[col].iloc[0], (date, datetime))
                ):
                    df[col] = df[col].apply(lambda v: v.isoformat() if v is not None else None)
            records = df.to_dict(orient="records")

        # Sanitize metadata to guarantee no secrets are persisted
        clean_metadata = sanitize_record(result.metadata or {})

        payload: dict[str, Any] = {
            "schema_version": self.SCHEMA_VERSION,
            "snapshot_id": snapshot_id,
            "provider": result.provider,
            "symbol": result.symbol,
            "start_date": result.start_date.isoformat(),
            "end_date": result.end_date.isoformat(),
            "retrieved_at": result.retrieved_at.isoformat(),
            "record_count": len(records),
            "is_synthetic": result.is_synthetic,
            "extra_metadata": clean_metadata,
            "records": records,
        }

        try:
            # Deterministic serialization with sorted keys
            serialized_bytes = json.dumps(
                payload, indent=2, sort_keys=True, default=_snapshot_json_default
            ).encode("utf-8")
            checksum = hashlib.sha256(serialized_bytes).hexdigest()

            # Atomic write
            temp_path = file_path.with_suffix(".tmp")
            temp_path.write_bytes(serialized_bytes)
            temp_path.replace(file_path)
        except Exception as exc:
            raise IngestionError(
                f"Failed to serialize and write raw snapshot: {exc}",
                details={"target_file": str(file_path)},
            ) from exc

        metadata = RawSnapshotMetadata(
            schema_version=self.SCHEMA_VERSION,
            snapshot_id=snapshot_id,
            provider=result.provider,
            symbol=result.symbol,
            start_date=result.start_date.isoformat(),
            end_date=result.end_date.isoformat(),
            retrieved_at=result.retrieved_at.isoformat(),
            record_count=len(records),
            is_synthetic=result.is_synthetic,
            sha256_checksum=checksum,
            file_path=str(file_path),
            extra_metadata=clean_metadata,
        )

        return RawSnapshot(metadata=metadata, data=result.data.copy())

    def load(self, file_path: Path | str, expected_checksum: str | None = None) -> RawSnapshot:
        """Load and verify a raw snapshot from disk.

        Args:
            file_path: Path to the snapshot JSON file.
            expected_checksum: Optional expected SHA-256 hash. If provided and
                               the file content differs, DataQualityError is raised.

        Returns:
            RawSnapshot reconstructed from file.

        Raises:
            IngestionError: If file not found or malformed JSON.
            DataQualityError: If expected_checksum does not match file content hash.
        """
        path = Path(file_path)
        if not path.is_file():
            # Check if file_path was passed as snapshot filename inside base_dir
            candidate = self.base_dir / path.name
            if candidate.is_file():
                path = candidate
            else:
                raise IngestionError(f"Snapshot file not found at: '{file_path}'")

        try:
            content_bytes = path.read_bytes()
            computed_checksum = hashlib.sha256(content_bytes).hexdigest()
            if expected_checksum and computed_checksum.lower() != expected_checksum.lower():
                raise DataQualityError(
                    f"Snapshot checksum mismatch for '{path}'. "
                    f"Expected: {expected_checksum}, Computed: {computed_checksum}"
                )
            payload = json.loads(content_bytes.decode("utf-8"))
        except DataQualityError:
            raise
        except Exception as exc:
            raise IngestionError(f"Failed to read/parse snapshot at '{path}': {exc}") from exc

        # Reconstruct DataFrame
        records = payload.get("records", [])
        if records:
            df = pd.DataFrame(records)
            if "trade_date" in df.columns:
                df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
            if "retrieved_at" in df.columns:
                df["retrieved_at"] = pd.to_datetime(df["retrieved_at"]).dt.tz_localize(None)
                df["retrieved_at"] = [dt.replace(tzinfo=UTC) for dt in df["retrieved_at"]]
        else:
            df = pd.DataFrame()

        metadata = RawSnapshotMetadata(
            schema_version=payload.get("schema_version", self.SCHEMA_VERSION),
            snapshot_id=payload["snapshot_id"],
            provider=payload["provider"],
            symbol=payload["symbol"],
            start_date=payload["start_date"],
            end_date=payload["end_date"],
            retrieved_at=payload["retrieved_at"],
            record_count=payload["record_count"],
            is_synthetic=payload.get("is_synthetic", False),
            sha256_checksum=computed_checksum,
            file_path=str(path),
            extra_metadata=payload.get("extra_metadata", {}),
        )

        return RawSnapshot(metadata=metadata, data=df)

    def verify_checksum(self, file_path: Path | str, expected_checksum: str) -> bool:
        """Verify that a snapshot file matches an expected SHA-256 hash."""
        path = Path(file_path)
        if not path.exists():
            return False
        computed = hashlib.sha256(path.read_bytes()).hexdigest()
        return computed.lower() == expected_checksum.lower()
