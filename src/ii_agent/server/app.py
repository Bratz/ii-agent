"""
FastAPI application construction (Phase 1 placeholder; full move in Phase 5).

For Phase 1 the actual `app = FastAPI(...)` instance still lives in
`ii-agent/ws_server.py` because all 66 routes are still registered there
via `@app.get/post/put/delete/websocket`. Moving the FastAPI instance
without simultaneously moving the routes would orphan every decorator.

Phase-by-phase plan (see tasks/ws-extraction-todo.md):
  Phase 1 (now)     — foundation modules created; ws_server.py keeps `app`
  Phase 2–4         — routers extracted incrementally; ws_server.py shrinks
  Phase 5           — websocket handler extracted; FastAPI() construction
                      moves here; ws_server.py becomes a 30-line shim that
                      re-exports `app` for backward compat
                      (`from src.ii_agent.server.app import app`)
  Phase 6           — ws_server.py optionally deleted in favor of an
                      `entrypoint.py` that just runs uvicorn

Routers (one per domain) will be added here as they land:

    from .routers import (
        system, uploads, sessions, profile, greeting,
        agents, skills, workflows, scheduled_tasks,
        offices, office_chat, internal,
    )

    app = FastAPI(title="...", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, ...)
    app.include_router(system.router)
    app.include_router(uploads.router)
    # ...

Until then this file is intentionally minimal.
"""

from __future__ import annotations

__all__: list[str] = []
