"""
System router — extracted from ws_server.py during Phase 2.

Owns 3 routes:
  GET /api/models       — Live model list (Chutes hot models + static)
  GET /api/mcp/status   — Active MCP wrapper / session count
  GET /api/oauth/status — OAuth token manager state

Source line refs in pre-Phase-2 ws_server.py:
  3241, 3470, 3505
"""

from __future__ import annotations

import logging
import os

from fastapi import APIRouter, HTTPException

from .. import state
from ..deps import _get_oauth_available, _get_oauth_token_manager

logger = logging.getLogger(__name__)
router = APIRouter()

# Default model fallback when no live or static models are available.
DEFAULT_MODEL = "claude-sonnet-4-5"


@router.get("/api/models")
async def get_available_models():
    """Return the live model list: hot Chutes models first, then static fallbacks.

    Hot models come from ChutesManager (discovered at startup from the Chutes
    public catalogue). Static models (Claude, Gemini, GPT, Ollama) are always
    appended so the user can still choose them when ChutesManager is empty.
    """
    from src.ii_agent.llm.chutes_manager import get_chutes_manager

    _static_models = [
        "claude-opus-4@20250514",
        "claude-sonnet-4@20250514",
        "claude-3-7-sonnet@20250219",
        "google/gemini-2.5-pro-preview",
        "google/gemini-2.5-flash-preview-05-20:thinking",
        "gemini-2.5-pro-preview-05-06",
        "gpt-4.1",
        "llama3.1:8b",
        "mistral:latest",
        "phi3:latest",
    ]

    mgr = get_chutes_manager()
    hot_models: list = mgr.get_all_models() if mgr else []

    seen: set = set(hot_models)
    all_models = list(hot_models)
    for m in _static_models:
        if m not in seen:
            all_models.append(m)

    primary = hot_models[0] if hot_models else (all_models[0] if all_models else DEFAULT_MODEL)

    return {
        "primary": primary,
        "hot_models": hot_models,
        "all_models": all_models,
    }


@router.get("/api/mcp/status")
async def get_mcp_status():
    """Get the status of MCP integration."""
    try:
        mcp_agents = []
        for ws, agent in state.active_agents.items():
            if hasattr(agent, "tool_manager"):
                tools = agent.tool_manager.get_tools()
                mcp_tools = [
                    t for t in tools
                    if hasattr(t, "mcp_wrapper")
                    or "MCP" in type(t).__name__
                    or t.name in ["list_banking_apis", "get_api_structure", "invoke_banking_api"]
                ]
                if mcp_tools:
                    mcp_agents.append({
                        "session_id": str(agent.session_id),
                        "mcp_tools_count": len(mcp_tools),
                        "mcp_tool_names": [t.name for t in mcp_tools],
                    })

        active_mcp_count = len(state.active_mcp_wrappers)

        return {
            "mcp_enabled_sessions": len(mcp_agents),
            "active_mcp_wrappers": active_mcp_count,
            "sessions": mcp_agents,
            "oauth_enabled": _get_oauth_available()
                and os.getenv("ENABLE_OAUTH", "false").lower() == "true",
            "oauth_token_manager": _get_oauth_token_manager() is not None,
        }
    except Exception as e:
        logger.error(f"Error getting MCP status: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error getting MCP status: {str(e)}")


@router.get("/api/oauth/status")
async def get_oauth_status():
    """Get OAuth status and configuration."""
    try:
        oauth_token_manager = _get_oauth_token_manager()
        status = {
            "oauth_available": _get_oauth_available(),
            "oauth_enabled": os.getenv("ENABLE_OAUTH", "false").lower() == "true",
            "token_manager_configured": oauth_token_manager is not None,
            "has_valid_token": False,
            "token_expires_at": None,
        }

        if oauth_token_manager:
            try:
                token = await oauth_token_manager.get_valid_token()
                if token:
                    status["has_valid_token"] = True
                    if hasattr(oauth_token_manager, "token_expires_at"):
                        status["token_expires_at"] = (
                            oauth_token_manager.token_expires_at.isoformat()
                            if oauth_token_manager.token_expires_at else None
                        )
            except Exception as e:
                logger.warning(f"Failed to check token validity: {e}")

        return status
    except Exception as e:
        logger.error(f"Error getting OAuth status: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error getting OAuth status: {str(e)}")
