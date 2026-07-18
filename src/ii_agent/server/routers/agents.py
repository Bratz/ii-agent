"""
Agents router — extracted from ws_server.py during Phase 3.

Owns 7 routes:
  POST   /api/agents                          — Create agent
  GET    /api/agents                          — List agents by owner
  GET    /api/agents/{agent_id}               — Get one agent (with skills)
  PUT    /api/agents/{agent_id}               — Update agent (partial)
  DELETE /api/agents/{agent_id}               — Delete agent (cascades)
  GET    /api/subagent-runs                   — List subagent runs for parent
  GET    /api/agents/{agent_id}/sessions      — List sessions for an agent

Source line refs in pre-Phase-3 ws_server.py:
  3171, 3191, 3203, 3220, 3238, 3375, 6521
"""

from __future__ import annotations

import logging
import uuid as _uuid_mod

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from ..deps import _get_agent_manager

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/api/agents")
async def create_agent(request: Request):
    """Create a new agent definition."""
    try:
        body = await request.json()
        required = ["name", "model_name", "owner_id"]
        for field in required:
            if field not in body:
                raise HTTPException(status_code=400, detail=f"Missing required field: {field}")

        mgr = _get_agent_manager()
        agent = mgr.create_agent(body)
        return JSONResponse(content=agent, status_code=201)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating agent: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/agents")
async def list_agents(owner_id: str):
    """List all agents for a given owner."""
    try:
        mgr = _get_agent_manager()
        agents = mgr.list_agents_by_owner(owner_id)
        return {"agents": agents}
    except Exception as e:
        logger.error(f"Error listing agents: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/agents/{agent_id}")
async def get_agent(agent_id: str):
    """Get full agent details including skills."""
    try:
        mgr = _get_agent_manager()
        agent = mgr.get_agent(_uuid_mod.UUID(agent_id))
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        return agent
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting agent: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/api/agents/{agent_id}")
async def update_agent(agent_id: str, request: Request):
    """Update an agent definition (partial update supported)."""
    try:
        body = await request.json()
        mgr = _get_agent_manager()
        agent = mgr.update_agent(_uuid_mod.UUID(agent_id), body)
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        return agent
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating agent: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/api/agents/{agent_id}")
async def delete_agent(agent_id: str):
    """Delete an agent (cascades to skills, sessions, messages)."""
    try:
        mgr = _get_agent_manager()
        deleted = mgr.delete_agent(_uuid_mod.UUID(agent_id))
        if not deleted:
            raise HTTPException(status_code=404, detail="Agent not found")
        return {"message": "Agent deleted"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting agent: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/subagent-runs")
async def list_subagent_runs(parent_session_id: str = ""):
    """List subagent runs for a parent session."""
    try:
        if not parent_session_id:
            return {"runs": []}
        mgr = _get_agent_manager()
        runs = mgr.list_subagent_runs(parent_session_id)
        return {"runs": runs}
    except Exception as e:
        logger.error(f"Error listing subagent runs: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/agents/{agent_id}/sessions")
async def list_agent_sessions(agent_id: str):
    """List all sessions for a given agent."""
    try:
        mgr = _get_agent_manager()
        sessions = mgr.list_sessions_by_agent(_uuid_mod.UUID(agent_id))
        return {"sessions": sessions}
    except Exception as e:
        logger.error(f"Error listing agent sessions: {e}")
        raise HTTPException(status_code=500, detail=str(e))
