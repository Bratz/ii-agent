"""
Module-level mutable process state extracted from ws_server.py.

These are the live registries the running server reads and writes during
its lifetime. They MUST be accessed as `state.active_connections`, never
re-imported by name (`from .state import active_connections`), because
re-import binds the *value at import time* and any later rebinding in
`state.py` would not be visible. Same rule as the original ws_server.py
module-level dicts.

Source line references (against the `pre-ws-extraction` snapshot of
ii-agent/ws_server.py):
  225  active_connections
  228  active_agents
  231  active_tasks
  234  message_processors
  237  injection_pollers
  240  active_mcp_wrappers
  256  connection_to_session
  265  global_args
  266  _server_port
  269  _session_device_map
  275  oauth_token_manager
  278  _active_office_buses
  287  _office_pending_reply
  4226 _GREETING_CACHE
  4227 _GREETING_CACHE_MAX
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, Dict, Optional, Set, TYPE_CHECKING

# Avoid heavy imports at runtime where they are not needed for type hints.
if TYPE_CHECKING:
    from fastapi import WebSocket
    from src.ii_agent.agents.base import BaseAgent
    from wrappers.mcp_client_wrapper import MCPClientWrapper


# ---- WebSocket connection registries ------------------------------------
# Active WebSocket connections.
active_connections: "Set[WebSocket]" = set()

# Active agent instances per connection.
active_agents: "Dict[WebSocket, BaseAgent]" = {}

# Active inference / message-processing tasks per connection.
active_tasks: "Dict[WebSocket, asyncio.Task]" = {}

# Per-connection message-processor coroutines (one queue-drainer per WS).
message_processors: "Dict[WebSocket, asyncio.Task]" = {}

# Inter-agent injection pollers (auto-trigger agent turns when another
# agent posts to this one's queue).
injection_pollers: "Dict[WebSocket, asyncio.Task]" = {}

# MCP client wrappers per connection (banking tools, etc.).
active_mcp_wrappers: "Dict[WebSocket, MCPClientWrapper]" = {}

# Connection → session UUID lookup.
connection_to_session: "Dict[WebSocket, uuid.UUID]" = {}


# ---- Bash bridge / device discovery -------------------------------------
# session_id_str → device_id_str. Bash bridge needs this to discover the
# office a tool call belongs to.
_session_device_map: Dict[str, str] = {}

# BFF spec P1 (C2): session_id_str → Principal. Populated additively next
# to _session_device_map. Nothing in the P1 hot path reads it yet (the
# bridge C7 read is P3); this is the non-breaking seam. Typed Any to keep
# this low-level container module free of an auth import.
_session_principal_map: Dict[str, Any] = {}


# ---- DEFERRED to Phase 2 ------------------------------------------------
# `global_args`, `_server_port`, and `oauth_token_manager` are STILL
# defined in ws_server.py as of Phase 1. They have ~48 read sites across
# the monolith and 4 rebind sites (in `main()` and `startup()`). Moving
# them requires either (a) refactoring all 48 readers to access via
# `state.X` so rebinds remain visible, or (b) leaving the canonical
# definition in ws_server.py.
# We chose (b) for Phase 1 (move-only, zero behavior change) and will
# refactor reads in Phase 2 alongside the corresponding routers (system,
# greeting, sessions). Until then, deps.map_model_name_to_client and
# deps._resolve_session_workspace pull `global_args` lazily via
# `_get_global_args()` (see deps.py).


# ---- Office runtime ------------------------------------------------------
# Active office event buses, keyed by "device_id:slug".
_active_office_buses: Dict[str, Any] = {}

# P6.d — Active RunEventBus per agent session_uuid (string form).
# Populated by office_chat when a turn starts; consumed by
# websocket/bridge.py so the bridge-created SessionsSendTool can emit
# a synthetic INTER_AGENT_MESSAGE on the parent's bus after a sub-agent
# replies. Cleaned up on grace-period expiry alongside _active_office_buses.
# Keyed on str(session_uuid) (NOT UUID object, to keep lookups cheap).
_active_session_buses: Dict[str, Any] = {}

# Sticky reply target for human-in-the-loop flows.
#   key   = "device_id:office_slug"
#   value = {"agent_id": str, "agent_name": str, "expires_at": float epoch}
# Cleared on consume, on explicit @OtherAgent override, or by TTL.
_office_pending_reply: Dict[str, Dict[str, Any]] = {}


# ---- Greeting LLM cache --------------------------------------------------
# In-process cache: {(device_id, office_slug, agent_id, YYYY-MM-DD-HH,
#                     profile_signature): {greeting, subtitle, hint, prompts}}
_GREETING_CACHE: Dict[tuple, Any] = {}
_GREETING_CACHE_MAX: int = 500  # cap to avoid unbounded growth


__all__ = [
    "active_connections",
    "active_agents",
    "active_tasks",
    "message_processors",
    "injection_pollers",
    "active_mcp_wrappers",
    "connection_to_session",
    "_session_device_map",
    "_active_session_buses",
    "_session_principal_map",
    "_active_office_buses",
    "_office_pending_reply",
    "_GREETING_CACHE",
    "_GREETING_CACHE_MAX",
]
