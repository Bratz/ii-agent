"""
Server routers package.

Each module exports a `router: APIRouter` that ws_server.py mounts via
`app.include_router(...)`. See tasks/ws-extraction-todo.md.

Phase 2: system, uploads, sessions, profile, greeting (11 routes)
Phase 3: agents, skills, workflows, scheduled_tasks (27 routes)
Phase 4: offices, office_chat (24 routes)
Phase 5 (current): internal (3 routes)  [/ws extraction deferred]
"""

from . import (
    agents,
    greeting,
    internal,
    office_chat,
    offices,
    profile,
    scheduled_tasks,
    sessions,
    skills,
    system,
    uploads,
    workflows,
)

__all__ = [
    "system", "uploads", "sessions", "profile", "greeting",
    "agents", "skills", "workflows", "scheduled_tasks",
    "offices", "office_chat", "internal",
]
