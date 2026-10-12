"""Application configuration settings module using Pydantic Settings."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """NiftyLens application settings and configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Core environment
    app_env: Literal["development", "testing", "production"] = Field(
        default="development",
        description="Execution environment for NiftyLens",
    )

    # Storage
    database_url: str = Field(
        default="sqlite:///./data/niftylens.db",
        description="Database connection URL (SQLite for local/test, PostgreSQL for prod)",
    )

    # Logging
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        description="Logging level",
    )

    # Local storage directories
    data_dir: Path = Field(
        default=Path("./data"),
        description="Base directory for local data persistence and caches",
    )

    # Data Provider configuration
    default_data_provider: str = Field(
        default="SYNTHETIC",
        description="Default market data provider identifier",
    )
    yahoo_timeout: float = Field(
        default=15.0,
        description="Timeout in seconds for Yahoo Finance market data requests",
    )

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, v: str) -> str:
        """Ensure database URL is using a supported scheme."""
        v = v.strip()
        if not (v.startswith("sqlite") or v.startswith("postgresql")):
            raise ValueError(
                f"Unsupported database URL scheme in '{v}'. "
                "Only 'sqlite' and 'postgresql' dialects are supported."
            )
        return v

    @property
    def raw_data_dir(self) -> Path:
        """Path for raw, untouched market data snapshots."""
        return self.data_dir / "raw"

    @property
    def fixtures_dir(self) -> Path:
        """Path for static synthetic fixtures."""
        return self.data_dir / "fixtures"

    def ensure_directories(self) -> None:
        """Ensure required local data directories exist."""
        self.raw_data_dir.mkdir(parents=True, exist_ok=True)
        self.fixtures_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Retrieve cached application settings instance."""
    settings = Settings()
    settings.ensure_directories()
    return settings
