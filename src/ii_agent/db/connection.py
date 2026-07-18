"""PostgreSQL connection factory for the memory persistence layer.

Builds connection URLs from .env PG_* variables and provides a singleton
engine with connection pooling.
"""

import os
import logging
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker, Session

# Resolve .env: try project root (ii-agent/) first, then parent (awsbancs-mcp-server/)
# connection.py -> db/ -> ii_agent/ -> src/ -> ii-agent/  (parents[3])
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_ENV_PATH = _PROJECT_ROOT / ".env"
if not _ENV_PATH.exists():
    _ENV_PATH = _PROJECT_ROOT.parent / ".env"
load_dotenv(_ENV_PATH)

logger = logging.getLogger(__name__)

_engine: Optional[Engine] = None
_session_factory: Optional[sessionmaker] = None


def get_pg_url() -> str:
    """Build a PostgreSQL connection URL from environment variables."""
    host = os.getenv("PG_HOST", "localhost")
    port = os.getenv("PG_PORT", "5432")
    database = os.getenv("PG_DATABASE", "spinedb")
    user = os.getenv("PG_USER", "postgres")
    password = os.getenv("PG_PASSWORD", "")
    ssl = os.getenv("PG_SSL", "prefer")

    url = f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{database}"
    if ssl and ssl != "disable":
        url += f"?sslmode={ssl}"
    return url


def create_pg_engine(url: Optional[str] = None) -> Engine:
    """Create a SQLAlchemy engine with connection pooling.

    Args:
        url: Optional override for the connection URL.

    Returns:
        A configured SQLAlchemy engine.
    """
    if url is None:
        url = get_pg_url()

    engine = create_engine(
        url,
        pool_size=5,
        max_overflow=10,
        pool_pre_ping=True,
        pool_recycle=3600,
        echo=os.getenv("SQL_ECHO", "").lower() == "true",
    )
    logger.info("Created PostgreSQL engine: %s", engine.url.render_as_string(hide_password=True))
    return engine


def get_engine() -> Engine:
    """Get the singleton PostgreSQL engine, creating it if needed."""
    global _engine
    if _engine is None:
        _engine = create_pg_engine()
    return _engine


def get_session_factory() -> sessionmaker:
    """Get the singleton session factory, creating it if needed."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            expire_on_commit=False,  # Keep attributes accessible after commit/close
        )
    return _session_factory


def ensure_schema_and_extensions(engine: Optional[Engine] = None) -> None:
    """Create the memory and spinedb schemas and required extensions if they don't exist."""
    if engine is None:
        engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS memory"))
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS spinedb"))
        try:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            logger.info("pgvector extension ensured")
        except Exception as e:
            logger.warning("Could not create pgvector extension (may need superuser): %s", e)
        try:
            conn.execute(text('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"'))
        except Exception:
            pass  # gen_random_uuid() is available in PG 13+
    logger.info("Memory and spinedb schemas and extensions ensured")
