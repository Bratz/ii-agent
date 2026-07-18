"""Alembic environment configuration.

Reads PostgreSQL connection settings from .env and runs migrations
against the ``memory`` and ``spinedb`` schemas in the database.
"""

import sys
from pathlib import Path
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool, text
from dotenv import load_dotenv

# Ensure ii-agent/ is on sys.path so `from src.ii_agent...` imports resolve
# env.py -> migrations/ -> db/ -> ii_agent/ -> src/ -> ii-agent/
II_AGENT_ROOT = Path(__file__).resolve().parents[4]  # ii-agent/
sys.path.insert(0, str(II_AGENT_ROOT))

# Load .env from ii-agent/ root (try project root first, then parent)
_env_path = II_AGENT_ROOT / ".env"
if not _env_path.exists():
    _env_path = II_AGENT_ROOT.parent / ".env"
load_dotenv(_env_path)

from src.ii_agent.db.connection import get_pg_url
from src.ii_agent.db.pg_models import Base

# Alembic Config object
config = context.config

# Set the URL dynamically
config.set_main_option("sqlalchemy.url", get_pg_url())

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (SQL script generation)."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=True,
        version_table_schema="memory",
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode (connected to the database)."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        # Ensure schemas and extensions exist before running migrations
        connection.execute(text("CREATE SCHEMA IF NOT EXISTS memory"))
        connection.execute(text("CREATE SCHEMA IF NOT EXISTS spinedb"))
        try:
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        except Exception:
            pass  # pgvector may not be installed
        try:
            connection.execute(text('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"'))
        except Exception:
            pass
        connection.commit()

        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
            version_table_schema="memory",
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
