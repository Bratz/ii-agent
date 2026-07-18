# DEPRECATED: SQLite models. Use pg_models.py for new code.
# This module is kept only for backward compatibility with existing imports.
# All new database work should use pg_models.py (spinedb schema) directly.
"""Database models — now re-exports from PostgreSQL models.

The original SQLite-based Session/Event classes are replaced by their
PostgreSQL counterparts in ``pg_models.py``.  This module re-exports
them under the same names so that existing imports
(``from src.ii_agent.db.models import Base, Session, Event``) continue
to work without changes.
"""

from .pg_models import (
    Base,
    PgSession as Session,
    PgEvent as Event,
)


def init_db(engine=None):
    """No-op — table creation is handled by Alembic migrations
    and MemoryManager.  Kept for backward compatibility."""
    pass
