"""
Scheduled tasks router — extracted from ws_server.py during Phase 3.

Owns 7 routes:
  POST   /api/agents/{agent_id}/scheduled-tasks                       — Create
  GET    /api/agents/{agent_id}/scheduled-tasks                       — List
  GET    /api/agents/{agent_id}/scheduled-tasks/{task_id}             — Get
  PUT    /api/agents/{agent_id}/scheduled-tasks/{task_id}             — Update
  DELETE /api/agents/{agent_id}/scheduled-tasks/{task_id}             — Delete
  GET    /api/agents/{agent_id}/scheduled-tasks/{task_id}/runs        — Run history
  POST   /api/agents/{agent_id}/scheduled-tasks/{task_id}/run-now     — Trigger now

The ScheduledTaskDaemon (started in lifespan/startup) accesses the same
AgentManager singleton via `_get_agent_manager()`, so this router is fully
decoupled from the daemon — both reference the singleton independently.

Source line refs in pre-Phase-3 ws_server.py:
  6538, 6566, 6581, 6598, 6618, 6635, 6648
"""

from __future__ import annotations

import logging
import uuid as _uuid_mod
from datetime import datetime as _dt

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from ..deps import _get_agent_manager

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/api/agents/{agent_id}/scheduled-tasks")
async def create_scheduled_task(agent_id: str, request: Request):
    """Create a scheduled task for an agent."""
    try:
        body = await request.json()
        required = ["name", "cron_expression", "instruction"]
        for field in required:
            if field not in body:
                raise HTTPException(
                    status_code=400, detail=f"Missing required field: {field}"
                )
        mgr = _get_agent_manager()
        agent = mgr.get_agent(_uuid_mod.UUID(agent_id))
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        task = mgr.create_scheduled_task(_uuid_mod.UUID(agent_id), body)
        return JSONResponse(content=task, status_code=201)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating scheduled task: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/agents/{agent_id}/scheduled-tasks")
async def list_scheduled_tasks(agent_id: str, enabled_only: bool = False):
    """List all scheduled tasks for an agent."""
    try:
        mgr = _get_agent_manager()
        tasks = mgr.list_scheduled_tasks_by_agent(
            _uuid_mod.UUID(agent_id), enabled_only=enabled_only,
        )
        return {"scheduled_tasks": tasks}
    except Exception as e:
        logger.error(f"Error listing scheduled tasks: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/agents/{agent_id}/scheduled-tasks/{task_id}")
async def get_scheduled_task(agent_id: str, task_id: str):
    """Get a single scheduled task."""
    try:
        mgr = _get_agent_manager()
        task = mgr.get_scheduled_task(_uuid_mod.UUID(task_id))
        if task is None:
            raise HTTPException(status_code=404, detail="Scheduled task not found")
        return task
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting scheduled task: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/api/agents/{agent_id}/scheduled-tasks/{task_id}")
async def update_scheduled_task(agent_id: str, task_id: str, request: Request):
    """Update a scheduled task."""
    try:
        body = await request.json()
        mgr = _get_agent_manager()
        task = mgr.update_scheduled_task(_uuid_mod.UUID(task_id), body)
        if task is None:
            raise HTTPException(status_code=404, detail="Scheduled task not found")
        return task
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating scheduled task: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/api/agents/{agent_id}/scheduled-tasks/{task_id}")
async def delete_scheduled_task(agent_id: str, task_id: str):
    """Delete a scheduled task."""
    try:
        mgr = _get_agent_manager()
        deleted = mgr.delete_scheduled_task(_uuid_mod.UUID(task_id))
        if not deleted:
            raise HTTPException(status_code=404, detail="Scheduled task not found")
        return {"message": "Scheduled task deleted"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting scheduled task: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/agents/{agent_id}/scheduled-tasks/{task_id}/runs")
async def list_task_runs(agent_id: str, task_id: str, limit: int = 20):
    """Get run history for a scheduled task."""
    try:
        mgr = _get_agent_manager()
        runs = mgr.get_task_run_history(_uuid_mod.UUID(task_id), limit=limit)
        return {"runs": runs}
    except Exception as e:
        logger.error(f"Error listing task runs: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/agents/{agent_id}/scheduled-tasks/{task_id}/run-now")
async def trigger_task_now(agent_id: str, task_id: str):
    """Manually trigger a scheduled task to run immediately."""
    try:
        from src.ii_agent.db.pg_models import PgScheduledTask

        mgr = _get_agent_manager()
        task = mgr.get_scheduled_task(_uuid_mod.UUID(task_id))
        if task is None:
            raise HTTPException(status_code=404, detail="Scheduled task not found")
        if task.get("running_since"):
            raise HTTPException(status_code=409, detail="Task is already running")

        # Set next_run_at to now so daemon picks it up on next poll
        with mgr.get_db() as db:
            t = db.get(PgScheduledTask, _uuid_mod.UUID(task_id))
            if t:
                t.next_run_at = _dt.utcnow()
                db.flush()

        return {"message": "Task queued for immediate execution"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error triggering task: {e}")
        raise HTTPException(status_code=500, detail=str(e))
