"""
Workflows router — extracted from ws_server.py during Phase 3.

Owns 7 routes:
  GET    /api/workflows                                  — List by owner
  POST   /api/workflows                                  — Create
  GET    /api/workflows/{wf_id}                          — Get one
  PUT    /api/workflows/{wf_id}                          — Update
  DELETE /api/workflows/{wf_id}                          — Delete
  GET    /api/workflows/{wf_id}/executions               — List executions
  GET    /api/workflows/{wf_id}/executions/{exec_id}     — Get one execution

Source line refs in pre-Phase-3 ws_server.py:
  3259, 3271, 3294, 3310, 3327, 3343, 3355
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from ..deps import _get_agent_manager

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/api/workflows")
async def list_workflows(owner_id: str = ""):
    """List all workflows for an owner."""
    try:
        mgr = _get_agent_manager()
        workflows = mgr.list_workflows(owner_id or None)
        return {"workflows": workflows}
    except Exception as e:
        logger.error(f"Error listing workflows: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/workflows")
async def create_workflow(request: Request):
    """Create a new workflow."""
    try:
        body = await request.json()
        mgr = _get_agent_manager()
        wf = mgr.create_workflow(
            owner_id=body.get("owner_id", ""),
            name=body.get("name", "Untitled Workflow"),
            description=body.get("description"),
            definition=body.get("definition", {}),
            entry_point=body.get("entry_point"),
            metadata=body.get("metadata"),
            config=body.get("config"),
        )
        return JSONResponse(content=wf, status_code=201)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating workflow: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/workflows/{wf_id}")
async def get_workflow(wf_id: str):
    """Get a single workflow by ID."""
    try:
        mgr = _get_agent_manager()
        wf = mgr.get_workflow(wf_id)
        if wf:
            return wf
        raise HTTPException(status_code=404, detail="Workflow not found")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting workflow: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/api/workflows/{wf_id}")
async def update_workflow(wf_id: str, request: Request):
    """Update an existing workflow."""
    try:
        body = await request.json()
        mgr = _get_agent_manager()
        wf = mgr.update_workflow(wf_id, **body)
        if wf:
            return wf
        raise HTTPException(status_code=404, detail="Workflow not found")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating workflow: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/api/workflows/{wf_id}")
async def delete_workflow(wf_id: str):
    """Delete a workflow."""
    try:
        mgr = _get_agent_manager()
        success = mgr.delete_workflow(wf_id)
        if success:
            return {"message": "Workflow deleted"}
        raise HTTPException(status_code=404, detail="Workflow not found")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting workflow: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/workflows/{wf_id}/executions")
async def list_workflow_executions(wf_id: str, limit: int = 20):
    """List executions for a workflow."""
    try:
        mgr = _get_agent_manager()
        executions = mgr.list_workflow_executions(wf_id, limit=limit)
        return {"executions": executions}
    except Exception as e:
        logger.error(f"Error listing workflow executions: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/workflows/{wf_id}/executions/{exec_id}")
async def get_workflow_execution(wf_id: str, exec_id: str):
    """Get a single workflow execution."""
    try:
        mgr = _get_agent_manager()
        execution = mgr.get_workflow_execution(exec_id)
        if execution:
            return execution
        raise HTTPException(status_code=404, detail="Execution not found")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting workflow execution: {e}")
        raise HTTPException(status_code=500, detail=str(e))
