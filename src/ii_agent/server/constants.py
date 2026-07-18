"""
Server-wide constants extracted from ws_server.py during the Phase 1 foundation
refactor (see tasks/ws-extraction-todo.md).

These values are import-time constants — never mutated at runtime. Mutable
process state lives in `state.py`. Helpers live in `deps.py`.

Source line references (against the `pre-ws-extraction` snapshot of
ii-agent/ws_server.py):
  131  MAX_OUTPUT_TOKENS_PER_TURN
  132  MAX_TURNS
  288  _PENDING_REPLY_TTL_SECONDS
  379  BRANDING_CONFIG
  3696 _MAX_WORKSPACE_FILE_BYTES
  4518 OFFICES_ROOT
"""

from __future__ import annotations

import os
from pathlib import Path

# ---- LLM execution caps -------------------------------------------------
MAX_OUTPUT_TOKENS_PER_TURN: int = 16384
MAX_TURNS: int = 200

# ---- Office sticky-reply TTL --------------------------------------------
# When an agent replies "awaiting your approval", the next user message
# in this office routes to that agent for `_PENDING_REPLY_TTL_SECONDS`,
# even if the JARVIS UI is pinned to a different default agent.
_PENDING_REPLY_TTL_SECONDS: int = 600  # 10 minutes

# ---- Branding (env-driven) ----------------------------------------------
BRANDING_CONFIG: dict = {
    "app_name": os.getenv("APP_NAME", "chatGBP"),
    "agent_name": os.getenv("AGENT_NAME", "II-Agent"),
    "connection_message": os.getenv(
        "CONNECTION_MESSAGE", "Connected to Agent WebSocket Server"
    ),
}

# ---- Workspace upload caps ----------------------------------------------
_MAX_WORKSPACE_FILE_BYTES: int = 100 * 1024 * 1024  # 100 MB

# ---- Filesystem roots ---------------------------------------------------
OFFICES_ROOT: Path = Path("workspace") / "offices"

__all__ = [
    "MAX_OUTPUT_TOKENS_PER_TURN",
    "MAX_TURNS",
    "_PENDING_REPLY_TTL_SECONDS",
    "BRANDING_CONFIG",
    "_MAX_WORKSPACE_FILE_BYTES",
    "OFFICES_ROOT",
]
