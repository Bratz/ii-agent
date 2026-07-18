"""
Skills router — extracted from ws_server.py during Phase 3.

Owns 6 routes:
  POST   /api/agents/{agent_id}/skills                                 — Create
  GET    /api/agents/{agent_id}/skills                                 — List
  GET    /api/agents/{agent_id}/skills/by-name/{skill_name}/text       — By-name lookup
  GET    /api/agents/{agent_id}/skills/{skill_id}                      — Get one
  PUT    /api/agents/{agent_id}/skills/{skill_id}                      — Update
  DELETE /api/agents/{agent_id}/skills/{skill_id}                      — Delete

NOTE: the by-name route MUST be registered before {skill_id} so FastAPI
doesn't match "by-name" as a skill_id parameter. Registration order in
this file is preserved on include_router.

Source line refs in pre-Phase-3 ws_server.py:
  5272, 5296, 5311, 5341, 5358, 5376
"""

from __future__ import annotations

import logging
import uuid as _uuid_mod

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from ..deps import _get_agent_manager

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/api/agents/{agent_id}/skills")
async def create_skill(agent_id: str, request: Request):
    """Add a skill (instruction playbook) to an agent."""
    try:
        body = await request.json()
        if "name" not in body:
            raise HTTPException(status_code=400, detail="Missing required field: name")

        mgr = _get_agent_manager()
        agent = mgr.get_agent(_uuid_mod.UUID(agent_id))
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found")

        skill = mgr.create_skill(_uuid_mod.UUID(agent_id), body)
        return JSONResponse(content=skill, status_code=201)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating skill: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/agents/{agent_id}/skills")
async def list_skills(agent_id: str, enabled_only: bool = False):
    """List all skills for a given agent."""
    try:
        mgr = _get_agent_manager()
        skills = mgr.list_skills_by_agent(_uuid_mod.UUID(agent_id), enabled_only=enabled_only)
        return {"skills": skills}
    except Exception as e:
        logger.error(f"Error listing skills: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# NOTE: by-name route MUST come before {skill_id} to avoid FastAPI matching
# "by-name" as a skill_id parameter.
@router.get("/api/agents/{agent_id}/skills/by-name/{skill_name}/text")
async def get_skill_text_by_name(agent_id: str, skill_name: str):
    """Return the full skill_text for a skill identified by name.

    Used by pi-runner's read_skill tool for lazy-loading skill instructions.
    """
    original_skill_name = skill_name
    skill_name = skill_name.strip().replace(" ", "-").replace("_", "-")
    if skill_name != original_skill_name:
        logger.info("Normalized skill name: '%s' -> '%s'", original_skill_name, skill_name)
    logger.info(
        "BRIDGE /api/agents/%s/skills/by-name/%s/text: agent_id=%s skill_name=%s",
        agent_id, skill_name, agent_id, skill_name,
    )
    try:
        mgr = _get_agent_manager()
        skills = mgr.list_skills_by_agent(_uuid_mod.UUID(agent_id), enabled_only=True)
        for skill in skills:
            stored_name = skill.get("name", "").strip().replace(" ", "-").replace("_", "-")
            if stored_name.lower() == skill_name.lower():
                return {"skill_text": skill.get("skill_text", ""), "name": skill["name"]}
        raise HTTPException(status_code=404, detail=f"Skill '{skill_name}' not found")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error reading skill text: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/agents/{agent_id}/skills/{skill_id}")
async def get_skill(agent_id: str, skill_id: str):
    """Get a single skill by ID."""
    try:
        mgr = _get_agent_manager()
        skill = mgr.get_skill(_uuid_mod.UUID(skill_id))
        if skill is None:
            raise HTTPException(status_code=404, detail="Skill not found")
        return skill
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting skill: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/api/agents/{agent_id}/skills/{skill_id}")
async def update_skill(agent_id: str, skill_id: str, request: Request):
    """Update a skill."""
    try:
        body = await request.json()
        mgr = _get_agent_manager()
        skill = mgr.update_skill(_uuid_mod.UUID(skill_id), body)
        if skill is None:
            raise HTTPException(status_code=404, detail="Skill not found")
        return skill
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating skill: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/api/agents/{agent_id}/skills/{skill_id}")
async def delete_skill(agent_id: str, skill_id: str):
    """Delete a skill."""
    try:
        mgr = _get_agent_manager()
        deleted = mgr.delete_skill(_uuid_mod.UUID(skill_id))
        if not deleted:
            raise HTTPException(status_code=404, detail="Skill not found")
        return {"message": "Skill deleted"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting skill: {e}")
        raise HTTPException(status_code=500, detail=str(e))
