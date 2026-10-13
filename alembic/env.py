"""Alembic environment configuration script for NiftyLens."""

import os
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import engine_from_config, pool

from alembic import context
from config.settings import get_settings
from niftylens.storage.models import Base

# Alembic Config object
config = context.config

# Interpret the config file for Python logging
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set model metadata for autogenerate support
target_metadata = Base.metadata

# Determine sqlalchemy.url:
# Precedence:
# 1. Explicit command-line -x db_url=...
# 2. Environment variable DATABASE_URL (explicitly overrides alembic.ini)
# 3. sqlalchemy.url from alembic config / alembic.ini
# 4. Application settings (Settings().database_url)
cmd_x_args = context.get_x_argument(as_dictionary=True)
x_db_url = cmd_x_args.get("db_url") if cmd_x_args else None
env_db_url = os.environ.get("DATABASE_URL")

if x_db_url and x_db_url.strip():
    selected_url = x_db_url.strip()
elif env_db_url and env_db_url.strip():
    selected_url = env_db_url.strip()
elif config.get_main_option("sqlalchemy.url"):
    selected_url = config.get_main_option("sqlalchemy.url")
else:
    settings = get_settings()
    selected_url = settings.database_url

# For SQLite URLs, resolve relative paths to canonical absolute paths
# and ensure the parent directory exists to prevent working directory drift
if selected_url.startswith("sqlite:///"):
    sqlite_raw_path = selected_url.replace("sqlite:///", "", 1)
    if sqlite_raw_path and not sqlite_raw_path.startswith(":memory:"):
        path_obj = Path(sqlite_raw_path).resolve()
        path_obj.parent.mkdir(parents=True, exist_ok=True)
        selected_url = f"sqlite:///{path_obj.as_posix()}"

config.set_main_option("sqlalchemy.url", selected_url)


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
