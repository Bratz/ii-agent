"""Memory components for II-Agent framework.

Pydantic models serve as in-memory cache; mutations write through to
PostgreSQL via ``MemoryManager`` when one is attached.
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional, TYPE_CHECKING
from pydantic import BaseModel
from datetime import datetime

if TYPE_CHECKING:
    from src.ii_agent.db.memory_manager import MemoryManager


class ConversationMemory(BaseModel):
    """Manages conversation history and context — write-through to DB."""

    messages: List[Dict[str, Any]] = []
    context: Dict[str, Any] = {}
    session_id: str
    max_messages: int = 50
    _memory_manager: Optional[Any] = None  # MemoryManager (not a Pydantic field)

    class Config:
        arbitrary_types_allowed = True

    def attach(self, memory_manager: "MemoryManager") -> "ConversationMemory":
        """Attach a MemoryManager for write-through persistence."""
        object.__setattr__(self, "_memory_manager", memory_manager)
        return self

    @classmethod
    def load(cls, session_id: str, memory_manager: "MemoryManager") -> "ConversationMemory":
        """Load existing conversation from DB."""
        sid = uuid.UUID(session_id)
        msgs = memory_manager.get_messages(sid)
        messages = [
            {
                "role": m.role,
                "content": m.content,
                "timestamp": m.timestamp.isoformat() if m.timestamp else None,
                "metadata": m.metadata_json or {},
            }
            for m in msgs
        ]
        state = memory_manager.get_working_state(sid)
        instance = cls(session_id=session_id, messages=messages, context=state)
        instance.attach(memory_manager)
        return instance

    def add_message(self, role: str, content: str, metadata: Dict[str, Any] = None):
        """Add a message to conversation history (write-through)."""
        message = {
            "role": role,
            "content": content,
            "timestamp": datetime.now().isoformat(),
            "metadata": metadata or {},
        }
        self.messages.append(message)

        # Trim in-memory list
        if len(self.messages) > self.max_messages:
            self.messages = self.messages[-self.max_messages:]

        # Write through to DB
        mm = object.__getattribute__(self, "_memory_manager")
        if mm is not None:
            mm.add_message(uuid.UUID(self.session_id), role, content, metadata)

    def get_recent_messages(self, count: int = 10) -> List[Dict[str, Any]]:
        """Get recent messages."""
        return self.messages[-count:]

    def update_context(self, new_context: Dict[str, Any]):
        """Update conversation context (write-through)."""
        self.context.update(new_context)

        mm = object.__getattribute__(self, "_memory_manager")
        if mm is not None:
            mm.update_working_state(uuid.UUID(self.session_id), new_context)

    def get_context(self) -> Dict[str, Any]:
        """Get current conversation context."""
        return self.context


class AgentMemory(BaseModel):
    """Manages agent memory including working and long-term memory — write-through to DB."""

    working_memory: Dict[str, Any] = {}
    long_term_memory: Dict[str, Any] = {}
    episodic_memory: List[Dict[str, Any]] = []
    session_id: str
    device_id: str = ""
    _memory_manager: Optional[Any] = None
    _embedding_provider: Optional[Any] = None

    class Config:
        arbitrary_types_allowed = True

    def attach(self, memory_manager: "MemoryManager") -> "AgentMemory":
        """Attach a MemoryManager for write-through persistence."""
        object.__setattr__(self, "_memory_manager", memory_manager)
        return self

    def attach_embedding_provider(self, provider: Any) -> "AgentMemory":
        """Attach an EmbeddingProvider for auto-embedding episodes (P3)."""
        object.__setattr__(self, "_embedding_provider", provider)
        return self

    @classmethod
    def load(
        cls,
        session_id: str,
        memory_manager: "MemoryManager",
        device_id: str = "",
    ) -> "AgentMemory":
        """Load existing agent memory from DB."""
        sid = uuid.UUID(session_id)
        working = memory_manager.get_working_state(sid)
        long_term = memory_manager.retrieve_all_long_term(device_id) if device_id else {}
        instance = cls(
            session_id=session_id,
            device_id=device_id,
            working_memory=working,
            long_term_memory=long_term,
        )
        instance.attach(memory_manager)
        return instance

    def store_working(self, key: str, value: Any):
        """Store data in working memory (write-through)."""
        self.working_memory[key] = value

        mm = object.__getattribute__(self, "_memory_manager")
        if mm is not None:
            mm.update_working_state(uuid.UUID(self.session_id), {key: value})

    def retrieve_working(self, key: str, default: Any = None) -> Any:
        """Retrieve data from working memory."""
        return self.working_memory.get(key, default)

    def store_long_term(self, key: str, value: Any):
        """Store data in long-term memory (write-through)."""
        self.long_term_memory[key] = value

        mm = object.__getattribute__(self, "_memory_manager")
        if mm is not None and self.device_id:
            mm.store_long_term(self.device_id, key, value)

    def retrieve_long_term(self, key: str, default: Any = None) -> Any:
        """Retrieve data from long-term memory."""
        return self.long_term_memory.get(key, default)

    def add_episode(self, episode: Dict[str, Any], embedding: Optional[List[float]] = None):
        """Add an episode to episodic memory (write-through with optional embedding).

        If an embedding provider is attached (P3) and no explicit embedding is
        provided, the episode content will be auto-embedded before storage.
        """
        episode_with_timestamp = {
            **episode,
            "timestamp": datetime.now().isoformat(),
            "session_id": self.session_id,
        }
        self.episodic_memory.append(episode_with_timestamp)

        # Auto-embed if provider available and no explicit embedding (P3)
        if embedding is None:
            ep = object.__getattribute__(self, "_embedding_provider")
            if ep is not None:
                try:
                    import json as _json
                    content = episode.get("content", _json.dumps(episode))
                    if content:
                        embedding = ep.embed(content)
                except Exception as e:
                    import logging as _logging
                    _logging.getLogger(__name__).warning(
                        "Failed to auto-embed episode: %s", e
                    )
                    embedding = None

        mm = object.__getattribute__(self, "_memory_manager")
        if mm is not None:
            import json
            content = episode.get("content", json.dumps(episode))
            mm.add_episode(
                uuid.UUID(self.session_id),
                content=content,
                embedding=embedding,
                metadata=episode,
            )

    def clear_working_memory(self):
        """Clear working memory."""
        self.working_memory.clear()

    def get_memory_summary(self) -> Dict[str, Any]:
        """Get a summary of all memory contents."""
        return {
            "working_memory_keys": list(self.working_memory.keys()),
            "long_term_memory_keys": list(self.long_term_memory.keys()),
            "episodic_memory_count": len(self.episodic_memory),
            "session_id": self.session_id,
        }
