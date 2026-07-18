"""
Internal-bridge router — extracted from ws_server.py during Phase 5.

Owns 3 routes used by the pi-runner (TypeScript subprocess agent runtime)
to call back into the Python backend for tools, A2UI surfaces, and messages:

  POST /api/internal/tool-execute   Execute a Python tool on behalf of pi-runner
  POST /api/internal/a2ui-push      Push an A2UI surface to all active websockets
  POST /api/internal/message        Broadcast a message to all active websockets

The dispatcher itself (`_execute_bridge_tool`) lives in
`src/ii_agent/server/websocket/bridge.py` because it's tightly coupled to
the WebSocket connection registry.

Source line refs in pre-Phase-5 ws_server.py: 3212, 3272, 3353
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from src.ii_agent.agents.session_registry import get_tool_history
from src.ii_agent.core.event import EventType, RealtimeEvent
from src.ii_agent.tools.tool_loop_detection import record_tool_result

from ..deps import send_event
from ..state import _active_office_buses, active_agents
from ..websocket.bridge import _execute_bridge_tool

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/api/internal/tool-execute")
async def internal_tool_execute(request: Request):
    """Execute a Python-side tool on behalf of pi-runner.

    Pi-runner's bridge tools call this endpoint when they need to execute
    tools that live in the Python backend (chart, pdf_report, memory_search,
    banking MCP, email, cron, canvas_eval, canvas_snapshot).

    Body: { tool_name, input, agent_id, session_id }
    Returns: { output, artifacts? }
    """
    raw_body = await request.body()
    logger.info("BRIDGE /api/internal/tool-execute: raw_body=%s", raw_body[:500])
    try:
        body = json.loads(raw_body)
    except json.JSONDecodeError as e:
        logger.error("BRIDGE /api/internal/tool-execute JSON parse error: %s, raw=%s", e, raw_body[:200])
        return JSONResponse({"error": f"Invalid JSON: {e}"}, status_code=400)
    try:
        tool_name = body.get("tool_name", "")
        tool_input = body.get("input", {})
        agent_id = body.get("agent_id", "")
        session_id = body.get("session_id", "")
        logger.info("BRIDGE tool=%s agent=%s session=%s input_preview=%s",
                     tool_name, agent_id, session_id, str(tool_input)[:300])

        if not tool_name:
            raise HTTPException(status_code=400, detail="tool_name required")

        # Route to the appropriate Python tool
        result = await _execute_bridge_tool(tool_name, tool_input, agent_id, session_id)

        # ── afterToolCall: record result for no-progress detection ──
        # Stamps the most recent ToolCallRecord (appended by Agent 3's
        # beforeToolCall hook) with a hash of the result text so the
        # no-progress and global-circuit-breaker detectors can compare
        # consecutive results.
        try:
            _sender_sid = (session_id or "")[:8]
            if _sender_sid:
                _tool_history = get_tool_history(_sender_sid)
                if _tool_history:
                    _result_text = ""
                    if isinstance(result, dict):
                        _result_text = str(result.get("output", ""))[:500]
                    else:
                        _result_text = str(result)[:500]
                    record_tool_result(_tool_history, _result_text)
        except Exception:
            pass  # never let recording failure break the bridge

        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Internal tool-execute error ({body.get('tool_name', '?')}): {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/internal/a2ui-push")
async def internal_a2ui_push(request: Request):
    """Push A2UI messages to the frontend on behalf of pi-runner's canvas tool.

    Body: { surface_id, messages, is_update, agent_id, session_id }

    This is the key endpoint for headless agents (e.g. FormBuilder) to emit
    A2UI surfaces to the user's FORM tab. The canvas tool in pi-runner calls
    this endpoint directly (not through tool-execute).
    """
    try:
        body = await request.json()
        surface_id = body.get("surface_id", "")
        messages = body.get("messages", [])
        is_update = body.get("is_update", False)

        if not messages:
            raise HTTPException(status_code=400, detail="messages required")

        # Extract the REAL surfaceId from the first A2UI message (createSurface).
        # The canvas tool sends an auto-generated surface_id (e.g. "surface-mn0mm1ra")
        # but the A2UI messages have their own surfaceId (e.g. "customer-onboarding-form").
        # The frontend A2UI renderer matches by the message's surfaceId, not the tool's.
        if messages and isinstance(messages[0], dict):
            _cs = messages[0].get("createSurface", {})
            if isinstance(_cs, dict) and _cs.get("surfaceId"):
                surface_id = _cs["surfaceId"]

        if not surface_id:
            surface_id = "bancs-form"

        logger.info(
            "[A2UI-PUSH] Received from headless agent: surface_id=%s, %d messages, is_update=%s",
            surface_id, len(messages), is_update,
        )

        # Emit A2UI_SURFACE event to ALL connected browser agents' websockets.
        # This uses the same send_event + RealtimeEvent format that the frontend
        # expects in use-app-events.tsx (case AgentEvent.A2UI_SURFACE).
        a2ui_event = RealtimeEvent(
            type=EventType.A2UI_SURFACE,
            content={
                "messages": messages,
                "surface_id": surface_id,
                "summary": "",
            },
        )

        _sent = 0
        for ws in list(active_agents.keys()):
            try:
                await send_event(ws, a2ui_event)
                _sent += 1
            except Exception:
                pass

        logger.info("[A2UI-PUSH] Emitted A2UI_SURFACE to %d websocket(s)", _sent)

        # Also forward to active SSE office buses (for office chat A2UI delivery).
        # When office chat uses SSE instead of WebSocket, _sent=0 above, but the
        # active bus will deliver the event through the SSE stream.
        _bus_sent = 0
        for _bus_key, _bus in list(_active_office_buses.items()):
            if _bus and not getattr(_bus, 'is_closed', True):
                try:
                    _bus.emit(a2ui_event)
                    _bus_sent += 1
                except Exception:
                    pass
        if _bus_sent > 0:
            logger.info("[A2UI-PUSH] Also forwarded to %d active SSE office bus(es)", _bus_sent)

        return {"status": "ok", "surfaceId": surface_id}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Internal a2ui-push error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/internal/message")
async def internal_message(request: Request):
    """Send a message to the frontend on behalf of pi-runner's message tool.

    Body: { content, metadata, agent_id, session_id }
    """
    raw_body = await request.body()
    logger.info("BRIDGE /api/internal/message: raw_body=%s", raw_body[:500])
    try:
        body = json.loads(raw_body)
    except json.JSONDecodeError as e:
        logger.error("BRIDGE /api/internal/message JSON parse error: %s, raw=%s", e, raw_body[:200])
        return JSONResponse({"error": f"Invalid JSON: {e}"}, status_code=400)
    try:
        content = body.get("content", "")
        agent_id = body.get("agent_id", "")
        session_id = body.get("session_id", "")
        logger.info("BRIDGE message agent=%s session=%s content_preview=%s",
                     agent_id, session_id, str(content)[:300])

        if not content:
            raise HTTPException(status_code=400, detail="content required")

        # Broadcast as agent message to all connected clients
        for ws in list(active_agents.keys()):
            try:
                await ws.send_json({
                    "type": "agent_event",
                    "event": {
                        "type": "message",
                        "data": {"content": content, "metadata": body.get("metadata", {})},
                    },
                })
            except Exception:
                pass

        return {"status": "sent"}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Internal message error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
