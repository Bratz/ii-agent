"""System Events Queue — OpenClaw parity.

Session-scoped ephemeral event queue (max 20 events per session).
Events are drained into the next prompt as context, then discarded.

Matches OpenClaw's ``infra/system-events.ts``:
  - ``enqueueSystemEvent(text, options)``
  - ``drainSystemEvents(sessionKey)``
  - ``peekSystemEvents(sessionKey)``

Usage::

    # When something notable happens (approval denied, tool error, etc.)
    enqueue("Approval denied for email send", session_key="sentinel:office")

    # Before the next LLM call, drain and prepend to instruction
    events = drain(session_key="sentinel:office")
    instruction = "\\n".join(events) + "\\n" + user_message
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

_MAX_EVENTS_PER_SESSION = 20
_store_lock = threading.Lock()
_store: Dict[str, deque] = {}


def enqueue(
    text: str,
    *,
    session_key: str,
    context_key: str = "general",
    dedup: bool = True,
) -> None:
    """Queue a system event for a session.

    Parameters
    ----------
    text
        Human-readable event text (1-2 sentences).
    session_key
        Session identifier (e.g. ``"agent_id:session_id"``).
    context_key
        Category tag (e.g. ``"exec"``, ``"notification"``).
        Used for deduplication grouping.
    dedup
        If True, skip if the last event has identical text.
    """
    with _store_lock:
        q = _store.setdefault(session_key, deque(maxlen=_MAX_EVENTS_PER_SESSION))
        # Dedup consecutive identical messages
        if dedup and q and q[-1]["text"] == text:
            return
        q.append({
            "text": text,
            "context_key": context_key,
        })


def drain(session_key: str) -> List[str]:
    """Drain all queued events for a session and return their texts.

    Events are removed from the queue.  Returns empty list if none.
    """
    with _store_lock:
        q = _store.pop(session_key, None)
    if not q:
        return []
    return [e["text"] for e in q]


def peek(session_key: str) -> List[str]:
    """Preview queued events without consuming them."""
    with _store_lock:
        q = _store.get(session_key)
    if not q:
        return []
    return [e["text"] for e in q]


def clear(session_key: str) -> None:
    """Discard all queued events for a session."""
    with _store_lock:
        _store.pop(session_key, None)


def build_context_block(session_key: str) -> Optional[str]:
    """Drain events and format as a context block for the LLM prompt.

    Returns None if no events are queued.
    """
    events = drain(session_key)
    if not events:
        return None
    lines = ["## Recent System Events", ""]
    for text in events:
        lines.append(f"- {text}")
    lines.append("")
    return "\n".join(lines)
