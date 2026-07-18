# DEPRECATED: SQLite DatabaseManager. Use pg_manager.py (AgentManager) for new code.
# This module is kept only for backward compatibility with the legacy init flow.
# DB-backed agents (created via the agent creator UI) use AgentManager directly.
"""DatabaseManager — thin wrapper delegating to MemoryManager.

Preserves the original method signatures so that callers like
``anthropic_fc.py`` (line 98) continue to work without changes.
The ``db_path`` parameter is ignored (PostgreSQL replaces SQLite).
"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import List, Optional

from .memory_manager import MemoryManager
from .pg_models import PgEvent as Event, PgSession as Session

try:
    from src.ii_agent.core.event import EventType, RealtimeEvent
except ImportError:
    from ii_agent.core.event import EventType, RealtimeEvent

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manager class for database operations — delegates to MemoryManager."""

    def __init__(self, db_path: str = "events.db"):
        """Initialise.  ``db_path`` is accepted but ignored (PostgreSQL is used)."""
        self._mm = MemoryManager()
        logger.info("DatabaseManager initialised (PostgreSQL via MemoryManager)")

    @property
    def memory_manager(self) -> MemoryManager:
        """Expose the underlying MemoryManager for direct access."""
        return self._mm

    # ------------------------------------------------------------------
    # Session operations
    # ------------------------------------------------------------------
    def create_session(
        self,
        session_uuid: uuid.UUID,
        workspace_path: Path,
        device_id: Optional[str] = None,
    ) -> tuple:
        """Create a new session.  Returns ``(session_uuid, workspace_path)``."""
        self._mm.create_session(session_uuid, workspace_path, device_id)
        return session_uuid, workspace_path

    def get_session_by_workspace(self, workspace_dir: str) -> Optional[Session]:
        return self._mm.get_session_by_workspace(workspace_dir)

    def get_session_by_id(self, session_id: uuid.UUID) -> Optional[Session]:
        return self._mm.get_session(session_id)

    def get_session_by_device_id(self, device_id: str) -> Optional[Session]:
        return self._mm.get_session_by_device_id(device_id)

    # ------------------------------------------------------------------
    # Event operations
    # ------------------------------------------------------------------
    def save_event(self, session_id: uuid.UUID, event: RealtimeEvent) -> uuid.UUID:
        """Save a RealtimeEvent and return its UUID."""
        return self._mm.save_event(
            session_id=session_id,
            event_type=event.type.value,
            event_payload=event.model_dump(),
        )

    def get_session_events(self, session_id: uuid.UUID) -> List[Event]:
        return self._mm.get_session_events(session_id)

    def delete_session_events(self, session_id: uuid.UUID) -> None:
        self._mm.delete_session_events(session_id)

    def delete_events_from_last_to_user_message(self, session_id: uuid.UUID) -> None:
        self._mm.delete_events_from_last_to_user_message(
            session_id, user_event_type=EventType.USER_MESSAGE.value
        )
