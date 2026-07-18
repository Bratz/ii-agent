"""Shared session-to-agent registry — avoids circular imports.

Both ws_server.py and headless_factory.py need access to the same
session_to_agent dict. Placing it here prevents ws_server ↔ agents
circular dependency.

Thread-safe: Python dicts are GIL-protected for single operations.
The daemon thread registering while the async main thread reads is safe.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import TYPE_CHECKING, Any, Dict, List, Optional

if TYPE_CHECKING:
    from src.ii_agent.agents.base import BaseAgent

logger = logging.getLogger(__name__)

# ── The global session → agent mapping ──────────────────────────────────
# Keys: session UUID (uuid.UUID)
# Values: BaseAgent instances (PiNativeAgent, AnthropicFC, etc.)
# Populated by: ws_server.py (browser sessions), HeadlessAgentFactory (headless)
# Read by: SessionsSendTool._resolve_target() for inter-agent messaging
#
# LIMITATION: This is an in-memory, single-process registry. If multiple
# ii-agent processes run (e.g. behind a load balancer), each has its own
# isolated registry and agents cannot communicate cross-process.
# Future: Replace with Redis-backed registry (pub/sub + shared hash map)
# or PostgreSQL-backed registry (pg_notify for real-time updates).
session_to_agent: Dict[uuid.UUID, Any] = {}

# Track session types for observability and cleanup
_session_types: Dict[uuid.UUID, str] = {}  # "browser", "headless", "cron", "hook"

# Track registration timestamps for activeMinutes filtering
_registered_at: Dict[uuid.UUID, float] = {}

# Track last reply timestamp for headless session reuse decisions
_last_reply_at: Dict[uuid.UUID, float] = {}

# Reuse window: headless sessions that replied within this many seconds
# are considered "warm" and will be reused instead of spawning fresh.
HEADLESS_REUSE_WINDOW = 600  # seconds (10 min — OpenClaw pattern: sessions persist longer)

# ── Spawn tree: child_session_id → parent_session_id ──────────────────
# Tracks parent-child relationships so sessions_list can show the spawn tree.
_spawn_tree: Dict[str, str] = {}

# ── Tool call history per session (sliding window) ────────────────────
# Keys: first 8 chars of session_id (str)
# Values: list of ToolCallRecord instances (from tool_loop_detection.py)
# Stored as List (not List[ToolCallRecord]) to avoid circular imports.
# The bridge handler populates these; detection logic lives in tool_loop_detection.py.
_tool_call_history: Dict[str, List] = {}


def get_session_type(session_id) -> Optional[str]:
    """Get the session type for a registered session."""
    if isinstance(session_id, str):
        try:
            session_id = uuid.UUID(session_id)
        except (ValueError, AttributeError):
            pass
    return _session_types.get(session_id)


def register_session(
    session_id: uuid.UUID,
    agent: Any,
    session_type: str = "browser",
    spawned_by: Optional[str] = None,
) -> None:
    """Register an agent session in the global registry."""
    session_to_agent[session_id] = agent
    _session_types[session_id] = session_type
    _registered_at[session_id] = time.time()
    if spawned_by is not None:
        _spawn_tree[str(session_id)] = spawned_by
    logger.info(
        "Session registered: %s (type=%s, agent=%s, total=%d)",
        str(session_id)[:8],
        session_type,
        getattr(agent, "agent_name", type(agent).__name__),
        len(session_to_agent),
    )


def record_last_reply(session_id: uuid.UUID) -> None:
    """Record the timestamp when a headless agent last pushed a reply.

    Called after a headless agent completes a turn and sends its response
    back via the reply queue. Used by _resolve_target() to decide whether
    to reuse a warm session or spawn fresh.
    """
    _last_reply_at[session_id] = time.time()
    logger.debug(
        "Recorded last_reply_at for session %s", str(session_id)[:8],
    )


def is_session_warm(session_id: uuid.UUID) -> bool:
    """Check if a headless session replied recently enough to be reused.

    Returns True if the session has a last_reply_at within
    HEADLESS_REUSE_WINDOW seconds, False otherwise.
    """
    ts = _last_reply_at.get(session_id)
    if ts is None:
        return False
    return (time.time() - ts) < HEADLESS_REUSE_WINDOW


def get_last_reply_age(session_id: uuid.UUID) -> Optional[float]:
    """Return seconds since last reply, or None if never replied."""
    ts = _last_reply_at.get(session_id)
    if ts is None:
        return None
    return time.time() - ts


def unregister_session(session_id: uuid.UUID) -> Optional[Any]:
    """Remove an agent session from the global registry. Returns the agent or None."""
    agent = session_to_agent.pop(session_id, None)
    stype = _session_types.pop(session_id, "unknown")
    _registered_at.pop(session_id, None)
    _last_reply_at.pop(session_id, None)
    _spawn_tree.pop(str(session_id), None)
    # Clean up tool call history
    sid_str = str(session_id)[:8] if len(str(session_id)) > 8 else str(session_id)
    _tool_call_history.pop(sid_str, None)
    if agent:
        logger.info(
            "Session unregistered: %s (type=%s, remaining=%d)",
            str(session_id)[:8],
            stype,
            len(session_to_agent),
        )
    return agent


def get_session_type(session_id: uuid.UUID) -> str:
    """Return the session type for a given session ID."""
    return _session_types.get(session_id, "unknown")


def list_sessions() -> Dict[uuid.UUID, str]:
    """Return a snapshot of all registered sessions and their types."""
    return {sid: _session_types.get(sid, "unknown") for sid in session_to_agent}


def get_headless_sessions() -> Dict[uuid.UUID, Any]:
    """Return only headless/cron/hook sessions (non-browser)."""
    return {
        sid: agent
        for sid, agent in session_to_agent.items()
        if _session_types.get(sid, "browser") != "browser"
    }


def get_tool_history(session_id: str) -> List:
    """Get the tool call history for a session. Returns empty list if not tracked."""
    sid = session_id[:8] if len(session_id) > 8 else session_id
    if sid not in _tool_call_history:
        _tool_call_history[sid] = []
    return _tool_call_history[sid]


def clear_tool_history(session_id: str) -> None:
    """Clear tool call history for a session (on new turn/query)."""
    sid = session_id[:8] if len(session_id) > 8 else session_id
    _tool_call_history.pop(sid, None)


def get_spawn_parent(session_id: str) -> Optional[str]:
    """Return the parent session_id that spawned this session, or None."""
    return _spawn_tree.get(session_id)


def get_spawn_children(parent_session_id: str) -> List[str]:
    """Return all child session_ids spawned by the given parent."""
    return [
        child for child, parent in _spawn_tree.items()
        if parent == parent_session_id
    ]
