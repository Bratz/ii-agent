"""
Server package — extracted from ws_server.py incrementally.

See tasks/ws-extraction-todo.md for the phased extraction plan.

Phase 1 (current): foundation modules
  constants.py  — import-time constants (MAX_TURNS, OFFICES_ROOT, ...)
  state.py      — module-level mutable singletons (active_connections, ...)
  deps.py       — shared helpers (send_event, _office_path, ...)
  lifespan.py   — startup/shutdown hooks

Phase 2+ (future): one router module per domain under `routers/`.
"""
