#!/usr/bin/env python3
"""
Migration: Add headless_wake_md column to spinedb.agent table.

This enables per-agent configurable wake instructions for the
OpenClaw-parity headless bootstrap system.  When NULL the runtime
falls back to a generic template.

Usage:
    python add_headless_wake_md.py              # Execute migration
    python add_headless_wake_md.py --dry-run    # Print SQL only

Rollback:
    ALTER TABLE spinedb.agent DROP COLUMN IF EXISTS headless_wake_md;
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

SCHEMA = "spinedb"
TABLE = "agent"
COLUMN = "headless_wake_md"
COLUMN_TYPE = "TEXT"


def _get_connection_string() -> str:
    """Build a PostgreSQL connection string from environment variables.

    Checks ``DATABASE_URL`` first, then falls back to individual
    ``PG_HOST``, ``PG_PORT``, ``PG_DATABASE``, ``PG_USER``, ``PG_PASSWORD``.
    """
    url = os.getenv("DATABASE_URL")
    if url:
        return url

    host = os.getenv("PG_HOST", "localhost")
    port = os.getenv("PG_PORT", "5432")
    database = os.getenv("PG_DATABASE", "spinedb")
    user = os.getenv("PG_USER", "postgres")
    password = os.getenv("PG_PASSWORD", "")

    return f"postgresql://{user}:{password}@{host}:{port}/{database}"


# -- SQL statements --------------------------------------------------------

ADD_COLUMN_SQL = (
    f'ALTER TABLE {SCHEMA}.{TABLE} '
    f'ADD COLUMN IF NOT EXISTS "{COLUMN}" {COLUMN_TYPE};'
)

# Informational: rollback SQL (not executed automatically)
ROLLBACK_SQL = (
    f'-- ROLLBACK: ALTER TABLE {SCHEMA}.{TABLE} '
    f'DROP COLUMN IF EXISTS "{COLUMN}";'
)


def run_migration(dry_run: bool = False) -> None:
    """Execute (or preview) the migration."""

    logger.info("Migration: add %s.%s.%s (%s)", SCHEMA, TABLE, COLUMN, COLUMN_TYPE)
    logger.info("Rollback SQL: %s", ROLLBACK_SQL)

    if dry_run:
        logger.info("[DRY RUN] Would execute:\n  %s", ADD_COLUMN_SQL)
        return

    # Import psycopg2 only when actually running (not during --dry-run)
    try:
        import psycopg2  # noqa: F811
    except ImportError:
        logger.error(
            "psycopg2 is not installed.  Install it with:\n"
            "  pip install psycopg2-binary"
        )
        sys.exit(1)

    conn_str = _get_connection_string()
    logger.info("Connecting to database...")

    conn = None
    try:
        conn = psycopg2.connect(conn_str)
        conn.autocommit = False
        cur = conn.cursor()

        # 1. Check if column already exists
        cur.execute(
            """
            SELECT 1
              FROM information_schema.columns
             WHERE table_schema = %s
               AND table_name   = %s
               AND column_name  = %s
            """,
            (SCHEMA, TABLE, COLUMN),
        )
        if cur.fetchone():
            logger.info("Column %s.%s.%s already exists -- nothing to do.", SCHEMA, TABLE, COLUMN)
            return

        # 2. Add the column
        logger.info("Executing: %s", ADD_COLUMN_SQL)
        cur.execute(ADD_COLUMN_SQL)

        # 3. Verify
        cur.execute(
            """
            SELECT 1
              FROM information_schema.columns
             WHERE table_schema = %s
               AND table_name   = %s
               AND column_name  = %s
            """,
            (SCHEMA, TABLE, COLUMN),
        )
        if not cur.fetchone():
            raise RuntimeError(
                f"Column {SCHEMA}.{TABLE}.{COLUMN} was not created -- "
                "check schema and table names."
            )

        conn.commit()
        logger.info("Migration complete: %s.%s.%s added successfully.", SCHEMA, TABLE, COLUMN)
        logger.info(
            "Existing agents have headless_wake_md = NULL (will use generic fallback)."
        )

    except Exception:
        if conn:
            conn.rollback()
        logger.exception("Migration failed -- rolled back.")
        sys.exit(1)
    finally:
        if conn:
            conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Add headless_wake_md column to spinedb.agent",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the SQL that would be executed without running it.",
    )
    args = parser.parse_args()
    run_migration(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
