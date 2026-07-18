"""
Startup / shutdown hooks extracted from ws_server.py.

Phase 1 scope: only `startup_db()` (no rebound globals) is moved here.
The bigger `startup()` hook stays in ws_server.py because it rebinds
`oauth_token_manager` and starts daemons that other parts of the file
read by name; moving it requires the global-rebind refactor that's
deferred to Phase 2 (see state.py "DEFERRED to Phase 2" note).

Source line references (against the `pre-ws-extraction` snapshot of
ii-agent/ws_server.py):
  201–222  startup_db        (moved here)
  385–446  startup           (DEFERRED — still in ws_server.py for now)
"""

from __future__ import annotations

import logging

from fastapi import FastAPI
from sqlalchemy import text

logger = logging.getLogger(__name__)


async def startup_db() -> None:
    """Initialize PostgreSQL schemas and tables at startup."""
    from src.ii_agent.db.connection import ensure_schema_and_extensions, get_engine
    from src.ii_agent.db.pg_models import Base
    try:
        engine = get_engine()
        ensure_schema_and_extensions(engine)
        Base.metadata.create_all(engine)
        # Migration: add soul_text column to user_profile if not exists
        try:
            with engine.connect() as conn:
                conn.execute(
                    text(
                        "ALTER TABLE spinedb.user_profile "
                        "ADD COLUMN IF NOT EXISTS soul_text TEXT"
                    )
                )
                conn.commit()
        except Exception:
            pass  # Column already exists or table doesn't exist yet
        # Migration: add office context columns to scheduled_task
        # (additive, NULL-able — pre-existing rows keep working unchanged)
        try:
            with engine.connect() as conn:
                conn.execute(
                    text(
                        "ALTER TABLE spinedb.scheduled_task "
                        "ADD COLUMN IF NOT EXISTS office_device_id VARCHAR(64)"
                    )
                )
                conn.execute(
                    text(
                        "ALTER TABLE spinedb.scheduled_task "
                        "ADD COLUMN IF NOT EXISTS office_slug VARCHAR(255)"
                    )
                )
                conn.commit()
        except Exception:
            pass  # Columns already exist or table doesn't exist yet
        logger.info("PostgreSQL schemas (memory, spinedb) initialized successfully")
    except Exception as e:
        logger.warning(f"PostgreSQL init failed (will retry on first use): {e}")


def register_lifespan_hooks(app: FastAPI) -> None:
    """Wire the extracted startup hooks onto a FastAPI app.

    Call exactly once during app construction. ws_server.py invokes this
    immediately after `app = FastAPI(...)`. Phase 1 only registers
    `startup_db`; the big `startup()` hook is still defined in
    ws_server.py and registers itself there.
    """
    @app.on_event("startup")
    async def _startup_db_hook():
        await startup_db()


__all__ = ["startup_db", "register_lifespan_hooks"]
