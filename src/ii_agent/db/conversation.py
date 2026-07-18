"""Conversation facade that provides exactly the API ``ChatAgent`` expects.

This class bridges the gap between banking_query_system's ChatAgent
(which calls ``get_conversation()``, ``add_message()``, ``update_context()``)
and the ``MemoryManager`` persistence layer.
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from .memory_manager import MemoryManager


class Conversation:
    """Per-session conversation handle backed by PostgreSQL.

    Usage::

        conversation = memory_manager.get_conversation(session_id)
        history = conversation.get_context().get("messages", [])
        conversation.add_message("user", query)
        conversation.update_context({"sentiment": "positive"})
    """

    def __init__(self, session_id: uuid.UUID, memory_manager: "MemoryManager"):
        if isinstance(session_id, str):
            session_id = uuid.UUID(session_id)
        self._session_id = session_id
        self._mm = memory_manager

    # ------------------------------------------------------------------
    # API expected by ChatAgent
    # ------------------------------------------------------------------
    def get_context(self) -> Dict[str, Any]:
        """Return conversation context including messages and working state.

        Returns a dict with at least ``"messages"`` and ``"embeddings"`` keys
        so that ChatAgent can do::

            history = conversation.get_context().get("messages", [])
            past_queries = conversation.get_context().get("embeddings", [])
        """
        messages = self._mm.get_messages(self._session_id)
        msg_dicts = [
            {
                "role": m.role,
                "content": m.content,
                "timestamp": m.timestamp.isoformat() if m.timestamp else None,
                "metadata": m.metadata_json or {},
            }
            for m in messages
        ]

        state = self._mm.get_working_state(self._session_id)

        return {
            "messages": msg_dicts,
            "embeddings": state.get("embeddings", []),
            **state,
        }

    def add_message(self, role: str, content: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        """Persist a conversation message."""
        self._mm.add_message(self._session_id, role, content, metadata)

    def update_context(self, context: Dict[str, Any]) -> None:
        """Merge *context* into the persisted working session state."""
        self._mm.update_working_state(self._session_id, context)

    # ------------------------------------------------------------------
    # Extra helpers
    # ------------------------------------------------------------------
    def get_recent_messages(self, count: int = 10) -> List[Dict[str, Any]]:
        messages = self._mm.get_recent_messages(self._session_id, count)
        return [
            {
                "role": m.role,
                "content": m.content,
                "timestamp": m.timestamp.isoformat() if m.timestamp else None,
            }
            for m in messages
        ]

    def clear(self) -> None:
        """Clear all messages and working state for this session."""
        self._mm.clear_messages(self._session_id)
        self._mm.update_working_state(self._session_id, {})
