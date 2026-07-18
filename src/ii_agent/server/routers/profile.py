"""
Profile router — extracted from ws_server.py during Phase 2.

Owns 2 routes:
  GET  /api/profile — Read user profile by device_id
  POST /api/profile — Upsert user profile

Source line refs in pre-Phase-2 ws_server.py: 3766, 3782
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from ..deps import _get_agent_manager

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/api/profile")
async def get_profile(device_id: str = ""):
    """Get the global user profile for a device_id."""
    if not device_id:
        raise HTTPException(status_code=400, detail="device_id query param required")
    try:
        mgr = _get_agent_manager()
        profile = mgr.get_user_profile(device_id)
        if profile is None:
            return {"profile": None}
        return {"profile": profile}
    except Exception as e:
        logger.error(f"Error getting profile: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/profile")
async def upsert_profile(request: Request):
    """Create or update the global user profile."""
    try:
        body = await request.json()
        device_id = body.get("device_id", "")
        if not device_id:
            raise HTTPException(status_code=400, detail="device_id is required")
        user_md = body.get("user_md", "")
        profile_data = body.get("profile_data", {})
        soul_text = body.get("soul_text")  # None means don't change
        mgr = _get_agent_manager()
        profile = mgr.upsert_user_profile(
            device_id, user_md, profile_data, soul_text=soul_text,
        )
        return {"profile": profile}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error upserting profile: {e}")
        raise HTTPException(status_code=500, detail=str(e))
