"""
II-Agent Banking System - Main Server with ROWBOAT Integration and OAuth Support
Combines HTTP API, WebSocket endpoints, and ROWBOAT multi-agent workflows
"""
import asyncio
import json
import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Dict, Any, List, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

# Import your components
from src.ii_agent.core.agent import AgentContext, ThoughtStep
from src.ii_agent.utils.logging_config import setup_logging, get_logger
from src.ii_agent.agents.tcs_bancs_specialist_agent import TCSBancsSpecialistAgent
from wrappers.mcp_client_wrapper import MCPClientWrapper
from wrappers.ollama_wrapper import OllamaWrapper, OllamaConfig
from src.ii_agent.core.event_stream import RealtimeEvent
from src.ii_agent.utils.workspace_manager import WorkspaceManager

# Import ROWBOAT integration
# rowboat integration removed with the rowboat vertical

from pathlib import Path

from dotenv import load_dotenv

# Import shared session registry (used by pi-runner bridge endpoints)
from src.ii_agent.agents.session_registry import session_to_agent

# Load environment variables before anything else
load_dotenv()

# Debug: Print OAuth-related environment variables
print(f"ENABLE_OAUTH from env: {os.getenv('ENABLE_OAUTH')}")
print(f"OAUTH_TOKEN exists: {bool(os.getenv('OAUTH_TOKEN'))}")
print(f"Current working directory: {os.getcwd()}")

# OAuth imports
try:
    from src.ii_agent.utils.oauth_utils import OAuthTokenManager
    OAUTH_AVAILABLE = True
except ImportError:
    OAUTH_AVAILABLE = False
    logging.warning("OAuth utilities not available. OAuth features will be disabled.")

# Setup logging
setup_logging(level=os.getenv("LOG_LEVEL", "DEBUG"))
logger = get_logger("main")

# Global state
active_sessions: Dict[str, Dict[str, Any]] = {}
websocket_connections: Dict[str, WebSocket] = {}
mcp_wrapper: Optional[MCPClientWrapper] = None
ollama_wrapper: Optional[OllamaWrapper] = None
workspace_manager: Optional[WorkspaceManager] = None
oauth_token_manager: Optional[OAuthTokenManager] = None

class AgentRequest(BaseModel):
    goal: str
    session_id: Optional[str] = None
    customer_id: Optional[str] = None
    agent_type: str = "tcs_bancs"
    oauth_token: Optional[str] = None  # Add OAuth token field

class AgentResponse(BaseModel):
    session_id: str
    status: str
    result: Dict[str, Any]
    thought_trail: List[Dict[str, Any]]

@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI lifespan management with OAuth support."""
    # Startup
    logger.info("🚀 Starting II-Agent Banking System with ROWBOAT Multi-Agent Support")
    
    global mcp_wrapper, ollama_wrapper, workspace_manager, oauth_token_manager
    
    try:
        # Initialize OAuth token manager if enabled
        oauth_token = None
        oauth_enabled = os.getenv("ENABLE_OAUTH", "false").lower() == "true"
        
        if OAUTH_AVAILABLE and oauth_enabled:
            oauth_token_manager = OAuthTokenManager.from_env()
            if oauth_token_manager:
                logger.info("✅ OAuth token manager initialized")
                try:
                    # Try to get initial token
                    token = await oauth_token_manager.get_valid_token()
                    if token:
                        logger.info("✅ OAuth token available and valid")
                        oauth_token = token
                except Exception as e:
                    logger.warning(f"⚠️  Failed to get initial OAuth token: {e}")
                    # Fall back to environment variable
                    oauth_token = os.getenv("OAUTH_TOKEN")
            else:
                logger.info("⚠️  OAuth enabled but token manager not configured")
                # Fall back to environment variable
                oauth_token = os.getenv("OAUTH_TOKEN")
        elif oauth_enabled:
            # OAuth enabled but utilities not available, use env token
            oauth_token = os.getenv("OAUTH_TOKEN")
            logger.info("ℹ️  Using OAuth token from environment variable")
        else:
            logger.info("ℹ️  OAuth support disabled")

        # Initialize services with OAuth support
        # Fix: Include all required parameters
        mcp_wrapper = MCPClientWrapper(
            base_url=os.getenv("MCP_BASE_URL", "http://localhost:8082"),
            sse_endpoint=os.getenv("MCP_SSE_ENDPOINT", os.getenv("MCP_SSE_URL", "http://localhost:8084/mcp")),
            api_key=os.getenv("MCP_API_KEY", "test-api-key-123"),
            oauth_token=oauth_token  # Pass the OAuth token
        )
        
        # Set token manager for auto-refresh if available
        if oauth_token_manager:
            mcp_wrapper.set_oauth_token_manager(oauth_token_manager)
            
        try:
            await mcp_wrapper.initialize()
            logger.info("✅ MCP wrapper initialized" + (" with OAuth" if oauth_token else ""))
        except Exception as mcp_init_err:
            logger.warning("⚠️ MCP wrapper init failed (non-fatal): %s", mcp_init_err)
            logger.warning("Banking tools will be unavailable until MCP server is reachable")

        # --- Chutes hot-chute discovery, warmup, and keep-alive -----------------
        # ChutesManager queries the Chutes public catalogue on startup, finds all
        # chutes that currently have active (hot) instances, ranks them by reasoning
        # capability, warms them up, and starts a background keep-alive loop.
        chutes_api_key = os.getenv("CHUTES_API_KEY", "")
        if chutes_api_key:
            from src.ii_agent.llm.chutes_manager import initialise_chutes_manager
            chutes_manager = await initialise_chutes_manager(api_key=chutes_api_key)
            app.state.chutes_manager = chutes_manager
            logger.info(
                f"🔥 Chutes manager ready. Primary: {chutes_manager.get_primary_model()}, "
                f"Fallbacks: {chutes_manager.get_fallback_models()}"
            )
        else:
            logger.warning("⚠️  CHUTES_API_KEY not set — skipping Chutes model discovery and warmup")
            app.state.chutes_manager = None
        # -------------------------------------------------------------------------
        
        # ollama_config = OllamaConfig()
        # ollama_wrapper = OllamaWrapper(ollama_config)
        # await ollama_wrapper.initialize()
        
        # Initialize workspace manager
        from pathlib import Path
        workspace_path = Path(os.getenv("WORKSPACE_PATH", "./workspace"))
        workspace_manager = WorkspaceManager(root=workspace_path)
        
        # Store in app state for ROWBOAT integration
        app.state.mcp_wrapper = mcp_wrapper
        app.state.ollama_wrapper = ollama_wrapper
        app.state.workspace_manager = workspace_manager
        app.state.oauth_token_manager = oauth_token_manager
        
        
        logger.info("✅ All services initialized")
        
    except Exception as e:
        logger.error(f"❌ Startup failed: {e}")
        raise
    
    yield
    
    # Shutdown
    logger.info("🔄 Shutting down...")
    try:
        if mcp_wrapper:
            await mcp_wrapper.close()
        if ollama_wrapper:
            await ollama_wrapper.close()
        logger.info("✅ Shutdown complete")
    except Exception as e:
        logger.error(f"❌ Shutdown error: {e}")

# Create FastAPI app
app = FastAPI(
    title="II-Agent Banking System with ROWBOAT",
    version="2.0.0",
    description="Intelligent Banking Agent with Multi-Agent Workflow Support and OAuth",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],  # Expose all headers
)


@app.get("/")
async def root():
    """Root endpoint with API information."""
    return {
        "service": "II-Agent Banking System",
        "version": "2.0.0",
        "features": [
            "Single Agent Execution",
            "Multi-Agent Workflows (ROWBOAT)",
            "Natural Language Workflow Creation",
            "Real-time WebSocket Support",
            "MCP Tool Integration",
            "OAuth Authentication Support"
        ],
        "endpoints": {
            "health": "/health",
            "single_agent": "/agent/execute",
            "multi_agent": "/rowboat/workflows",
            "oauth_status": "/oauth/status",
            "docs": "/docs"
        },
        "oauth_enabled": os.getenv("ENABLE_OAUTH", "false").lower() == "true"
    }

@app.post("/oauth/refresh")
async def refresh_oauth_token():
    """Manually trigger OAuth token refresh"""
    if not oauth_token_manager:
        raise HTTPException(status_code=400, detail="OAuth not configured")
    
    try:
        token = await oauth_token_manager.get_valid_token()
        if token:
            return {
                "status": "success",
                "token_preview": token[:20] + "...",
                "expires_at": oauth_token_manager._token_expires.isoformat() if oauth_token_manager._token_expires else None
            }
        else:
            raise HTTPException(status_code=401, detail="Failed to refresh token")
    except Exception as e:
        logger.error(f"Token refresh failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/health")
async def health_check():
    """Enhanced health check including ROWBOAT and OAuth status."""
    rowboat_status = {
        "coordinator": False,
        "workflows": len(getattr(app.state, "workflows", {})) if hasattr(app.state, "workflows") else 0
    }
    
    oauth_status = {
        "available": OAUTH_AVAILABLE,
        "enabled": os.getenv("ENABLE_OAUTH", "false").lower() == "true",
        "token_manager": oauth_token_manager is not None,
        "has_valid_token": False,
        "mcp_has_oauth": False
    }
    
    if oauth_token_manager:
        try:
            token = await oauth_token_manager.get_valid_token()
            oauth_status["has_valid_token"] = bool(token)
        except:
            pass
    
    # Check if MCP wrapper has OAuth configured
    if mcp_wrapper and hasattr(mcp_wrapper, 'headers'):
        oauth_status["mcp_has_oauth"] = bool(mcp_wrapper.headers.get("Authorization"))
    
    return {
        "status": "healthy",
        "services": {
            "mcp": mcp_wrapper is not None,
            "ollama": ollama_wrapper is not None,
            "workspace": workspace_manager is not None,
            "rowboat": rowboat_status,
            "oauth": oauth_status
        },
        "timestamp": datetime.now().isoformat()
    }

@app.get("/oauth/status")
async def get_oauth_status():
    """Get detailed OAuth status."""
    status = {
        "oauth_available": OAUTH_AVAILABLE,
        "oauth_enabled": os.getenv("ENABLE_OAUTH", "false").lower() == "true",
        "token_manager_configured": oauth_token_manager is not None,
        "has_valid_token": False,
        "token_expires_at": None,
        "keycloak_url": os.getenv("KEYCLOAK_URL"),
        "keycloak_realm": os.getenv("KEYCLOAK_REALM"),
        "client_id": os.getenv("OAUTH_CLIENT_ID"),
        "mcp_oauth_configured": False
    }
    
    if oauth_token_manager:
        try:
            token = await oauth_token_manager.get_valid_token()
            if token:
                status["has_valid_token"] = True
                if hasattr(oauth_token_manager, '_token_expires'):
                    status["token_expires_at"] = oauth_token_manager._token_expires.isoformat() if oauth_token_manager._token_expires else None
        except Exception as e:
            status["token_error"] = str(e)
            logger.warning(f"Failed to check token validity: {e}")
    
    # Check MCP wrapper OAuth status
    if mcp_wrapper and hasattr(mcp_wrapper, 'headers'):
        status["mcp_oauth_configured"] = bool(mcp_wrapper.headers.get("Authorization"))
    
    return status

@app.post("/agent/execute")
async def execute_agent(request: AgentRequest):
    """Execute a single agent (original functionality) with OAuth support."""
    session_id = request.session_id or str(uuid.uuid4())
    
    context = AgentContext(
        session_id=session_id,
        working_memory={"customer_id": request.customer_id} if request.customer_id else {}
    )
    
    # Use the shared message queue and context manager from app state
    message_queue = app.state.message_queue if hasattr(app.state, 'message_queue') else asyncio.Queue()
    context_manager = app.state.context_manager if hasattr(app.state, 'context_manager') else None
    
    # If context manager doesn't exist, create one
    if not context_manager:
        from src.ii_agent.llm.context_manager.llm_summarizing import LLMSummarizingContextManager
        from src.ii_agent.llm.token_counter import TokenCounter
        
        token_counter = TokenCounter()
        context_manager = LLMSummarizingContextManager(
            client=mcp_wrapper,
            token_counter=token_counter,
            logger=logger,
            token_budget=8192
        )
    
    # Handle OAuth token
    oauth_token = request.oauth_token
    if not oauth_token and oauth_token_manager:
        try:
            oauth_token = await oauth_token_manager.get_valid_token()
        except Exception as e:
            logger.warning(f"Failed to get OAuth token: {e}")
    
    # Update MCP wrapper with token if provided
    if oauth_token and mcp_wrapper:
        mcp_wrapper.update_oauth_token(oauth_token)
    
    # Build per-request tools with banking APIs + DB-backed memory scratchpad
    from src.ii_agent.tools.tool_manager import get_system_tools
    from src.ii_agent.db.manager import DatabaseManager
    import uuid as _uuid_mod

    _session_uuid = _uuid_mod.UUID(session_id)
    _db_manager = DatabaseManager()
    # Ensure the session row exists in PostgreSQL before the agent tries to save events
    try:
        _db_manager.memory_manager.create_session(_session_uuid)
    except Exception:
        pass  # already exists (workspace manager or previous request created it)

    agent_tools = get_system_tools(
        client=mcp_wrapper,
        workspace_manager=workspace_manager,
        message_queue=message_queue,
        tool_args={
            "banking": True,
            "mcp_wrapper": mcp_wrapper,
            "memory_tool": "simple",  # DB-backed scratchpad persisted per session
            "browser": True,
        },
        memory_manager=_db_manager.memory_manager,
        session_id=_session_uuid,
    )
    logger.info(f"Agent tools loaded for session {session_id}: {[t.name for t in agent_tools]}")

    # Create agent using async factory method
    agent = await TCSBancsSpecialistAgent.create(
        client=mcp_wrapper,  # or ollama_wrapper based on request
        tools=agent_tools,
        workspace_manager=workspace_manager,
        message_queue=message_queue,
        logger_for_agent_logs=logger,
        context_manager=context_manager,
        user_role=request.agent_type if hasattr(request, 'agent_type') else "customer",
        mcp_wrapper=mcp_wrapper,
        use_mcp_prompts=True,
        max_output_tokens_per_turn=8192,
        max_turns=10,
        session_id=session_id,
        interactive_mode=False
    )
    
    # Store session
    active_sessions[session_id] = {
        "agent": agent,
        "context": context,
        "status": "running",
        "type": "single_agent"
    }
    
    if session_id in websocket_connections:
        async def stream_events(event: RealtimeEvent):
            await notify_websocket(session_id, {
                "type": "agent_event",
                "event": event.dict()
            })
        
        agent.event_stream.subscribe(stream_events)

    # Execute
    try:
        result = await agent.run_agent(request.goal)
    except AttributeError:
        # If run_agent doesn't exist, try other common method names
        if hasattr(agent, 'execute'):
            result = await agent.execute(request.goal)
        elif hasattr(agent, 'process'):
            result = await agent.process(request.goal)
        else:
            # Fallback to synchronous method if async not available
            result = agent.run_agent(request.goal)
    except Exception as e:
        # Check for auth errors
        if "401" in str(e) or "unauthorized" in str(e).lower():
            raise HTTPException(
                status_code=401,
                detail="Authentication failed. OAuth token may be expired or invalid."
            )
        raise
    
    # Update session
    active_sessions[session_id]["status"] = "completed"
    active_sessions[session_id]["result"] = result
    
    # Notify WebSocket if connected
    if session_id in websocket_connections:
        await notify_websocket(session_id, {
            "type": "agent_completed",
            "result": result
        })
    
    return AgentResponse(
        session_id=session_id,
        status="completed",
        result=result,
        thought_trail=agent.get_thought_trail() if hasattr(agent, 'get_thought_trail') else []
    )

@app.websocket("/ws/agent/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    """WebSocket endpoint for real-time communication with OAuth support."""
    await websocket.accept()
    websocket_connections[session_id] = websocket
    
    logger.info(f"🔌 WebSocket connected: {session_id}")
    
    try:
        # Send connection confirmation with OAuth status
        oauth_status = {
            "enabled": os.getenv("ENABLE_OAUTH", "false").lower() == "true",
            "has_token": False
        }
        
        if oauth_token_manager:
            try:
                token = await oauth_token_manager.get_valid_token()
                oauth_status["has_token"] = bool(token)
            except:
                pass
        
        await websocket.send_text(json.dumps({
            "type": "connected",
            "session_id": session_id,
            "timestamp": datetime.now().isoformat(),
            "capabilities": ["single_agent", "multi_agent", "workflow_streaming"],
            "oauth_status": oauth_status
        }))
        
        # Handle incoming messages
        while True:
            try:
                data = await asyncio.wait_for(websocket.receive_text(), timeout=30.0)
                message = json.loads(data)
                
                await handle_websocket_message(session_id, message, websocket)
                
            except asyncio.TimeoutError:
                # Send heartbeat
                await websocket.send_text(json.dumps({
                    "type": "heartbeat",
                    "timestamp": datetime.now().isoformat()
                }))
                
    except WebSocketDisconnect:
        logger.info(f"🔌 WebSocket disconnected: {session_id}")
    except Exception as e:
        logger.error(f"❌ WebSocket error: {e}")
    finally:
        websocket_connections.pop(session_id, None)

async def handle_websocket_message(session_id: str, message: Dict[str, Any], websocket: WebSocket):
    """Handle incoming WebSocket messages with OAuth support."""
    msg_type = message.get("type")
    
    if msg_type == "get_status":
        if session_id in active_sessions:
            session = active_sessions[session_id]
            await websocket.send_text(json.dumps({
                "type": "status_update",
                "session_id": session_id,
                "status": session["status"],
                "session_type": session.get("type", "single_agent")
            }))
    
    elif msg_type == "update_oauth_token":
        # Handle OAuth token update
        new_token = message.get("oauth_token")
        if new_token and mcp_wrapper:
            mcp_wrapper.update_oauth_token(new_token)
            logger.info("OAuth token updated via WebSocket")
            
            await websocket.send_text(json.dumps({
                "type": "oauth_updated",
                "success": True
            }))
        else:
            await websocket.send_text(json.dumps({
                "type": "oauth_updated",
                "success": False,
                "error": "Invalid token or MCP not initialized"
            }))
    
    elif msg_type == "get_thoughts":
        if session_id in active_sessions:
            agent = active_sessions[session_id].get("agent")
            if agent and hasattr(agent, "get_thought_trail"):
                await websocket.send_text(json.dumps({
                    "type": "thought_trail",
                    "thoughts": agent.get_thought_trail()
                }))
    
    elif msg_type == "get_workflows":
        # Return available workflows
        workflows = getattr(app.state, "workflows", {})
        await websocket.send_text(json.dumps({
            "type": "workflow_list",
            "workflows": list(workflows.keys()),
            "count": len(workflows)
        }))
    
    elif msg_type == "execute_workflow":
        # Execute a workflow via WebSocket
        await websocket.send_text(json.dumps({
            "type": "error",
            "message": "Workflow execution was removed with the rowboat vertical",
        }))

async def notify_websocket(session_id: str, message: Dict[str, Any]):
    """Send message to WebSocket if connected."""
    if session_id in websocket_connections:
        try:
            websocket = websocket_connections[session_id]
            # Add event type for client-side handling
            message["event_stream"] = True
            message["timestamp"] = datetime.now().isoformat()
            await websocket.send_text(json.dumps(message))
        except Exception as e:
            logger.warning(f"Failed to send WebSocket message: {e}")

# Additional endpoints for hybrid operations
@app.post("/hybrid/execute")
async def execute_hybrid(request: Dict[str, Any]):
    """Execute either single agent or workflow based on request."""
    if "workflow_id" in request:
        # Execute workflow
        raise HTTPException(
            status_code=410,
            detail="Workflow execution was removed with the rowboat vertical",
        )
    else:
        # Execute single agent
        return await execute_agent(AgentRequest(**request))

# ======================================================================
# Pi-runner bridge helpers
# ======================================================================

def _get_agent_manager():
    """Lazily create a singleton AgentManager."""
    from src.ii_agent.db.pg_manager import AgentManager
    if not hasattr(_get_agent_manager, "_instance"):
        _get_agent_manager._instance = AgentManager()
    return _get_agent_manager._instance


def _markdown_to_blocks(md: str) -> list[dict]:
    """
    Parse markdown content into structured blocks for the PDF builder.

    Recognizes: headings, bullet lists, markdown tables, bold paragraphs,
    status lines, and plain paragraphs.
    """
    import re as _re

    blocks: list[dict] = []
    lines = md.split("\n")
    i = 0
    first_text_seen = False

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Heading
        hm = _re.match(r'^(#{1,3})\s+(.+)', stripped)
        if hm:
            level = len(hm.group(1))
            blocks.append({"type": "heading", "text": hm.group(2).strip(), "level": min(level, 2)})
            i += 1
            continue

        # Markdown table
        if stripped.startswith("|") and i + 1 < len(lines):
            table_lines = []
            j = i
            while j < len(lines) and lines[j].strip().startswith("|"):
                table_lines.append(lines[j].strip())
                j += 1
            if len(table_lines) >= 3:
                headers = [c.strip() for c in table_lines[0].split("|") if c.strip()]
                rows = []
                for tl in table_lines[2:]:
                    cells = [c.strip() for c in tl.split("|") if c.strip()]
                    if cells:
                        rows.append(cells)
                if headers and rows:
                    blocks.append({"type": "table", "headers": headers, "rows": rows, "title": ""})
                    i = j
                    continue

        # Bullet list
        if _re.match(r'^[-*\u2022]\s+', stripped):
            items = []
            while i < len(lines):
                bm = _re.match(r'^[-*\u2022]\s+(.*)', lines[i].strip())
                if bm:
                    item_text = bm.group(1)
                    item_text = _re.sub(r'\*\*([^*]+)\*\*', r'\1', item_text)
                    item_text = _re.sub(r'\*([^*]+)\*', r'\1', item_text)
                    items.append(item_text.strip())
                    i += 1
                elif lines[i].strip() == "":
                    i += 1
                    break
                else:
                    break
            blocks.append({"type": "bullet_list", "items": items})
            continue

        # Status line
        status_match = _re.match(
            r'^[\u2705\u2713\u2611]\s*(.+)', stripped
        ) or _re.match(r'^[\u274c\u2717\u2612]\s*(.+)', stripped) or _re.match(
            r'^[\u26a0\ufe0f\u26a1]\s*(.+)', stripped
        )
        if status_match:
            label = status_match.group(1).strip()
            label = _re.sub(r'\*\*([^*]+)\*\*', r'\1', label)
            if stripped[0] in "\u2705\u2713\u2611":
                blocks.append({"type": "status", "label": label, "status": "OK"})
            elif stripped[0] in "\u274c\u2717\u2612":
                blocks.append({"type": "status", "label": label, "status": "ERROR"})
            else:
                blocks.append({"type": "status", "label": label, "status": "WARNING"})
            i += 1
            continue

        # Bold line
        if _re.match(r'^\*\*[^*]+\*\*\s*$', stripped):
            text = _re.sub(r'\*\*([^*]+)\*\*', r'\1', stripped)
            blocks.append({"type": "bold_paragraph", "text": text})
            i += 1
            continue

        # Plain paragraph
        para_lines = []
        while i < len(lines):
            cl = lines[i].strip()
            if not cl or cl.startswith("#") or cl.startswith("|") or _re.match(r'^[-*\u2022]\s+', cl):
                break
            cl = _re.sub(r'\*\*([^*]+)\*\*', r'\1', cl)
            cl = _re.sub(r'\*([^*]+)\*', r'\1', cl)
            cl = _re.sub(r'`([^`]+)`', r'\1', cl)
            para_lines.append(cl)
            i += 1

        text = " ".join(para_lines).strip()
        if text:
            if not first_text_seen and not any(b["type"] == "heading" for b in blocks):
                blocks.append({"type": "executive_summary", "text": text})
                first_text_seen = True
            else:
                blocks.append({"type": "paragraph", "text": text})
                first_text_seen = True

    return blocks


async def _execute_bridge_tool(
    tool_name: str,
    tool_input: dict,
    agent_id: str,
    session_id: str,
) -> dict:
    """Route a bridge tool call to the appropriate Python tool implementation.

    This is the central dispatcher for pi-runner -> Python tool execution.
    Each tool_name maps to an existing Python tool class.
    """
    # ── Memory tools ──
    if tool_name == "memory_search":
        try:
            from src.ii_agent.memory.search import MemorySearchManager
            from src.ii_agent.db.connection import get_session_factory
            import uuid as _uuid_mod
            search_mgr = MemorySearchManager(session_factory=get_session_factory())
            _sid = None
            if session_id:
                try:
                    _sid = _uuid_mod.UUID(session_id)
                except (ValueError, AttributeError):
                    pass
            results = search_mgr.search(
                query=tool_input.get("query", ""),
                session_id=_sid,
                max_results=tool_input.get("max_results", 5),
            )
            return {"output": results}
        except Exception as e:
            return {"output": f"memory_search error: {e}"}

    if tool_name == "memory_get":
        try:
            path = tool_input.get("path", "")
            content = Path(path).read_text(encoding="utf-8")
            from_line = tool_input.get("from")
            lines = tool_input.get("lines")
            if from_line is not None:
                content_lines = content.splitlines()
                start = max(0, int(from_line) - 1)
                end = start + int(lines) if lines else len(content_lines)
                content = "\n".join(content_lines[start:end])
            return {"output": content}
        except Exception as e:
            return {"output": f"memory_get error: {e}"}

    # ── MCP/Banking tools — dynamic lookup by mcp_tool_name or tool name ──
    # Search all agents (active sessions + headless session_to_agent registry)
    _mcp_match = None
    _all_agents: list = []
    # Agents from active_sessions dict
    for _sess in active_sessions.values():
        _ag = _sess.get("agent")
        if _ag is not None:
            _all_agents.append(_ag)
    # Agents from session_to_agent registry (headless pi-runner agents)
    _all_agents.extend(list(session_to_agent.values()))

    for _ag in _all_agents:
        if not hasattr(_ag, "tool_manager"):
            continue
        try:
            _tools = _ag.tool_manager.get_tools() if hasattr(_ag.tool_manager, 'get_tools') else getattr(_ag.tool_manager, 'tools', [])
        except Exception:
            _tools = getattr(_ag.tool_manager, 'tools', [])
        for _t in _tools:
            _t_name = getattr(_t, 'name', '')
            _t_mcp = getattr(_t, 'mcp_tool_name', '')
            if _t_name == tool_name or _t_mcp == tool_name:
                _mcp_match = _t
                break
        if _mcp_match:
            break

    if _mcp_match:
        try:
            result = _mcp_match.run_impl(tool_input, None)
            return {"output": result.tool_output if hasattr(result, 'tool_output') else str(result)}
        except Exception as e:
            logger.error("MCP tool '%s' execution error: %s", tool_name, e)
            return {"output": f"{tool_name} error: {e}"}

    # ── Chart tool ──
    if tool_name == "chart":
        try:
            from src.ii_agent.tools.chart_tool import ChartTool
            chart = ChartTool()
            result = chart.run_impl(tool_input, None)
            return {"output": result.tool_output}
        except Exception as e:
            return {"output": f"chart error: {e}"}

    # ── PDF report ──
    if tool_name in ("pdf_report", "prepare_report"):
        try:
            if tool_name == "pdf_report":
                from src.ii_agent.tools.pdf_report_tool import (
                    PdfReportTool, BankingPdfBuilder, _parse_markdown_table
                )
                import re as _re
                from datetime import datetime as _dt

                if "content" in tool_input and "selected_items" not in tool_input:
                    title = tool_input.get("title", "Report")
                    content = tool_input.get("content", "")
                    author = tool_input.get("author", "")

                    builder = BankingPdfBuilder(
                        title=title,
                        subtitle=tool_input.get("headerText", ""),
                        logo_text=author or "ii-agent",
                    )

                    blocks = _markdown_to_blocks(content)

                    for block in blocks:
                        btype = block["type"]
                        if btype == "executive_summary":
                            builder.add_executive_summary(block["text"])
                        elif btype == "heading":
                            builder._draw_section_heading(
                                block["text"], level=block.get("level", 1)
                            )
                        elif btype == "paragraph":
                            builder.add_paragraph(block["text"])
                        elif btype == "bold_paragraph":
                            builder.add_paragraph(block["text"], bold=True)
                        elif btype == "bullet_list":
                            builder.add_bullet_list(block["items"])
                        elif btype == "table":
                            builder.add_table(
                                title=block.get("title", ""),
                                headers=block["headers"],
                                rows=block["rows"],
                            )
                        elif btype == "status":
                            builder.add_status_badge(block["label"], block["status"])

                    if tool_input.get("footerText"):
                        builder.add_notes(tool_input["footerText"])

                    pdf_bytes = builder.render()
                    ts = _dt.now().strftime("%Y%m%d_%H%M%S")
                    safe_name = _re.sub(r'[^\w\-]', '_', title)[:50]

                    ws_root = Path(os.getenv("WORKSPACE_PATH", "./workspace"))
                    reports_dir = ws_root / "reports"
                    reports_dir.mkdir(parents=True, exist_ok=True)
                    pdf_filename = f"{safe_name}_{ts}.pdf"
                    pdf_path = reports_dir / pdf_filename
                    pdf_path.write_bytes(pdf_bytes)
                    size_kb = len(pdf_bytes) / 1024

                    relative_url = f"/workspace/reports/{pdf_filename}"
                    return {"output": (
                        f"\u2705 **Report Generated Successfully**\n\n"
                        f"\U0001f4c4 **{title}**\n"
                        f"\U0001f4e6 Size: {size_kb:.0f} KB\n\n"
                        f"[Download Report]({relative_url})"
                    )}
                else:
                    from src.ii_agent.utils.workspace_manager import WorkspaceManager as _WM
                    ws = _WM(root=Path("./workspace"))
                    tool = PdfReportTool(workspace_manager=ws)
                    result = tool.run_impl(tool_input, None)
                    return {"output": result.tool_output}
            else:
                from src.ii_agent.tools.conversation_report_tool import PrepareReportTool
                tool = PrepareReportTool()
                result = tool.run_impl(tool_input, None)
                return {"output": result.tool_output}
        except Exception as e:
            logger.error("pdf_report bridge error: %s", e, exc_info=True)
            return {"output": f"{tool_name} error: {e}"}

    # ── Cron tool ──
    if tool_name == "cron":
        try:
            from src.ii_agent.tools.cron_tool import CronTool
            cron = CronTool()
            result = cron.run_impl(tool_input, None)
            return {"output": result.tool_output}
        except Exception as e:
            return {"output": f"cron error: {e}"}

    # ── Email tools ──
    if tool_name.startswith("email_"):
        try:
            from src.ii_agent.tools.email_tools import email_tools_available, get_email_tools
            if not email_tools_available():
                return {"output": "Email not configured (II_MAIL_USER/II_MAIL_PASSWORD not set)"}
            email_tools = get_email_tools(message_queue=asyncio.Queue())
            for et in email_tools:
                if et.name == tool_name:
                    result = et.run_impl(tool_input, None)
                    return {"output": result.tool_output}
            return {"output": f"Email tool '{tool_name}' not found"}
        except Exception as e:
            return {"output": f"{tool_name} error: {e}"}

    # ── Canvas eval/snapshot (forwarded to frontend) ──
    if tool_name in ("canvas_eval", "canvas_snapshot"):
        return {"output": f"{tool_name} must be handled via WebSocket events, not HTTP bridge"}

    return {"output": f"Unknown bridge tool: {tool_name}"}


# ======================================================================
# Pi-runner bridge endpoints
# ======================================================================

# NOTE: by-name route MUST come before {skill_id} to avoid FastAPI matching
# "by-name" as a skill_id parameter.
@app.get("/api/agents/{agent_id}/skills/by-name/{skill_name}/text")
async def get_skill_text_by_name(agent_id: str, skill_name: str):
    """Return the full skill_text for a skill identified by name.

    Used by pi-runner's read_skill tool for lazy-loading skill instructions.
    """
    logger.info("BRIDGE /api/agents/%s/skills/by-name/%s/text: request received", agent_id, skill_name)
    try:
        import uuid as _uuid_mod
        mgr = _get_agent_manager()
        skills = mgr.list_skills_by_agent(_uuid_mod.UUID(agent_id), enabled_only=True)
        for skill in skills:
            if skill.get("name", "").lower() == skill_name.lower():
                return {"skill_text": skill.get("skill_text", ""), "name": skill["name"]}
        raise HTTPException(status_code=404, detail=f"Skill '{skill_name}' not found")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error reading skill text: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/internal/tool-execute")
async def internal_tool_execute(request: Request):
    """Execute a Python-side tool on behalf of pi-runner.

    Pi-runner's bridge tools call this endpoint when they need to execute
    tools that live in the Python backend (chart, pdf_report, memory_search,
    banking MCP, email, cron, canvas_eval, canvas_snapshot).

    Body: { tool_name, input, agent_id, session_id }
    Returns: { output, artifacts? }
    """
    raw_body = await request.body()
    logger.info("BRIDGE /api/internal/tool-execute: raw=%s", raw_body[:500])
    try:
        body = json.loads(raw_body)
    except json.JSONDecodeError as e:
        logger.error("BRIDGE tool-execute JSON parse error: %s, raw=%s", e, raw_body[:200])
        return JSONResponse({"error": f"Invalid JSON: {e}"}, status_code=400)

    try:
        tool_name = body.get("tool_name", "")
        tool_input = body.get("input", {})
        agent_id_val = body.get("agent_id", "")
        session_id_val = body.get("session_id", "")
        logger.info("BRIDGE tool-execute parsed: tool_name=%s, tool_input=%s", tool_name, str(tool_input)[:300])

        if not tool_name:
            raise HTTPException(status_code=400, detail="tool_name required")

        result = await _execute_bridge_tool(tool_name, tool_input, agent_id_val, session_id_val)
        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Internal tool-execute error ({body.get('tool_name', '?')}): {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/internal/a2ui-push")
async def internal_a2ui_push(request: Request):
    """Push A2UI messages to the frontend on behalf of pi-runner's canvas tool.

    Body: { surface_id, messages, is_update, agent_id, session_id }
    """
    try:
        body = await request.json()
        surface_id = body.get("surface_id", "")
        messages = body.get("messages", [])
        is_update = body.get("is_update", False)

        if not surface_id or not messages:
            raise HTTPException(status_code=400, detail="surface_id and messages required")

        from src.ii_agent.core.event import Event, EventType

        event_payload = {
            "surfaceId": surface_id,
            "messages": messages,
            "is_update": is_update,
        }

        # Broadcast to all connected WebSocket clients
        for ws in list(websocket_connections.values()):
            try:
                await ws.send_json({
                    "type": "agent_event",
                    "event": {
                        "type": EventType.A2UI_SURFACE.value,
                        "data": event_payload,
                    },
                })
            except Exception:
                pass

        return {"status": "ok", "surfaceId": surface_id}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Internal a2ui-push error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/internal/message")
async def internal_message(request: Request):
    """Send a message to the frontend on behalf of pi-runner's message tool.

    Body: { content, metadata, agent_id, session_id }
    """
    raw_body = await request.body()
    logger.info("BRIDGE /api/internal/message: raw=%s", raw_body[:500])
    try:
        body = json.loads(raw_body)
    except json.JSONDecodeError as e:
        logger.error("BRIDGE message JSON parse error: %s, raw=%s", e, raw_body[:200])
        return JSONResponse({"error": f"Invalid JSON: {e}"}, status_code=400)

    try:
        content = body.get("content", "")
        logger.info("BRIDGE message parsed: content=%s", str(content)[:300])

        if not content:
            raise HTTPException(status_code=400, detail="content required")

        # Broadcast as agent message to all connected WebSocket clients
        for ws in list(websocket_connections.values()):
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


def main():
    """Main entry point."""
    host = os.getenv("II_AGENT_HOST", "0.0.0.0")
    port = int(os.getenv("II_AGENT_PORT", "9000"))
    
    logger.info(f"🚀 Starting II-Agent with ROWBOAT on {host}:{port}")
    logger.info(f"📚 API Documentation available at http://{host}:{port}/docs")
    logger.info(f"🔧 ROWBOAT endpoints available at http://{host}:{port}/rowboat/")
    _oauth_flag = os.getenv("ENABLE_OAUTH", "false").lower() == "true"
    logger.info(f"🔐 OAuth support: {'Enabled' if _oauth_flag else 'Disabled'}")
    
    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info"
    )

if __name__ == "__main__":
    main()