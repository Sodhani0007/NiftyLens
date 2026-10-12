"""Static synthetic fixtures generator and loader for testing."""

from datetime import date
from pathlib import Path

from niftylens.adapters.synthetic import SyntheticAdapter


def generate_static_fixtures(output_dir: Path) -> Path:
    """Generate and save static synthetic daily bars fixture to disk."""
    output_dir.mkdir(parents=True, exist_ok=True)
    adapter = SyntheticAdapter(seed=42)
    result = adapter.fetch_daily_bars("TCS", date(2024, 1, 1), date(2024, 1, 31), seed=42)

    fixture_file = output_dir / "synthetic_tcs_jan2024.parquet"
    result.data.to_parquet(fixture_file)
    return fixture_file
