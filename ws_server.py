#!/usr/bin/env python3
"""
FastAPI WebSocket Server for the Agent with OAuth support.

This script provides a WebSocket interface for interacting with the Agent,
allowing real-time communication with a frontend application.
"""

from datetime import datetime
import io
import os
import argparse
import asyncio
import json
import logging
import sys
import uuid
from pathlib import Path
from typing import Dict, List, Set, Any, Optional
from dotenv import load_dotenv

load_dotenv()

import jwt
import uvicorn
from fastapi import (
    FastAPI,
    WebSocket,
    WebSocketDisconnect,
    Request,
)

from fastapi.middleware.cors import CORSMiddleware
import anyio
from sqlalchemy import asc, text

from src.ii_agent.core.event import RealtimeEvent, EventType
from src.ii_agent.db.models import Event
from src.ii_agent.utils.constants import DEFAULT_MODEL
from utils import parse_common_args, create_workspace_manager_for_connection
from src.ii_agent.agents.anthropic_fc import AnthropicFC
from src.ii_agent.agents.pi_native_agent import PiNativeAgent
from src.ii_agent.agents.tcs_bancs_specialist_agent import TCSBancsSpecialistAgent
from wrappers.mcp_client_wrapper import MCPClientWrapper
from src.ii_agent.agents.base import BaseAgent
# tool_loop_detection helpers (detect_tool_call_loop / record_*) moved with
# _execute_bridge_tool to src/ii_agent/server/websocket/bridge.py.
from src.ii_agent.agents.session_registry import get_tool_history, clear_tool_history
from src.ii_agent.llm.base import LLMClient
from src.ii_agent.utils import WorkspaceManager
# `get_client` LLM-factory moved into deps.map_model_name_to_client; the
# WebSocket handler still uses it indirectly via map_model_name_to_client.
from src.ii_agent.utils.prompt_generator import enhance_user_prompt

from fastapi.staticfiles import StaticFiles

from src.ii_agent.llm.context_manager.llm_summarizing import LLMSummarizingContextManager
from src.ii_agent.llm.token_counter import TokenCounter
from src.ii_agent.db.manager import DatabaseManager
from src.ii_agent.tools import get_system_tools
from src.ii_agent.prompts.system_prompt import (
    SYSTEM_PROMPT,
    SYSTEM_PROMPT_WITH_SEQ_THINKING,
    CHART_INSTRUCTIONS,
)

# Create a logger
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
logger = logging.getLogger("websocket_server")
logger.setLevel(logging.DEBUG)

# Add file handler for persistent logging
handler = logging.FileHandler('websocket_server.log', encoding='utf-8')
handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
logger.addHandler(handler)

# Try to import UI mode instructions - handle gracefully if they don't exist
try:
    from src.ii_agent.prompts.ui_modes import (
        AGENTIC_UI_INSTRUCTIONS,
        AG_UI_ENFORCEMENT,
        TRADITIONAL_UI_INSTRUCTIONS
    )
    UI_MODES_AVAILABLE = True
except ImportError:
    # Fallback if ui_modes.py doesn't exist yet
    AGENTIC_UI_INSTRUCTIONS = ""
    AG_UI_ENFORCEMENT = ""
    TRADITIONAL_UI_INSTRUCTIONS = ""
    UI_MODES_AVAILABLE = False
    logger.warning("UI modes module not available. Using fallback empty instructions.")

# Debug: Verify imports
try:
    if UI_MODES_AVAILABLE:
        logger.debug(f"[IMPORT CHECK] UI modes available from ui_modes.py")
        logger.debug(f"[IMPORT CHECK] AGENTIC_UI length: {len(AGENTIC_UI_INSTRUCTIONS)}")
        logger.debug(f"[IMPORT CHECK] TRADITIONAL_UI length: {len(TRADITIONAL_UI_INSTRUCTIONS)}")
    else:
        # Check if they exist in system_prompt.py (legacy)
        from src.ii_agent.prompts.system_prompt import AGENTIC_UI_INSTRUCTIONS as LEGACY_AGENTIC
        from src.ii_agent.prompts.system_prompt import AG_UI_ENFORCEMENT as LEGACY_ENFORCE
        if LEGACY_AGENTIC:
            logger.debug(f"[IMPORT CHECK] Legacy AGENTIC_UI found in system_prompt.py - length: {len(LEGACY_AGENTIC)}")
            AGENTIC_UI_INSTRUCTIONS = LEGACY_AGENTIC
            AG_UI_ENFORCEMENT = LEGACY_ENFORCE
except Exception as e:
    logger.debug(f"[IMPORT ERROR] Failed to check UI constants: {e}")

logger.debug(f"[DEBUG] UI_MODES_AVAILABLE: {UI_MODES_AVAILABLE}")
logger.debug(f"[DEBUG] TRADITIONAL_UI_INSTRUCTIONS length: {len(TRADITIONAL_UI_INSTRUCTIONS)}")
if TRADITIONAL_UI_INSTRUCTIONS:
    logger.debug(f"[DEBUG] First 100 chars: {TRADITIONAL_UI_INSTRUCTIONS[:100]}")
else:
    logger.debug("[DEBUG] TRADITIONAL_UI_INSTRUCTIONS is EMPTY!")
# OAuth imports
try:
    from src.ii_agent.utils.oauth_utils import OAuthTokenManager
    OAUTH_AVAILABLE = True
except ImportError:
    OAUTH_AVAILABLE = False
    logger.warning("OAuth utilities not available. OAuth features will be disabled.")

# ───────── Phase 1 extraction: foundation modules ─────────
# Constants, state, helpers, and lifespan hooks have been extracted to
# src/ii_agent/server/{constants,state,deps,lifespan}.py — re-imported
# here for backwards compatibility with the existing route handlers
# that still live in this file. See tasks/ws-extraction-todo.md.
#
# Mutable containers (dicts/sets) are imported by name — mutation reaches
# the same underlying object whether accessed as `active_connections` or
# `state.active_connections`. Names that get *rebound* (oauth_token_manager,
# global_args, _server_port) STILL live in this file as canonical (Phase 1
# deferral); deps.py reads them via the `_get_global_args()` shim.
import re as _re  # used by some route handlers below

from src.ii_agent.server.constants import (
    MAX_OUTPUT_TOKENS_PER_TURN,
    MAX_TURNS,
    _PENDING_REPLY_TTL_SECONDS,
    BRANDING_CONFIG,
    _MAX_WORKSPACE_FILE_BYTES,
)
from src.ii_agent.server.state import (
    active_connections,
    active_agents,
    active_tasks,
    message_processors,
    injection_pollers,
    active_mcp_wrappers,
    connection_to_session,
    _session_device_map,
    _session_principal_map,
    _active_office_buses,
    _office_pending_reply,
)
# BFF spec P1 (C2/C9): legacy-operator Principal for the additive seam.
from src.ii_agent.server.auth import legacy_operator
from src.ii_agent.server.deps import (
    _estimate_query_complexity,
    _looks_like_awaiting_reply,
    _broadcast_reauth_needed,
    send_event,
    send_error_event,
    normalize_model_name,
    map_model_name_to_client,
    get_prompt_with_ui_mode,
    _resolve_session_workspace,
    _validate_session_owner,
    _get_agent_manager,
)
from src.ii_agent.server.lifespan import register_lifespan_hooks
# ───────── end Phase 1 extraction imports ─────────


# Create FastAPI app
app = FastAPI(title="Agent WebSocket API with OAuth Support")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allows all origins
    allow_credentials=False,  # Must be False when allow_origins=["*"] (browser CORS spec)
    allow_methods=["*"],  # Allows all methods
    allow_headers=["*"],  # Allows all headers
)


# startup_db() moved to src/ii_agent/server/lifespan.py and registered
# via register_lifespan_hooks(app) (called below, after the Phase 1
# extraction import block runs).
register_lifespan_hooks(app)

# ───────── Phase 2 extraction: loose routers ─────────
# 11 routes (system / uploads / sessions / profile / greeting) live in
# src/ii_agent/server/routers/*.py. Each module exports a `router`
# (APIRouter) we mount here. New routers added in later phases follow
# the same pattern. See tasks/ws-extraction-todo.md.
from src.ii_agent.server.routers import (
    system as _system_router,
    uploads as _uploads_router,
    sessions as _sessions_router,
    profile as _profile_router,
    greeting as _greeting_router,
)
app.include_router(_system_router.router)
app.include_router(_uploads_router.router)
app.include_router(_sessions_router.router)
app.include_router(_profile_router.router)
app.include_router(_greeting_router.router)
# ───────── end Phase 2 router mounts ─────────

# ───────── Phase 3 extraction: domain routers ─────────
# 26 routes (agents / skills / workflows / scheduled-tasks). All share the
# `_get_agent_manager()` singleton via deps.py — no other coupling.
from src.ii_agent.server.routers import (
    agents as _agents_router,
    skills as _skills_router,
    workflows as _workflows_router,
    scheduled_tasks as _scheduled_tasks_router,
)
app.include_router(_agents_router.router)
app.include_router(_skills_router.router)
app.include_router(_workflows_router.router)
app.include_router(_scheduled_tasks_router.router)
# ───────── end Phase 3 router mounts ─────────

# ───────── Phase 4 extraction: office routers ─────────
# 24 routes (offices CRUD + workspace files + office-chat triad).
# The triad shares state._office_pending_reply and state._active_office_buses
# — extracted as one router file because of that coupling.
from src.ii_agent.server.routers import (
    offices as _offices_router,
    office_chat as _office_chat_router,
)
app.include_router(_offices_router.router)
app.include_router(_office_chat_router.router)
# ───────── end Phase 4 router mounts ─────────

# ───────── Phase 5 extraction: internal-bridge router ─────────
# 3 routes (/api/internal/*) called by pi-runner. The dispatcher itself
# (_execute_bridge_tool, ~810 lines) lives in
# src/ii_agent/server/websocket/bridge.py because it needs the WebSocket
# state registries.
from src.ii_agent.server.routers import internal as _internal_router
app.include_router(_internal_router.router)
# ───────── end Phase 5 router mounts ─────────
#
# NOTE: The /ws WebSocket handler (~2,500 lines plus 5 support functions
# create_agent_for_connection, process_agent_messages,
# poll_inter_agent_injections, run_agent_async, cleanup_connection)
# remains in this file — see tasks/ws-extraction-todo.md "Phase 5 deferral"
# for rationale. The handler is one tightly-coupled subsystem that touches
# every state dict and the global_args / _server_port rebinds in main().
# Moving it requires its own dedicated phase with end-to-end WS testing
# (interrupts, subagent spawning, MCP tool calls, reconnection).


# State containers (active_connections, active_agents, etc.) are imported
# at the top of this file from src/ii_agent/server/state.py. Helpers
# (_pending_reply_*, _looks_like_awaiting_reply, _broadcast_reauth_needed)
# come from server/deps.py. BRANDING_CONFIG / _PENDING_REPLY_TTL_SECONDS
# come from server/constants.py. See Phase 1 extraction block at the top.

# Import shared session registry (used by HeadlessAgentFactory + sessions_send auto-wake).
# Kept here because it has additional names (`session_to_agent`,
# register/unregister) that some routes import via `from ws_server import …`.
from src.ii_agent.agents.session_registry import (
    session_to_agent,
    register_session as _register_session,
    unregister_session as _unregister_session,
)

# Globals that get rebound at runtime — STILL canonical here (Phase 1
# deferred). See state.py "DEFERRED to Phase 2" note.
global_args = None
_server_port: int = 9001  # Set in main() — used by pi-runner bridge
oauth_token_manager = None  # set in startup() below

# ── Tool loop detection replaces the old budget system ──
# (see tool_loop_detection.py and session_registry.get_tool_history)

@app.on_event("startup")
async def startup():
    """Initialize OAuth token manager on startup"""
    global oauth_token_manager
    
    if OAUTH_AVAILABLE and os.getenv("ENABLE_OAUTH", "false").lower() == "true":
        oauth_token_manager = OAuthTokenManager.from_env(on_reauth_needed=_broadcast_reauth_needed)
        if oauth_token_manager:
            logger.info("OAuth token manager initialized for WebSocket server")
            try:
                # Try to get initial token
                token = await oauth_token_manager.get_valid_token()
                if token:
                    logger.info("OAuth token available and valid")
            except Exception as e:
                logger.warning(f"Failed to get initial OAuth token: {e}")
        else:
            logger.info("OAuth enabled but token manager not configured")
    else:
        logger.info("OAuth support disabled or not available")

    # Discover live hot Chutes models in background (non-blocking)
    chutes_api_key = os.getenv("CHUTES_API_KEY", "")
    if chutes_api_key:
        async def _init_chutes_background():
            try:
                from src.ii_agent.llm.chutes_manager import initialise_chutes_manager
                mgr = await initialise_chutes_manager(api_key=chutes_api_key)
                logger.info(
                    f"[ChutesManager] Ready. Primary: {mgr.get_primary_model()}, "
                    f"Fallbacks: {mgr.get_fallback_models()}"
                )
            except Exception as e:
                logger.warning(f"ChutesManager background init failed (non-fatal): {e}")

        asyncio.create_task(_init_chutes_background())
        logger.info("ChutesManager discovery started in background — live models available shortly")
    else:
        logger.info("CHUTES_API_KEY not set — /api/models will return static list only")

    # Start session cleanup daemon
    try:
        from src.ii_agent.db.memory_manager import MemoryManager
        from src.ii_agent.db.session_cleanup import SessionCleanupDaemon

        mm = MemoryManager()
        app.state.cleanup_daemon = SessionCleanupDaemon(mm)
        app.state.cleanup_daemon.start()
        logger.info("Session cleanup daemon started")
    except Exception as e:
        logger.warning(f"Could not start session cleanup daemon: {e}")

    # Start scheduled task daemon (P1 — cron-like recurring agent execution)
    try:
        from src.ii_agent.db.scheduled_task_daemon import ScheduledTaskDaemon

        sched_mgr = _get_agent_manager()
        app.state.scheduled_task_daemon = ScheduledTaskDaemon(sched_mgr)
        app.state.scheduled_task_daemon.start()
        logger.info("Scheduled task daemon started")
    except Exception as e:
        logger.warning(f"Could not start scheduled task daemon: {e}")

# send_event / send_error_event moved to src/ii_agent/server/deps.py
# (re-imported at top of file).


# normalize_model_name / map_model_name_to_client / get_prompt_with_ui_mode
# moved to src/ii_agent/server/deps.py (re-imported at top of file).


async def create_agent_for_connection(  # Make it async
    client: LLMClient,
    session_id: uuid.UUID,
    workspace_manager: WorkspaceManager,
    websocket: WebSocket,
    tool_args: Dict[str, Any],
    mcp_wrapper: Optional[MCPClientWrapper] = None,
):
    """Create a new agent instance for a websocket connection."""
    global global_args
    device_id = websocket.query_params.get("device_id")
    # `agent_def` is referenced later (line ~851 for sender_name resolution) and
    # must exist as a name before any conditional checks. This function doesn't
    # naturally produce one — it's only set when the caller picks a DB agent
    # via the websocket endpoint. Default to None so the `if agent_def else ...`
    # fallback works instead of raising NameError.
    agent_def: Optional[Dict[str, Any]] = None
    
    # Setup logging (same as before)
    logger_for_agent_logs = logging.getLogger(f"agent_logs_{id(websocket)}")
    logger_for_agent_logs.setLevel(logging.DEBUG)
    logger_for_agent_logs.propagate = False

    if not logger_for_agent_logs.handlers:
        logger_for_agent_logs.addHandler(
            logging.FileHandler(global_args.logs_path, encoding="utf-8")
        )
        if not global_args.minimize_stdout_logs:
            import sys, io
            # Wrap stdout to handle emojis on Windows cp1252 consoles
            _utf8_stream = io.TextIOWrapper(
                sys.stdout.buffer, encoding="utf-8", errors="replace"
            )
            logger_for_agent_logs.addHandler(logging.StreamHandler(_utf8_stream))

    # Initialize database manager
    db_manager = DatabaseManager()

    # Create a new session
    db_manager.create_session(
        device_id=device_id,
        session_uuid=session_id,
        workspace_path=workspace_manager.root,
    )
    # Track session→device_id for office discovery
    _session_device_map[str(session_id)] = str(device_id or "")
    # BFF spec P1 (C2): additive Principal seam. legacy_operator keeps
    # principal.id == device_id, so the operator UI is byte-identical and
    # the future C5 re-key hash stays stable. Nothing in the P1 hot path
    # reads this yet; reversible via AUTH_LEGACY_FALLBACK.
    _session_principal_map[str(session_id)] = legacy_operator(device_id)
    logger_for_agent_logs.info(
        f"Created new session {session_id} with workspace at {workspace_manager.root}"
    )

    # Initialize token counter
    token_counter = TokenCounter()

    # Choose context manager based on model type.
    # Ollama models use "name:tag" format (e.g. "llama3.1:8b", "mistral:latest").
    # Cloud/Chutes models use "org/name" or bare slugs — they must NOT be matched
    # by name keywords like "llama" or "mistral" which appear in many cloud model names
    # (e.g. "Llama-4-Maverick", "DeepSeek-R1-Distill-Llama-70B", "Mistral-Small-24B").
    _is_ollama_model = bool(
        client.model_name
        and ":" in client.model_name
        and "/" not in client.model_name
    )
    if _is_ollama_model:
        from src.ii_agent.llm.ollama import OllamaContextManager, OllamaAdaptiveContextManager
        
        context_strategy = tool_args.get("context_strategy", "adaptive")
        
        if context_strategy == "adaptive":
            context_manager = OllamaAdaptiveContextManager(
                token_counter=token_counter,
                logger=logger_for_agent_logs,
                token_budget=4096,
                model_name=client.model_name,
                client=client
            )
            logger_for_agent_logs.info(f"Using adaptive context strategy for Ollama model: {client.model_name}")
        else:
            context_manager = OllamaContextManager.create(
                token_counter=token_counter,
                logger=logger_for_agent_logs,
                token_budget=4096,
                strategy=context_strategy,
                client=client if context_strategy == "summarizing" else None
            )
            logger_for_agent_logs.info(f"Using {context_strategy} context strategy for Ollama")
    else:
        from src.ii_agent.core.context_window_guard import resolve_context_window
        # Use client.model_name (same source used elsewhere in this function at
        # lines 621, 635, 638). A previous rename left `model_id` referenced
        # here without ever being defined → NameError when AnthropicFC path is hit.
        _ws_ctx = resolve_context_window(model_name=client.model_name)
        context_manager = LLMSummarizingContextManager(
            client=client,
            token_counter=token_counter,
            logger=logger_for_agent_logs,
            token_budget=_ws_ctx.tokens,
        )

    # Initialize queue
    queue = asyncio.Queue()
    
    # Prepare MCP tools if enabled (matching CLI)
    mcp_tools = []
    if mcp_wrapper and tool_args.get("enable_mcp", False):
        try:
            from src.ii_agent.tools.mcp_tool_adapter import create_mcp_tool_adapters
            
            if tool_args.get("banking_mode", False):
                # Use banking mode to get only the 3 core tools
                mcp_tools = create_mcp_tool_adapters(
                    mcp_wrapper=mcp_wrapper,
                    banking_mode=True
                )
                logger_for_agent_logs.info(f"Created {len(mcp_tools)} banking tool adapters")
                for tool in mcp_tools:
                    logger_for_agent_logs.info(f"  - Banking tool: {tool.name}")
            else:
                # Standard mode - get all tools
                mcp_tools = create_mcp_tool_adapters(
                    mcp_wrapper=mcp_wrapper,
                    include_deprecated=False,
                    categories=tool_args.get("mcp_categories"),
                    tags=tool_args.get("mcp_tags")
                )
                logger_for_agent_logs.info(f"Standard mode: Created {len(mcp_tools)} MCP tool adapters")
                
        except Exception as e:
            logger_for_agent_logs.error(f"Failed to create MCP tools: {e}")
            import traceback
            traceback.print_exc()
    
    # Before creating tools, ensure tool_args includes sequential_thinking for banking mode
    if tool_args.get("banking_mode", False):
        tool_args["sequential_thinking"] = True
        tool_args["memory_tool"] = "compactify-memory"

    # Get system tools based on configuration
    if tool_args.get("mcp_tools_only", False) and mcp_tools:
        # Use only MCP tools plus essential communication tools
        from src.ii_agent.tools.message_tool import MessageTool
        from src.ii_agent.tools.complete_tool import ReturnA2UIToUserTool
        from src.ii_agent.prompts.a2ui_instructions import A2UI_PROMPT_INSTRUCTIONS

        # NOTE: ReturnControlToUserTool / CompleteTool is NOT added here
        # because AgentToolManager automatically adds it as self.complete_tool.
        tools = [
            MessageTool(),
            ReturnA2UIToUserTool(),
        ] + mcp_tools
        
        logger_for_agent_logs.info(f"MCP-only mode: {len(tools)} tools total")
    else:
        # Get standard system tools
        tools = get_system_tools(
            client=client,
            workspace_manager=workspace_manager,
            message_queue=queue,
            container_id=global_args.docker_container_id,
            ask_user_permission=global_args.needs_permission,
            tool_args=tool_args,
        )
        
        # Add MCP tools if available
        if mcp_tools:
            tools.extend(mcp_tools)
            logger_for_agent_logs.info(f"Mixed mode: {len(tools)} tools total ({len(mcp_tools)} MCP + {len(tools) - len(mcp_tools)} system)")

        # Add A2UI tool in banking mode (standard-tools path)
        if tool_args.get("banking_mode"):
            from src.ii_agent.tools.complete_tool import ReturnA2UIToUserTool
            tools.append(ReturnA2UIToUserTool())
            logger_for_agent_logs.info("Added ReturnA2UIToUserTool for banking mode")

    # Get UI mode from tool_args with proper default
    ui_mode = tool_args.get("ui_mode", "traditional")  # DEFAULT TO TRADITIONAL
    
    # Determine base system prompt
    base_prompt = SYSTEM_PROMPT_WITH_SEQ_THINKING if tool_args.get("sequential_thinking", False) else SYSTEM_PROMPT

    # Apply UI mode instructions using the new function
    # NOTE: For banking mode, TCSBancsSpecialistAgent.create() applies UI mode internally,
    # so we pass the raw base_prompt to avoid DOUBLE application of TRADITIONAL_UI_INSTRUCTIONS.
    if tool_args.get("banking_mode", False) and mcp_wrapper:
        system_prompt = base_prompt
        logger.info(f"[UI MODE] Skipping ws_server UI mode for banking — agent applies it internally")
    else:
        system_prompt = get_prompt_with_ui_mode(base_prompt, ui_mode, logger)
    
    # NOTE: A2UI instructions are injected inside TCSBancsSpecialistAgent.create()
    # AFTER _apply_ui_mode_instructions so they take final precedence over TRADITIONAL_UI_INSTRUCTIONS.

    # ── Skill injection (OpenClaw self-evolving agent pattern) ────────
    # Scan skills/ directory and inject available skills into system prompt.
    # Agent reads SKILL.md files at runtime; new skills written by the agent
    # appear in subsequent sessions automatically.
    try:
        from src.ii_agent.skills.loader import load_skills, build_skills_prompt
        workspace_path = workspace_manager.root if workspace_manager else None
        skills = load_skills(workspace_dir=workspace_path)
        if skills:
            skills_prompt = build_skills_prompt(skills)
            system_prompt = system_prompt + "\n" + skills_prompt
            logger.info(f"[SKILLS] Injected {len(skills)} skills into system prompt")
        else:
            logger.info("[SKILLS] No eligible skills found")
    except Exception as e:
        logger.warning(f"[SKILLS] Skill loading failed (non-fatal): {e}")

    # Log the final configuration
    logger.info(f"[AGENT CONFIG] Sequential thinking: {tool_args.get('sequential_thinking', False)}")
    logger.info(f"[AGENT CONFIG] UI mode: {ui_mode}")
    logger.info(f"[AGENT CONFIG] Banking mode: {tool_args.get('banking_mode', False)}")
    logger.info(f"[AGENT CONFIG] Prompt length: {len(system_prompt)}")

    # Create appropriate agent based on mode - MATCHING CLI EXACTLY
    if tool_args.get("banking_mode", False) and mcp_wrapper:
        # Banking mode: Use TCSBancsSpecialistAgent (extends AnthropicFC)
        logger_for_agent_logs.info("Creating TCS BaNCS Specialist Agent...")
        
        agent = await TCSBancsSpecialistAgent.create(
            system_prompt=system_prompt,  # Pass prompt WITH A2UI instructions; agent merges banking context & UI mode on top
            client=client,
            tools=tools,
            workspace_manager=workspace_manager,
            message_queue=queue,
            logger_for_agent_logs=logger_for_agent_logs,
            context_manager=context_manager,
            user_role=tool_args.get("user_role", "customer"),
            mcp_wrapper=mcp_wrapper,
            use_mcp_prompts=True,  # Enable MCP prompts
            ui_mode=ui_mode,  # Pass UI mode
            max_output_tokens_per_turn=MAX_OUTPUT_TOKENS_PER_TURN,
            max_turns=MAX_TURNS,
            session_id=session_id,
            interactive_mode=True,
            websocket=websocket
        )
        
        # Log MCP prompt status
        if agent.is_mcp_enabled():
            available_prompts = await agent.get_available_prompts()
            logger_for_agent_logs.info(f"MCP prompts loaded: {available_prompts}")
        else:
            logger_for_agent_logs.info("Using local prompts (MCP prompts not available)")
            
        logger_for_agent_logs.info("TCS BaNCS Specialist Agent created")
        
    else:
        # Standard mode: Use AnthropicFC
        logger_for_agent_logs.info("Creating standard AnthropicFC agent...")
        
        agent = AnthropicFC(
            system_prompt=system_prompt,
            client=client,
            tools=tools,
            workspace_manager=workspace_manager,
            message_queue=queue,
            logger_for_agent_logs=logger_for_agent_logs,
            context_manager=context_manager,
            max_output_tokens_per_turn=MAX_OUTPUT_TOKENS_PER_TURN,
            max_turns=MAX_TURNS,
            websocket=websocket,
            session_id=session_id,
            interactive_mode=True
        )
        
        logger_for_agent_logs.info("AnthropicFC agent created")

    # Store references
    agent.session_id = session_id
    agent.db_manager = db_manager
    agent.mcp_wrapper = mcp_wrapper

    # ── Wire up async sub-agent completion injection (OpenClaw auto-announce) ──
    # SpawnSubagentTool has a completion_queue; connect it to the parent
    # agent's _pending_injections so background child completions get
    # injected as synthetic user messages into the parent's turn loop.
    if hasattr(agent, '_pending_injections'):
        for tool in tools:
            if hasattr(tool, 'completion_queue'):
                # Share the same queue object — SpawnSubagentTool pushes,
                # AnthropicFC._drain_pending_injections() pops.
                agent._pending_injections = tool.completion_queue
                logger_for_agent_logs.info(
                    "Wired sub-agent completion queue to parent agent"
                )
                break
        # Wire up sessions_send with the live session registry + agent_manager for auto-wake
        _agent_display = agent_def.get("name", "Agent") if agent_def else "Agent"
        for tool in tools:
            if hasattr(tool, '_session_registry') and hasattr(tool, 'name') and tool.name == 'sessions_send':
                tool._session_registry = session_to_agent
                tool._sender_name = _agent_display  # So auto-woken agents see the real sender name
                try:
                    tool._agent_manager = _get_agent_manager()
                except Exception:
                    pass  # auto-wake just won't be available
                # Wire websocket for announce step (async ping-pong completion)
                if hasattr(tool, '_websocket'):
                    tool._websocket = websocket
                logger_for_agent_logs.info(
                    "Wired sessions_send tool to live session registry + agent_manager (sender=%s)",
                    _agent_display,
                )
                break

        # Wire up CronTool's injection queue so cron firings reach the agent
        for tool in tools:
            if hasattr(tool, '_injection_queue') and hasattr(tool, 'name') and tool.name == 'cron':
                tool._injection_queue = agent._pending_injections
                logger_for_agent_logs.info(
                    "Wired cron tool injection queue to parent agent"
                )
                break

        # Wire up CanvasTool with pending_injections for async eval/snapshot results
        for tool in tools:
            if hasattr(tool, 'IS_CANVAS_TOOL') and tool.IS_CANVAS_TOOL:
                tool._pending_injections = agent._pending_injections
                logger_for_agent_logs.info(
                    "Wired canvas tool to parent agent pending_injections"
                )
                break

        # Wire up ReadSkillTool with filesystem skill catalog (legacy path)
        for tool in tools:
            if hasattr(tool, 'IS_READ_SKILL_TOOL') and tool.IS_READ_SKILL_TOOL:
                _fs_skills_legacy = []
                try:
                    from src.ii_agent.skills.loader import load_skills as _load_skills
                    _ws_path = workspace_manager.root if workspace_manager else None
                    _fs_skills_legacy = _load_skills(workspace_dir=_ws_path)
                except Exception:
                    pass
                tool._fs_index = {}
                for s in _fs_skills_legacy:
                    tool._fs_index[s.name.lower()] = s
                logger_for_agent_logs.info(
                    "Wired ReadSkillTool (legacy path): %d filesystem skills",
                    len(tool._fs_index),
                )
                break

    # Log final tool configuration
    if hasattr(agent, 'tool_manager') and agent.tool_manager:
        all_tools = agent.tool_manager.get_tools()
        logger_for_agent_logs.info(f"Agent initialized with {len(all_tools)} tools:")
        tool_types = {}
        for tool in all_tools:
            tool_type = type(tool).__name__
            tool_types[tool_type] = tool_types.get(tool_type, 0) + 1
        for tool_type, count in sorted(tool_types.items()):
            logger_for_agent_logs.info(f"  - {tool_type}: {count}")

    return agent
    
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    # Get auth token from query params
    # auth_token = websocket.query_params.get("auth_token")
    
    # if auth_token:
    #     try:
    #         # Verify JWT token
    #         payload = jwt.decode(auth_token, os.getenv("JWT_SECRET"), algorithms=["HS256"])
    #         user_email = payload.get("email")
    #         logger.info(f"Authenticated WebSocket connection for: {user_email}")
    #     except jwt.InvalidTokenError:
    #         logger.warning("Invalid auth token provided")
            
    active_connections.add(websocket)

    workspace_manager, session_uuid = create_workspace_manager_for_connection(
        global_args.workspace, global_args.use_container_workspace
    )

    # Store the session mapping
    connection_to_session[websocket] = session_uuid

    logger.info(f"WebSocket connected: {id(websocket)}, session: {session_uuid}")
    logger.info(f"Workspace manager created: {workspace_manager}")

    try:    
        # Initial connection message - matching frontend expectations
        event = RealtimeEvent(
            type=EventType.CONNECTION_ESTABLISHED,
            content={
                "message": BRANDING_CONFIG["connection_message"],
                "workspace_path": str(workspace_manager.root),
                "session_id": str(session_uuid),
                "timestamp": datetime.now().isoformat(),
                "oauth_available": OAUTH_AVAILABLE,
                "oauth_enabled": os.getenv("ENABLE_OAUTH", "false").lower() == "true"
            }
        )
        
        await send_event(websocket, event)

        # Process messages from the client
        while True:
            # Receive and parse message
            data = await websocket.receive_text()
            try:
                message = json.loads(data)
                msg_type = message.get("type")
                content = message.get("content", {})
                
                logger.info(f"Received message type: {msg_type}")
                logger.debug(f"Message content: {content}")

                if msg_type == "init_agent":
                    # ── DB-backed agent init via agent_id ──────────────
                    agent_id_str = content.get("agent_id")
                    if agent_id_str:
                        try:
                            from src.ii_agent.agents.agent_builder import (
                                build_system_prompt,
                                create_client_from_config,
                                assemble_tools_from_config,
                            )
                            from src.ii_agent.db.memory_manager import MemoryManager
                            import uuid as _uuid

                            mgr = _get_agent_manager()
                            agent_def = mgr.get_agent_for_runtime(
                                _uuid.UUID(agent_id_str)
                            )
                            if agent_def is None:
                                await send_error_event(
                                    websocket,
                                    f"Agent not found: {agent_id_str}",
                                    "agent_not_found",
                                )
                                continue

                            # ── Workspace init (P2) ───────────────────────
                            workspace_manager.init_workspace()

                            # ── Memory manager (Gap 1) ─────────────────────
                            memory_mgr = MemoryManager()
                            memory_mgr.create_session(
                                session_uuid=session_uuid,
                                workspace_path=str(workspace_manager.root),
                                device_id=str(websocket.query_params.get("device_id", "")),
                            )

                            # ── MEMORY.md (P2: file-backed scratchpad) ─────
                            existing_scratchpad = workspace_manager.load_memory_md()
                            # Fallback to DB scratchpad if file is empty
                            if not existing_scratchpad.strip():
                                existing_scratchpad = memory_mgr.get_scratchpad(session_uuid) or ""

                            # ── Identity + Bootstrap files (P2: all 5) ─────
                            agent_identity = agent_def.get("identity") or {}
                            # Start with workspace disk files
                            bootstrap_files = workspace_manager.load_bootstrap_files()
                            # Global USER.md from PgUserProfile (OpenClaw parity)
                            _device_id_str = str(websocket.query_params.get("device_id", ""))
                            if _device_id_str:
                                try:
                                    _user_profile = _get_agent_manager().get_user_profile(_device_id_str)
                                    if _user_profile and _user_profile.get("user_md"):
                                        bootstrap_files["user_md"] = _user_profile["user_md"]
                                except Exception:
                                    pass
                            # Per-agent fallback if no global profile
                            if "user_md" not in bootstrap_files and agent_def.get("bootstrap_user_md"):
                                bootstrap_files["user_md"] = agent_def["bootstrap_user_md"]
                            if not agent_def.get("onboarding_completed") and agent_def.get("bootstrap_prompt_md"):
                                bootstrap_files["bootstrap_md"] = agent_def["bootstrap_prompt_md"]
                            if agent_def.get("heartbeat_md"):
                                bootstrap_files["heartbeat_md"] = agent_def["heartbeat_md"]
                            if agent_def.get("agents_md"):
                                bootstrap_files["agents_md"] = agent_def["agents_md"]
                            if agent_def.get("tools_md"):
                                bootstrap_files["tools_md"] = agent_def["tools_md"]

                            # ── Build system prompt from SOUL + Identity + Bootstrap + Skills + Memory
                            system_prompt = build_system_prompt(
                                agent_def.get("soul_text", ""),
                                agent_def.get("skills", []),
                                memory_summary=existing_scratchpad,
                                identity=agent_identity if any(agent_identity.values()) else None,
                                bootstrap_files=bootstrap_files if bootstrap_files else None,
                            )

                            # ── Create LLM client ──────────────────────────
                            client = create_client_from_config(
                                model_name=agent_def["model_name"],
                                thinking_tokens=agent_def.get("thinking_tokens", 0),
                            )

                            # ── Create agent session in spinedb ────────────
                            device_id_str = str(websocket.query_params.get("device_id", ""))
                            db_session = mgr.create_agent_session(
                                agent_id=_uuid.UUID(agent_id_str),
                                device_id=device_id_str,
                            )

                            # ── MCP / Banking tools ────────────────────────
                            tool_cfg = agent_def.get("tool_config", {})
                            mcp_wrapper = None
                            mcp_cfg = agent_def.get("mcp_config")
                            enable_mcp = tool_cfg.get("banking", False) and mcp_cfg

                            if enable_mcp:
                                try:
                                    _db_mcp_base = mcp_cfg.get("base_url", "http://localhost:8082")
                                    _db_mcp_sse = mcp_cfg.get("sse_endpoint", "")
                                    if _db_mcp_sse and not _db_mcp_sse.startswith("http"):
                                        _db_mcp_sse = os.getenv("MCP_SSE_ENDPOINT", "http://localhost:8084/mcp")
                                    # Get OAuth token
                                    _db_oauth = None
                                    if oauth_token_manager:
                                        try:
                                            _db_oauth = await oauth_token_manager.get_valid_token()
                                        except Exception:
                                            pass
                                    mcp_wrapper = MCPClientWrapper(
                                        base_url=_db_mcp_base,
                                        sse_endpoint=_db_mcp_sse or "http://localhost:8084/mcp",
                                        api_key=mcp_cfg.get("api_key", ""),
                                        oauth_token=_db_oauth,
                                    )
                                    if oauth_token_manager:
                                        mcp_wrapper.set_oauth_token_manager(oauth_token_manager)
                                    await mcp_wrapper.initialize()
                                except Exception as mcp_err:
                                    logger.warning("MCP init failed for DB agent: %s", mcp_err)
                                    mcp_wrapper = None

                            # ── Embedding provider (P3 — ported from OpenClaw multi-provider) ──
                            # Uses the singleton factory: OpenAI → Voyage → Ollama fallback.
                            from src.ii_agent.memory.embedding import create_embedding_provider
                            embedding_provider = create_embedding_provider()
                            if embedding_provider:
                                logger.info("Memory search: ACTIVE (provider=%s, dimensions=%d)",
                                            type(embedding_provider).__name__, embedding_provider.dimension)
                            else:
                                logger.info("Memory search: KEYWORD-ONLY (no embedding provider available)")

                            # ── Assemble tools (with memory — Gap 1, P2, P3) ──
                            message_queue: asyncio.Queue = asyncio.Queue()
                            tools = assemble_tools_from_config(
                                tool_cfg,
                                client=client,
                                workspace_manager=workspace_manager,
                                message_queue=message_queue,
                                mcp_wrapper=mcp_wrapper,
                                memory_manager=memory_mgr,
                                session_id=session_uuid,
                                memory_file=workspace_manager.root / "MEMORY.md",
                                embedding_provider=embedding_provider,
                            )

                            # ── Context manager ────────────────────────────
                            token_counter = TokenCounter()
                            logger_for_agent_logs = logging.getLogger(f"agent_logs_{id(websocket)}")
                            logger_for_agent_logs.setLevel(logging.DEBUG)
                            logger_for_agent_logs.propagate = False
                            if not logger_for_agent_logs.handlers:
                                logger_for_agent_logs.addHandler(
                                    logging.FileHandler(global_args.logs_path, encoding="utf-8")
                                )

                            from src.ii_agent.core.context_window_guard import resolve_context_window as _resolve_ctx
                            # Hoisted from the Pi-session block below — previously caused
                            # UnboundLocalError when context-window setup ran before
                            # the Pi branch assigned _db_model. agent_def is set at line 985.
                            _db_model = agent_def.get("model_name", "")
                            _db_ctx = _resolve_ctx(model_name=_db_model)
                            context_mgr = LLMSummarizingContextManager(
                                client=client,
                                token_counter=token_counter,
                                logger=logger_for_agent_logs,
                                token_budget=_db_ctx.tokens,
                            )

                            # ── Create agent (PiNativeAgent or AnthropicFC) ──
                            # Decision logic (updated for pi-runner):
                            #
                            #   PiNativeAgent + pi-runner (EMBEDDED mode):
                            #     Pi IS the runtime with ALL tools available via
                            #     pi-runner's customTools (web_search, canvas, banking,
                            #     email, pdf, chart, memory, read_skill, etc.).
                            #     This is the OpenClaw pattern — preferred for agents
                            #     created from the agent-form.
                            #
                            #   AnthropicFC — Python tool loop. Fallback when pi_coding
                            #     is off, or when embedded pi-runner isn't available.
                            #
                            # With pi-runner, ALL tools are available to Pi via HTTP
                            # bridge, so we no longer need to restrict based on
                            # "Python-only" tool categories.
                            _use_pi_runtime = tool_cfg.get("pi_coding", False)

                            logger.info(
                                "[AGENT RUNTIME] pi_coding=%s → runtime=%s "
                                "(pi-runner embedded gives Pi ALL tools via HTTP bridge)",
                                tool_cfg.get("pi_coding", False),
                                "PiNativeAgent+pi-runner" if _use_pi_runtime else "AnthropicFC",
                            )

                            if _use_pi_runtime:
                                # OpenClaw-style: Pi IS the runtime with full tool suite
                                # Strip UI mode instructions — Pi manages its own rendering,
                                # TRADITIONAL_UI_INSTRUCTIONS ("NEVER output raw JS") is
                                # irrelevant and wastes prompt tokens for PiNativeAgent.
                                _pi_system_prompt = system_prompt
                                _stripped = 0
                                if TRADITIONAL_UI_INSTRUCTIONS and TRADITIONAL_UI_INSTRUCTIONS in _pi_system_prompt:
                                    _pi_system_prompt = _pi_system_prompt.replace(TRADITIONAL_UI_INSTRUCTIONS, "")
                                    _stripped += len(TRADITIONAL_UI_INSTRUCTIONS)
                                if AGENTIC_UI_INSTRUCTIONS and AGENTIC_UI_INSTRUCTIONS in _pi_system_prompt:
                                    _pi_system_prompt = _pi_system_prompt.replace(AGENTIC_UI_INSTRUCTIONS, "")
                                    _stripped += len(AGENTIC_UI_INSTRUCTIONS)
                                if AG_UI_ENFORCEMENT and AG_UI_ENFORCEMENT in _pi_system_prompt:
                                    _pi_system_prompt = _pi_system_prompt.replace(AG_UI_ENFORCEMENT, "")
                                    _stripped += len(AG_UI_ENFORCEMENT)
                                if _stripped > 0:
                                    logger.info(
                                        "[PI RUNTIME] Stripped %d chars of UI mode instructions from prompt (%d → %d chars)",
                                        _stripped, len(system_prompt), len(_pi_system_prompt),
                                    )
                                try:
                                    from src.ii_agent.tools.pi.pi_session import PiSession
                                    # Model: prefer DB agent definition, fall back to env var
                                    _db_model = agent_def.get("model_name", "")
                                    if _db_model and "@" in _db_model:
                                        # Convert DB format "claude-sonnet-4@5" → Pi format "claude-sonnet-4-5"
                                        pi_model = _db_model.replace("@", "-")
                                    elif _db_model:
                                        pi_model = _db_model
                                    else:
                                        pi_model = os.environ.get("PI_MODEL", "claude-sonnet-4-5")

                                    # Thinking: read from DB thinking_tokens, map to Pi thinking level
                                    _db_thinking = agent_def.get("thinking_tokens", None)
                                    if _db_thinking is not None:
                                        if _db_thinking == 0:
                                            pi_thinking = "off"
                                        elif _db_thinking <= 5000:
                                            pi_thinking = "low"
                                        elif _db_thinking <= 16000:
                                            pi_thinking = "medium"
                                        else:
                                            pi_thinking = "high"
                                    else:
                                        pi_thinking = os.environ.get("PI_THINKING_LEVEL", "off")
                                    logger.info("Pi runtime: model=%s, thinking=%s (db_thinking_tokens=%s)", pi_model, pi_thinking, _db_thinking)
                                    pi_timeout = int(os.environ.get("PI_TIMEOUT", "300"))

                                    # Build skill catalog for pi-runner (name + description only)
                                    _db_skills = agent_def.get("skills", [])
                                    _skill_catalog = [
                                        {"name": s.get("name", ""), "description": s.get("description", "")}
                                        for s in _db_skills
                                        if s.get("is_enabled", True)
                                    ]

                                    # ── Rebuild system prompt in OpenClaw order ──────────────
                                    # OpenClaw structure (system-prompt.ts lines 422-646):
                                    #   1. Identity (1 line)
                                    #   2. ## Tooling / ## Tool Call Style / ## Safety
                                    #   3. ## Skills (mandatory) + <available_skills>
                                    #   4. ## Memory
                                    #   5. ## Workspace
                                    #   6. # Project Context (SOUL.md, USER.md — personality, AT END)
                                    #
                                    # Key: Skills come BEFORE soul text. Soul text is
                                    # personality/tone only (under # Project Context).
                                    # Operational rules live IN the skills themselves.

                                    # Load SOUL.md from user profile (workspace-level, not agent-level)
                                    # Falls back to agent_def.soul_text for backward compatibility
                                    _soul_text = ""
                                    try:
                                        # Bug fix: `device_id` and `agent_manager` were undefined locals.
                                        # Use the websocket query param directly and `mgr`
                                        # (defined earlier in this function as `_get_agent_manager()`).
                                        _device_id = websocket.query_params.get("device_id", "") or ""
                                        if _device_id and hasattr(mgr, 'get_user_profile'):
                                            _user_profile = mgr.get_user_profile(_device_id)
                                            if _user_profile and _user_profile.get("soul_text"):
                                                _soul_text = _user_profile["soul_text"]
                                    except Exception:
                                        pass
                                    if not _soul_text:
                                        _soul_text = agent_def.get("soul_text", "")
                                    _agent_identity = agent_def.get("identity", {})
                                    _agent_name = _agent_identity.get("name", agent_def.get("name", "Agent"))
                                    _agent_creature = _agent_identity.get("creature", "")
                                    _agent_vibe = _agent_identity.get("vibe", "")
                                    _agent_emoji = _agent_identity.get("emoji", "")

                                    # Build prompt in OpenClaw order
                                    _prompt_parts = []

                                    # 1. Identity (matches OpenClaw line 423)
                                    _identity_line = f"You are {_agent_name}."
                                    if _agent_creature:
                                        _identity_line = f"You are {_agent_name}, a {_agent_creature}."
                                    if _agent_vibe:
                                        _identity_line += f" Your communication style is: {_agent_vibe}."
                                    if _agent_emoji:
                                        _identity_line += f" Your signature emoji is {_agent_emoji}."
                                    _prompt_parts.append(_identity_line)
                                    _prompt_parts.append(f"Today is {__import__('datetime').date.today().isoformat()}. Operating system: Windows 10.")
                                    _prompt_parts.append("")

                                    # 2. Skills (mandatory) — matches OpenClaw line 478
                                    if _skill_catalog:
                                        _prompt_parts.append("## Skills (mandatory)")
                                        _prompt_parts.append("")
                                        _prompt_parts.append("Before replying: scan <available_skills> <description> entries.")
                                        _prompt_parts.append("- If exactly one skill clearly applies: call `read_skill(name=...)` to load its full instructions, then follow them.")
                                        _prompt_parts.append("- If multiple could apply: choose the most specific one, then read and follow it.")
                                        _prompt_parts.append("- If none clearly apply: do not call read_skill.")
                                        _prompt_parts.append("Constraints: never read more than one skill up front; only read after selecting.")
                                        _prompt_parts.append("")
                                        _prompt_parts.append("<available_skills>")
                                        for _sk in _skill_catalog:
                                            _prompt_parts.append(f'  <skill>')
                                            _prompt_parts.append(f'    <name>{_sk["name"]}</name>')
                                            _prompt_parts.append(f'    <description>{_sk["description"]}</description>')
                                            _prompt_parts.append(f'  </skill>')
                                        _prompt_parts.append("</available_skills>")
                                        _prompt_parts.append("")
                                        logger.info("[SKILLS] Injected %d DB skills into system prompt (OpenClaw order)", len(_skill_catalog))

                                    # 3. Memory section
                                    _prompt_parts.append("## Memory")
                                    _prompt_parts.append("Use `memory_search` to find prior work, decisions, or preferences before answering from memory.")
                                    _prompt_parts.append("")

                                    # 4. Project Context (SOUL.md + USER.md — at END, like OpenClaw)
                                    _prompt_parts.append("# Project Context")
                                    _prompt_parts.append("")
                                    if _soul_text:
                                        _prompt_parts.append("The following project context files have been loaded:")
                                        _prompt_parts.append("If SOUL.md is present, embody its persona and tone. Follow its guidance unless higher-priority instructions (like Skills) override it.")
                                        _prompt_parts.append("")
                                        _prompt_parts.append("## SOUL.md")
                                        _prompt_parts.append("")
                                        _prompt_parts.append(_soul_text)
                                        _prompt_parts.append("")

                                    # USER.md (from original prompt if present)
                                    if "## USER.md" in _pi_system_prompt:
                                        _user_md_idx = _pi_system_prompt.index("## USER.md")
                                        _user_md_section = _pi_system_prompt[_user_md_idx:]
                                        _prompt_parts.append(_user_md_section)
                                    elif "# About Me" in _pi_system_prompt:
                                        _about_idx = _pi_system_prompt.index("# About Me")
                                        # Find next major heading or end
                                        _about_end = _pi_system_prompt.find("\n## Persistent Memory", _about_idx)
                                        if _about_end < 0:
                                            _about_end = len(_pi_system_prompt)
                                        _prompt_parts.append("## USER.md")
                                        _prompt_parts.append(_pi_system_prompt[_about_idx:_about_end])

                                    # Persistent Memory section (from original prompt if present)
                                    if "## Persistent Memory" in _pi_system_prompt:
                                        _mem_idx = _pi_system_prompt.index("## Persistent Memory")
                                        _prompt_parts.append(_pi_system_prompt[_mem_idx:])

                                    # Replace the prompt entirely
                                    _pi_system_prompt = "\n".join(_prompt_parts)

                                    # ── Log full system prompt for debugging ──
                                    logger.info("[PI_SYSTEM_PROMPT] Full prompt (%d chars):\n%s", len(_pi_system_prompt), _pi_system_prompt)

                                    # Determine backend URL for pi-runner's HTTP bridge
                                    # Use _server_port (set in main() from --port arg, default 9001)
                                    _backend_url = f"http://localhost:{_server_port}"
                                    logger.info("Pi-runner bridge URL: %s", _backend_url)

                                    # ── enabled_tools filter (OpenClaw tools.allow) ──
                                    # If the agent definition specifies enabled_tools in
                                    # tool_config, pass it to pi-runner so banking tools
                                    # etc. are excluded from Pi's tool list entirely.
                                    _rm_enabled = None
                                    if tool_cfg and isinstance(tool_cfg.get("enabled_tools"), list):
                                        _rm_enabled = tool_cfg["enabled_tools"]
                                        logger.info(
                                            "Browser agent enabled_tools filter: %s",
                                            _rm_enabled,
                                        )

                                    # When exec: true, keep Pi's built-in tools (bash, read, write)
                                    _keep_builtins = tool_cfg.get("exec", False) is True if tool_cfg else False

                                    # ── Agent mode: bridge / coding / hybrid ──
                                    _ws_agent_mode = tool_cfg.get("agent_mode", "bridge") if tool_cfg else "bridge"
                                    _ws_append_prompt = None
                                    _ws_sys_prompt = _pi_system_prompt

                                    if _ws_agent_mode == "coding":
                                        _id_parts = []
                                        # Bug fix: was `_identity` (undefined). Author meant
                                        # `_agent_identity` defined at line ~1256.
                                        if _agent_identity:
                                            for _k, _prefix in [("name", "Your name is"), ("creature", "You are a"), ("vibe", "Your communication style is")]:
                                                if _agent_identity.get(_k):
                                                    _id_parts.append(f"{_prefix} {_agent_identity[_k]}.")
                                        if _soul_text and _soul_text.strip():
                                            _id_parts.append(_soul_text.strip())
                                        _ws_append_prompt = "\n\n".join(_id_parts) if _id_parts else None
                                        _ws_sys_prompt = None  # Pi uses its default

                                    pi_session = PiSession(
                                        model=pi_model,
                                        workspace_dir=Path(workspace_manager.root),
                                        timeout=pi_timeout,
                                        thinking_level=pi_thinking,
                                        # ── Embedded mode (OpenClaw pattern) ──
                                        use_embedded=True,
                                        backend_url=_backend_url,
                                        agent_id=agent_id_str,
                                        session_id=str(session_uuid),
                                        skill_catalog=_skill_catalog,
                                        enabled_tools=_rm_enabled,
                                        system_prompt=_ws_sys_prompt,
                                        keep_builtin_tools=_keep_builtins,
                                        agent_mode=_ws_agent_mode,
                                        append_system_prompt=_ws_append_prompt,
                                    )
                                    agent = PiNativeAgent(
                                        system_prompt=_pi_system_prompt,
                                        workspace_manager=workspace_manager,
                                        message_queue=message_queue,
                                        logger_for_agent_logs=logger_for_agent_logs,
                                        pi_session=pi_session,
                                        mcp_config=mcp_cfg if enable_mcp else None,
                                        websocket=websocket,
                                        session_id=session_uuid,
                                        max_turns=MAX_TURNS,
                                    )
                                    # Store tools so pi-runner bridge can find them
                                    if hasattr(agent, 'tool_manager') and hasattr(agent.tool_manager, 'set_tools'):
                                        agent.tool_manager.set_tools(tools)
                                    logger.info(
                                        "Created PiNativeAgent EMBEDDED (model=%s, thinking=%s, "
                                        "skills=%d, backend=%s)",
                                        pi_model, pi_thinking,
                                        len(_skill_catalog), _backend_url,
                                    )
                                    # Log what Pi-runner will register as custom tools
                                    _pi_tools_preview = list(_rm_enabled or [])
                                    if _keep_builtins:
                                        _pi_tools_preview.append("bash (auto: exec=true)")
                                    logger.info(
                                        "[PI_TOOLS] Pi-runner custom tools: %s",
                                        _pi_tools_preview,
                                    )
                                except Exception as pi_err:
                                    logger.warning(
                                        "PiNativeAgent creation failed, falling back to AnthropicFC: %s",
                                        pi_err,
                                    )
                                    agent = AnthropicFC(
                                        system_prompt=system_prompt,
                                        client=client,
                                        tools=tools,
                                        workspace_manager=workspace_manager,
                                        message_queue=message_queue,
                                        logger_for_agent_logs=logger_for_agent_logs,
                                        context_manager=context_mgr,
                                        max_output_tokens_per_turn=MAX_OUTPUT_TOKENS_PER_TURN,
                                        max_turns=MAX_TURNS,
                                        websocket=websocket,
                                        session_id=session_uuid,
                                        interactive_mode=True,
                                    )
                            else:
                                agent = AnthropicFC(
                                    system_prompt=system_prompt,
                                    client=client,
                                    tools=tools,
                                    workspace_manager=workspace_manager,
                                    message_queue=message_queue,
                                    logger_for_agent_logs=logger_for_agent_logs,
                                    context_manager=context_mgr,
                                    max_output_tokens_per_turn=MAX_OUTPUT_TOKENS_PER_TURN,
                                    max_turns=MAX_TURNS,
                                    websocket=websocket,
                                    session_id=session_uuid,
                                    interactive_mode=True,
                                )

                            # ── Store references for persistence (Phase 2.4)
                            agent.session_id = session_uuid
                            agent.agent_definition_id = agent_id_str
                            agent.agent_manager = mgr
                            agent.agent_session_id = db_session["id"]
                            agent.memory_manager = memory_mgr
                            agent.mcp_wrapper = mcp_wrapper

                            # ── Wire async sub-agent completion injection ──
                            # (Same wire-up as create_agent() — needed for DB-backed path)
                            if hasattr(agent, '_pending_injections'):
                                for tool in tools:
                                    if hasattr(tool, 'completion_queue'):
                                        agent._pending_injections = tool.completion_queue
                                        logger_for_agent_logs.info(
                                            "Wired sub-agent completion queue to DB-backed agent"
                                        )
                                        break
                                # Wire up sessions_send with the live session registry + agent_manager for auto-wake
                                _db_agent_display = agent_def.get("name", "Agent") if agent_def else "Agent"
                                for tool in tools:
                                    if hasattr(tool, '_session_registry') and hasattr(tool, 'name') and tool.name == 'sessions_send':
                                        tool._session_registry = session_to_agent
                                        tool._sender_name = _db_agent_display
                                        try:
                                            tool._agent_manager = _get_agent_manager()
                                        except Exception:
                                            pass
                                        # Wire websocket for announce step (async ping-pong completion)
                                        if hasattr(tool, '_websocket'):
                                            tool._websocket = websocket
                                        logger_for_agent_logs.info(
                                            "Wired sessions_send tool to live session registry + agent_manager (DB-backed, sender=%s)",
                                            _db_agent_display,
                                        )
                                        break

                                # Wire up CronTool's injection queue
                                for tool in tools:
                                    if hasattr(tool, '_injection_queue') and hasattr(tool, 'name') and tool.name == 'cron':
                                        tool._injection_queue = agent._pending_injections
                                        logger_for_agent_logs.info(
                                            "Wired cron tool injection queue to DB-backed agent"
                                        )
                                        break

                                # Wire up CanvasTool for async eval/snapshot results
                                for tool in tools:
                                    if hasattr(tool, 'IS_CANVAS_TOOL') and tool.IS_CANVAS_TOOL:
                                        tool._pending_injections = agent._pending_injections
                                        logger_for_agent_logs.info(
                                            "Wired canvas tool to DB-backed agent"
                                        )
                                        break

                                # Wire up ReadSkillTool with DB + filesystem skill catalogs
                                for tool in tools:
                                    if hasattr(tool, 'IS_READ_SKILL_TOOL') and tool.IS_READ_SKILL_TOOL:
                                        # Load filesystem skills for this workspace
                                        _fs_skills = []
                                        try:
                                            from src.ii_agent.skills.loader import load_skills
                                            _ws_path = workspace_manager.root if workspace_manager else None
                                            _fs_skills = load_skills(workspace_dir=_ws_path)
                                        except Exception as _sk_err:
                                            logger.warning("Filesystem skill loading failed: %s", _sk_err)

                                        # Populate with both DB skills and filesystem skills
                                        tool._db_index = {}
                                        for s in agent_def.get("skills", []):
                                            if s.get("is_enabled", True):
                                                tool._db_index[s["name"].lower()] = s
                                        tool._fs_index = {}
                                        for s in _fs_skills:
                                            tool._fs_index[s.name.lower()] = s
                                        logger_for_agent_logs.info(
                                            "Wired ReadSkillTool: %d DB skills, %d filesystem skills",
                                            len(tool._db_index), len(tool._fs_index),
                                        )
                                        break

                            # ── Wire PG event persistence (P0 fix: event dual-write)
                            agent._use_pg_events = True
                            agent._pg_agent_manager = mgr
                            agent._pg_session_id = db_session["id"]

                            # ── Routing config (Step 6) ────────────────────
                            routing_cfg = agent_def.get("routing_config") or {}
                            if routing_cfg.get("enabled"):
                                agent.routing_config = routing_cfg
                                # Create simple-model client for routing (P0 fix)
                                simple_model = routing_cfg.get("simple_model", "NVIDIA/Nemotron-4-340B-Chat")
                                try:
                                    agent._complex_client = client  # Primary model
                                    agent._simple_client = create_client_from_config(
                                        model_name=simple_model,
                                        thinking_tokens=0,  # Simple queries don't need extended thinking
                                    )
                                    logger.info(
                                        "Routing enabled: simple=%s complex=%s threshold=%s",
                                        simple_model,
                                        agent_def["model_name"],
                                        routing_cfg.get("threshold", 0.5),
                                    )
                                except Exception as route_err:
                                    logger.warning("Failed to create simple routing client: %s", route_err)
                                    agent.routing_config = {}  # Disable routing on failure

                            # ── Store agent globally ───────────────────────
                            # Set agent_name so sessions_send can discover this agent by name
                            agent.agent_name = agent_def.get("name", "Agent")
                            active_agents[websocket] = agent
                            _register_session(session_uuid, agent, session_type="browser")

                            # Start message processor + inter-agent injection poller
                            message_processor = asyncio.create_task(
                                process_agent_messages(agent, websocket)
                            )
                            message_processors[websocket] = message_processor
                            injection_pollers[websocket] = asyncio.create_task(
                                poll_inter_agent_injections(agent, websocket)
                            )

                            # ── Send init success ──────────────────────────
                            event = RealtimeEvent(
                                type=EventType.AGENT_INITIALIZED,
                                content={
                                    "message": f"Agent '{agent_def['name']}' initialized from saved definition",
                                    "model": agent_def["model_name"],
                                    "agent_id": agent_id_str,
                                    "agent_name": agent_def["name"],
                                    "identity": agent_identity if any(agent_identity.values()) else None,
                                    "mcp_enabled": mcp_wrapper is not None,
                                    "tool_summary": {
                                        "total": len(tools),
                                        "system_tools": [t.name for t in tools],
                                    },
                                    "session_id": str(session_uuid),
                                    "workspace_path": str(workspace_manager.root),
                                },
                            )
                            await send_event(websocket, event)
                            logger.info(
                                "DB-backed agent initialized: name=%s model=%s tools=%d",
                                agent_def["name"], agent_def["model_name"], len(tools),
                            )
                            continue  # Skip legacy init below

                        except Exception as e:
                            logger.error("Failed to init DB-backed agent: %s", e)
                            import traceback
                            traceback.print_exc()
                            await send_error_event(
                                websocket,
                                f"Failed to init saved agent: {str(e)}",
                                "agent_creation_failed",
                            )
                            continue

                    # ── LEGACY: inline config init (no agent_id) ────────────
                    model_name = content.get("model_name", DEFAULT_MODEL)
                    enable_mcp = content.get("enable_mcp", False)
                    mcp_config = content.get("mcp_config", {})
                    tool_args = content.get("tool_args", {})

                    # Store MCP wrapper reference
                    mcp_wrapper = None
                    mcp_init_success = False
                    mcp_error = None

                    # Check for Chutes-specific options
                    chutes_options = content.get("chutes_options", {})
                    if chutes_options:
                        # Merge Chutes options into content for client creation
                        content.update(chutes_options)
                        logger.info(f"Using Chutes-specific options: {chutes_options}")

                    # Initialize MCP if enabled
                    if enable_mcp:
                        try:
                            logger.info(f"Initializing MCP with config: {mcp_config}")
                            
                            # Get OAuth token from client or token manager
                            oauth_token = mcp_config.get("oauth_token") or content.get("oauth_token")
                            
                            # If no direct token but we have token manager, get fresh token
                            if not oauth_token and oauth_token_manager:
                                try:
                                    oauth_token = await oauth_token_manager.get_valid_token()
                                    logger.info("Using OAuth token from token manager")
                                except Exception as e:
                                    logger.warning(f"Failed to get token from manager: {e}")
                            
                            _mcp_base = mcp_config.get("base_url", "http://localhost:8082")
                            _mcp_sse = mcp_config.get("sse_endpoint", "http://localhost:8084/mcp")
                            # Resolve relative SSE endpoint against base URL
                            if _mcp_sse and not _mcp_sse.startswith("http"):
                                _mcp_sse = _mcp_base.rstrip("/") + "/" + _mcp_sse.lstrip("/")
                            mcp_wrapper = MCPClientWrapper(
                                base_url=_mcp_base,
                                sse_endpoint=_mcp_sse,
                                api_key=mcp_config.get("api_key", "test-api-key-123"),
                                oauth_token=oauth_token  # Pass OAuth token
                            )
                            
                            # Set token manager for auto-refresh if available
                            if oauth_token_manager:
                                mcp_wrapper.set_oauth_token_manager(oauth_token_manager)
                                logger.info("OAuth token manager set for MCP wrapper")
                            
                            # Initialize and discover tools
                            await mcp_wrapper.initialize()
                            mcp_init_success = True
                            
                            # Store MCP wrapper for this connection
                            active_mcp_wrappers[websocket] = mcp_wrapper
                            
                            # Get statistics
                            stats = mcp_wrapper.tool_registry.get_statistics()
                            
                            # Send MCP initialization success
                            event = RealtimeEvent(
                                type=EventType.SYSTEM,
                                content={
                                    "message": "MCP initialized successfully",
                                    "mcp_stats": stats,
                                    "total_tools": stats.get("total_tools", 0),
                                    "categories": stats.get("categories", {}),
                                    "oauth_enabled": bool(oauth_token)
                                }
                            )
                            await send_event(websocket, event)

                            logger.info(f"MCP initialized with {stats.get('total_tools', 0)} tools")
                            
                        except Exception as e:
                            mcp_error = str(e)
                            logger.error(f"Failed to initialize MCP: {e}")
                            import traceback
                            traceback.print_exc()
                            
                            # Check if it's an auth error
                            auth_error = "401" in mcp_error or "unauthorized" in mcp_error.lower()
                            
                            event = RealtimeEvent(
                                type=EventType.SYSTEM,
                                content={
                                    "message": f"MCP initialization failed: {mcp_error}",
                                    "error": mcp_error,
                                    "auth_error": auth_error,
                                    "continuing_without_mcp": True,
                                    "warning": True  # Flag to indicate warning
                                }
                            )
                            await send_event(websocket, event)

                            mcp_wrapper = None
                            enable_mcp = False
                    
                    # Initialize LLM client
                    try:
                        client = map_model_name_to_client(model_name, content)
                    except Exception as e:
                        await send_error_event(
                            websocket,
                            f"Failed to initialize LLM client: {str(e)}",
                            "llm_init_failed",
                            model=model_name
                        )
                        continue

                    # Update tool_args with MCP status
                    tool_args["enable_mcp"] = enable_mcp and mcp_init_success
                    
                    # Create agent
                    try:
                        agent = await create_agent_for_connection(
                            client=client,
                            session_id=session_uuid,
                            workspace_manager=workspace_manager,
                            websocket=websocket,
                            tool_args=tool_args,
                            mcp_wrapper=mcp_wrapper
                        )
                        
                        # Store agent — set agent_name for sessions_send discovery
                        agent.agent_name = content.get("agent_name", None) or model_name
                        active_agents[websocket] = agent
                        _register_session(session_uuid, agent, session_type="browser")
                        logger.info(f"Agent stored for websocket {id(websocket)}, total active agents: {len(active_agents)}")

                        # Start the message processor + injection poller - CRITICAL
                        message_processor = asyncio.create_task(
                            process_agent_messages(agent, websocket)
                        )
                        message_processors[websocket] = message_processor
                        injection_pollers[websocket] = asyncio.create_task(
                            poll_inter_agent_injections(agent, websocket)
                        )
                        logger.info(f"Started message processor for session {session_uuid}")

                        # Prepare tool summary
                        tool_summary = {"total": 0, "by_type": {}, "mcp_tools": [], "system_tools": []}
                        
                        if hasattr(agent, 'tool_manager') and agent.tool_manager:
                            tools = agent.tool_manager.get_tools()
                            tool_summary["total"] = len(tools)
                            
                            for tool in tools:
                                tool_type = type(tool).__name__
                                tool_summary["by_type"][tool_type] = tool_summary["by_type"].get(tool_type, 0) + 1
                                
                                # Categorize tools
                                if hasattr(tool, 'mcp_wrapper') or 'MCP' in tool_type or tool.name in ['list_banking_apis', 'get_api_structure', 'invoke_banking_api']:
                                    tool_summary["mcp_tools"].append(tool.name)
                                else:
                                    tool_summary["system_tools"].append(tool.name)
                        
                        # Send initialization success
                        event = RealtimeEvent(
                            type=EventType.AGENT_INITIALIZED,
                            content={
                                "message": "Agent initialized successfully",
                                "model": model_name,
                                "mcp_enabled": enable_mcp and mcp_init_success,
                                "mcp_error": mcp_error,
                                "banking_mode": tool_args.get("banking_mode", False),
                                "tool_summary": tool_summary,
                                "session_id": str(session_uuid),
                                "workspace_path": str(workspace_manager.root),
                                "oauth_status": "enabled" if locals().get("oauth_token") else "disabled"
                            }
                        )
                        await send_event(websocket, event)
                        
                        logger.info(f"Agent initialized: model={model_name}, mcp={enable_mcp}, banking={tool_args.get('banking_mode', False)}, tools={tool_summary['total']}")
                        
                    except Exception as e:
                        logger.error(f"Failed to create agent: {e}")
                        import traceback
                        traceback.print_exc()
                        
                        await send_error_event(
                            websocket,
                            f"Failed to create agent: {str(e)}",
                            "agent_creation_failed"
                        )
                elif msg_type == "submitForm":
                    # Handle form submissions - Let the AGENT decide what to do
                    form_data = content.get("formData", {})
                    form_type = content.get("formType", "generic")
                    action = content.get("action", "")
                    
                    # Extract metadata if available (from the form component)
                    metadata = content.get("metadata", {})       

                    # Extract API metadata if available (from get_api_structure forms)
                    api_metadata = content.get("apiMetadata", {})

                        # Merge hidden fields into form_data if not already present
                        # This ensures context is preserved
                    if metadata:
                        for key, value in metadata.items():
                            if key not in form_data and value is not None:
                                form_data[key] = value

                    logger.info(f"Received form submission: {form_type}, action: {action}")
                    logger.debug(f"Form data: {form_data}")
                    if api_metadata:
                        logger.debug(f"API metadata: {api_metadata}")
                    if metadata:
                        logger.debug(f"Form metadata: {metadata}")
                    
                    # Get or initialize agent
                    agent = active_agents.get(websocket)
                    
                    if not agent:
                        # Initialize agent with agentic UI mode
                        logger.info("Initializing agent for form submission")
                        
                        try:
                            # Initialize MCP for banking APIs
                            mcp_wrapper = None
                            if True:  # Always try to initialize MCP for banking
                                try:
                                    _form_oauth = None
                                    if oauth_token_manager:
                                        try:
                                            _form_oauth = await oauth_token_manager.get_valid_token()
                                        except Exception:
                                            pass
                                    mcp_wrapper = MCPClientWrapper(
                                        base_url=os.getenv("MCP_BASE_URL", "http://localhost:8082"),
                                        sse_endpoint=os.getenv("MCP_SSE_ENDPOINT", "http://localhost:8084/mcp"),
                                        api_key=os.getenv("MCP_API_KEY", "test-api-key-123"),
                                        oauth_token=_form_oauth,
                                    )
                                    if oauth_token_manager:
                                        mcp_wrapper.set_oauth_token_manager(oauth_token_manager)
                                    await mcp_wrapper.initialize()
                                    active_mcp_wrappers[websocket] = mcp_wrapper
                                    logger.info("MCP initialized for agent")
                                except Exception as e:
                                    logger.warning(f"MCP init failed: {e}")
                            
                            # Create agent with agentic UI mode
                            tool_args = {
                                "ui_mode": content.get("ui_mode", "traditional"),  # CRITICAL: This makes agent output JSON
                                "banking_mode": True,
                                "enable_mcp": mcp_wrapper is not None,
                                "sequential_thinking": True,
                                "browser": True,
                            }
                            
                            client = map_model_name_to_client(DEFAULT_MODEL, {"tool_args": tool_args})
                            
                            agent = await create_agent_for_connection(
                                client=client,
                                session_id=session_uuid,
                                workspace_manager=workspace_manager,
                                websocket=websocket,
                                tool_args=tool_args,
                                mcp_wrapper=mcp_wrapper
                            )
                            
                            # Set agent_name for sessions_send discovery
                            agent.agent_name = content.get("agent_name", "Agent")
                            active_agents[websocket] = agent
                            _register_session(session_uuid, agent, session_type="browser")

                            message_processor = asyncio.create_task(
                                process_agent_messages(agent, websocket)
                            )
                            message_processors[websocket] = message_processor
                            injection_pollers[websocket] = asyncio.create_task(
                                poll_inter_agent_injections(agent, websocket)
                            )

                            logger.info("Agent initialized successfully")
                            
                        except Exception as e:
                            logger.error(f"Failed to initialize agent: {e}")
                            await send_error_event(
                                websocket,
                                f"Failed to initialize agent: {str(e)}",
                                "agent_init_failed"
                            )
                            continue
                    
                    # NOW: Let the AGENT handle the form submission intelligently
                    if agent:
                        # Build a comprehensive context for the agent
                        # The agent will understand and decide whether to call invoke_banking_api
                        
                        if api_metadata and api_metadata.get("apiName"):
                            # Form was created from API schema - provide full context
                            agent_prompt = f"""
A user has submitted a form that was generated from the {api_metadata.get('apiName')} API schema.

Form Details:
- Form Type: {form_type}
- Action Requested: {action}
- API Name: {api_metadata.get('apiName')}
- API Endpoint: {api_metadata.get('endpoint')}
- HTTP Method: {api_metadata.get('method', 'POST')}

Context Information:
{json.dumps(metadata, indent=2) if metadata else "No additional context"}

Form Data Submitted:
{json.dumps(form_data, indent=2)}

Please process this form submission by:
1. Using the provided context (customerId, accountId, etc.) from the form data
2. Calling the invoke_banking_api tool with the appropriate parameters
3. Processing the API response
4. Presenting the results to the user in a clear format

If there are any issues, please handle them appropriately and inform the user.
"""
                        else:
                            # Generic form submission - include all context
                            context_info = ""
                            if 'customerId' in form_data:
                                context_info += f"Customer ID: {form_data['customerId']}\n"
                            if 'accountId' in form_data:
                                context_info += f"Account ID: {form_data['accountId']}\n"
                            # Generic form submission - let agent figure out what to do
                            agent_prompt = f"""
A user has submitted a form with the following information:

Form Type: {form_type}
Action: {action}
Data Submitted:
{json.dumps(form_data, indent=2)}

Context Metadata:
{json.dumps(metadata, indent=2) if metadata else "No metadata"}

Please analyze this form submission and take the appropriate action. This might involve:
- Looking up customer information
- Updating records through the appropriate banking API
- Performing a transaction
- Or any other relevant operation

Use the available tools, especially invoke_banking_api if this requires calling a banking API.
Present the results clearly to the user.
"""
                        
                        logger.info(f"Passing form submission to agent for processing")
                        
                        # Send processing acknowledgment
                        event = RealtimeEvent(
                            type=EventType.PROCESSING,
                            content={"message": "Processing your request..."}
                        )
                        await send_event(websocket, event)
                        
                        # Let the agent handle it
                        task = asyncio.create_task(
                            run_agent_async(websocket, agent_prompt, False, [])
                        )
                        active_tasks[websocket] = task
                    
                    else:
                        await send_error_event(
                            websocket,
                            "Agent not available to process form",
                            "agent_unavailable"
                        )



                elif msg_type == "query":
                    # First check if agent exists
                    agent = active_agents.get(websocket)
                    if not agent:
                        await send_error_event(
                            websocket,
                            "No agent initialized. Please send 'init_agent' message first.",
                            "agent_not_initialized",
                            help="Send a message with type 'init_agent' and include model_name in content"
                        )
                        continue
                    
                    # If a previous query is still running, cancel it so the
                    # new message can proceed (users expect chat-style flow).
                    if websocket in active_tasks and not active_tasks[websocket].done():
                        logger.info("Cancelling previous in-flight query for new message")
                        active_tasks[websocket].cancel()
                        try:
                            await active_tasks[websocket]
                        except (asyncio.CancelledError, Exception):
                            pass
                        # Also cancel the agent's internal execution
                        if agent and hasattr(agent, 'cancel'):
                            agent.cancel()

                    # Process a query to the agent
                    user_input = content.get("text", "")
                    resume = content.get("resume", False)
                    files = content.get("files", [])

                    # ── /slash command direct dispatch ────────────────
                    # If the frontend flagged this as a slash command, bypass
                    # the LLM and directly invoke the SkillDispatchTool.
                    if content.get("slash_command"):
                        _skill_name = content.get("skill_name", "")
                        _cmd_args = content.get("command_args", "")
                        logger.info("Slash command dispatch: /%s args=%s", _skill_name, _cmd_args[:100])

                        _dispatch_tool = None
                        if hasattr(agent, 'tool_manager'):
                            for _t in agent.tool_manager.get_tools():
                                if getattr(_t, 'IS_SKILL_DISPATCH', False) and \
                                   getattr(_t, '_skill_name', '').lower() == _skill_name.lower():
                                    _dispatch_tool = _t
                                    break
                        elif hasattr(agent, 'tools'):
                            for _t in (agent.tools if isinstance(agent.tools, list) else []):
                                if getattr(_t, 'IS_SKILL_DISPATCH', False) and \
                                   getattr(_t, '_skill_name', '').lower() == _skill_name.lower():
                                    _dispatch_tool = _t
                                    break

                        if _dispatch_tool:
                            try:
                                _result = _dispatch_tool.run_impl({"command": _cmd_args})
                                await send_event(websocket, RealtimeEvent(
                                    type=EventType.AGENT_RESPONSE,
                                    content={"text": str(_result)}
                                ))
                            except Exception as _e:
                                logger.error("Slash command dispatch error: %s", _e)
                                await send_event(websocket, RealtimeEvent(
                                    type=EventType.ERROR,
                                    content={"message": f"Slash command error: {_e}"}
                                ))
                            await send_event(websocket, RealtimeEvent(
                                type=EventType.STREAM_COMPLETE,
                                content={"message": "Slash command completed", "status": "completed"}
                            ))
                            continue
                        else:
                            # Dispatch tool not found — fall through to normal LLM processing
                            logger.warning("Slash dispatch tool not found for skill '%s', falling through to LLM", _skill_name)

                    # ── @mention direct routing ──────────────────────
                    # If message STARTS with @AgentName, route directly to
                    # that agent — bypass current agent entirely.
                    # This is the "tap on shoulder" pattern.
                    _direct_routed = False
                    _direct_match = _re.match(r'^@(\S+)\s+(.*)', user_input.strip(), _re.DOTALL)
                    if _direct_match:
                        _target_mention = _direct_match.group(1).strip()
                        _actual_query = _direct_match.group(2).strip()
                        _target_mention_lower = _target_mention.lower().replace(" ", "")

                        # Resolve target agent from DB
                        _owner_for_mention = str(websocket.query_params.get("device_id", ""))
                        _db_agents_for_mention = []
                        try:
                            if _owner_for_mention:
                                _db_agents_for_mention = _get_agent_manager().list_agents_by_owner(_owner_for_mention)
                        except Exception:
                            pass

                        _target_agent_def = None
                        for _dba in _db_agents_for_mention:
                            _dba_name = _dba.get("name", "")
                            # Match: @sentinel → "Sentinel", @csa → "Customer Service Agent"
                            _dba_slug = _dba_name.replace(" ", "").lower()
                            _dba_words = [w[0].lower() for w in _dba_name.split() if w]  # initials
                            _dba_initials = "".join(_dba_words)
                            if (_dba_slug == _target_mention_lower or
                                _dba_name.lower() == _target_mention_lower or
                                _dba_initials == _target_mention_lower or
                                # Match partial: @sentinel → "DevOps Monitor" if identity.name = "Sentinel"
                                _dba.get("identity", {}).get("name", "").lower().replace(" ", "") == _target_mention_lower):
                                _target_agent_def = _dba
                                break

                        if _target_agent_def and _actual_query:
                            _target_agent_id = _target_agent_def.get("id", "")
                            _target_agent_name = _target_agent_def.get("name", _target_mention)
                            logger.info(
                                "@mention direct route: @%s → agent '%s' (id=%s), query: %s",
                                _target_mention, _target_agent_name, _target_agent_id[:8] if _target_agent_id else "?",
                                _actual_query[:100],
                            )
                            # Use sessions_send tool directly (reuse existing infrastructure)
                            try:
                                from src.ii_agent.tools.sessions_send_tool import SessionsSendTool
                                _ss_tool = None
                                for _t in agent.tool_manager.get_tools():
                                    if isinstance(_t, SessionsSendTool):
                                        _ss_tool = _t
                                        break
                                if _ss_tool:
                                    _ss_result = _ss_tool.run_impl({
                                        "action": "send",
                                        "agent_name": _target_agent_name,
                                        "message": _actual_query,
                                        "timeout_seconds": 120,
                                    })
                                    # Send the result as agent response
                                    await send_event(websocket, "agent_thinking", {
                                        "text": f"Routing to {_target_agent_name}...",
                                    })
                                    _reply = _ss_result.tool_output if _ss_result else "No response"
                                    await send_event(websocket, "agent_response", {"text": _reply})
                                    await send_event(websocket, "stream_complete", {
                                        "message": "Direct route complete",
                                        "status": "success",
                                    })
                                    _direct_routed = True
                                else:
                                    logger.warning("@mention direct route: sessions_send tool not found on current agent")
                            except Exception as _dr_err:
                                logger.error("@mention direct route failed: %s", _dr_err)

                    if _direct_routed:
                        continue

                    # ── @mention hint injection (fallback for non-leading @mentions) ──
                    # If @mention is NOT at the start, inject hint for the LLM.
                    _mention_matches = _re.findall(r'(?<![.\w])@([\w]+)', user_input)
                    if _mention_matches:
                        _resolved_agents = []
                        _unresolved_names = []

                        # Pre-fetch DB agents for fallback name resolution
                        _db_agent_list = []
                        try:
                            _owner = str(websocket.query_params.get("device_id", ""))
                            if _owner:
                                _db_agent_list = _get_agent_manager().list_agents_by_owner(_owner)
                        except Exception:
                            pass

                        for _mname in _mention_matches:
                            _mname = _mname.strip()
                            _mname_nospace = _mname.lower().replace(" ", "")
                            _found = False

                            # 1) Resolve against live session registry
                            for _sid, _ag in session_to_agent.items():
                                _ag_name = getattr(_ag, "agent_name", "") or ""
                                if (_ag_name.lower() == _mname.lower() or
                                    _ag_name.replace(" ", "").lower() == _mname_nospace):
                                    _resolved_agents.append({
                                        "name": _ag_name,
                                        "session_id": str(_sid),
                                    })
                                    _found = True
                                    break

                            # 2) If not live, resolve against DB agents to get the real name
                            if not _found:
                                _db_real_name = _mname  # fallback to token
                                for _dba in _db_agent_list:
                                    _dba_name = _dba.get("name", "")
                                    if _dba_name.replace(" ", "").lower() == _mname_nospace:
                                        _db_real_name = _dba_name  # use DB name with proper spacing
                                        break
                                _unresolved_names.append(_db_real_name)

                        # Build hint for the LLM — both resolved and unresolved mentions
                        _hint_parts = []
                        if _resolved_agents:
                            _hint_parts.append(
                                "Active agents: " + ", ".join(
                                    f"{a['name']} (agent_name='{a['name']}')" for a in _resolved_agents
                                )
                            )
                        if _unresolved_names:
                            _hint_parts.append(
                                "Not currently active (will auto-wake): " + ", ".join(
                                    f"{n} (agent_name='{n}')" for n in _unresolved_names
                                )
                            )
                        if _hint_parts:
                            _hint_text = (
                                "The user mentioned agents with @. "
                                "You MUST use the sessions_send tool IMMEDIATELY as your FIRST action — "
                                "do NOT use sequential_thinking, do NOT answer the question yourself, "
                                "do NOT use any other tool first. "
                                "Call sessions_send with action='send', timeout_seconds=60, "
                                "and the user's question as the message. "
                                "The system will auto-wake agents that are not currently running. "
                                "IMPORTANT: After receiving the reply, DO NOT repeat or echo the full response. "
                                "The user can already see the agent's reply in the conversation thread. "
                                "Just say something brief like 'The agent has responded above.' or add your own brief analysis. "
                                + ". ".join(_hint_parts)
                            )
                            _mention_hint = (
                                f"\n\n<system_routing_instruction priority='critical'>\n"
                                f"{_hint_text}\n"
                                f"</system_routing_instruction>"
                            )
                            # OpenClaw extraSystemPrompt pattern: inject routing
                            # hint into the agent's system prompt, not user input.
                            agent._extra_system_hint = _mention_hint
                            logger.info(
                                "@mention detected: %s → resolved=%d, unresolved=%d",
                                _mention_matches, len(_resolved_agents), len(_unresolved_names),
                            )

                    # ── Intelligent Routing (P0 fix) ────────────────────
                    # If routing is enabled, analyze query complexity and
                    # swap client to simple/complex model accordingly.
                    routing_cfg = getattr(agent, 'routing_config', None) or {}
                    if routing_cfg.get("enabled") and hasattr(agent, '_simple_client') and hasattr(agent, '_complex_client'):
                        threshold = routing_cfg.get("threshold", 0.5)
                        complexity = _estimate_query_complexity(user_input)
                        if complexity < threshold:
                            agent.client = agent._simple_client
                            routing_decision = "simple"
                        else:
                            agent.client = agent._complex_client
                            routing_decision = "complex"
                        # Emit routing decision event to frontend
                        await send_event(websocket, RealtimeEvent(
                            type=EventType.AGENT_THINKING,
                            content={
                                "text": f"[Routing] Complexity={complexity:.2f} → using {routing_decision} model "
                                        f"(threshold={threshold})",
                            },
                        ))
                        logger.info(
                            "Routing decision: complexity=%.2f threshold=%.2f → %s",
                            complexity, threshold, routing_decision,
                        )

                    # Save user message to PG for DB-backed agents
                    if hasattr(agent, 'agent_manager') and hasattr(agent, 'agent_session_id'):
                        try:
                            agent.agent_manager.save_agent_message(
                                session_id=uuid.UUID(str(agent.agent_session_id)),
                                role="user",
                                content=user_input,
                                event_type="user_message",
                            )
                        except Exception as _pg_err:
                            logger.warning("PG user message save failed: %s", _pg_err)

                    # Also persist to PgEvent so it shows up in:
                    #   1) /api/sessions/{id}/events  → enables full replay
                    #      (without this, only AGENT_RESPONSE/AGENT_THINKING
                    #      events are stored → reopened sessions render
                    #      assistant turns only, not user prompts)
                    #   2) get_sessions_for_device → populates the sidebar
                    #      title (without this, every session shows "Untitled")
                    if agent.session_id is not None and hasattr(agent, 'db_manager'):
                        try:
                            user_event = RealtimeEvent(
                                type=EventType.USER_MESSAGE,
                                content={"text": user_input},
                            )
                            agent.db_manager.save_event(agent.session_id, user_event)
                        except Exception as _ev_err:
                            logger.warning("PgEvent user_message save failed: %s", _ev_err)

                    # Clear tool loop detection history for this session (new user turn)
                    if websocket in connection_to_session:
                        clear_tool_history(str(connection_to_session[websocket]))

                    # Send acknowledgment
                    event = RealtimeEvent(
                        type=EventType.PROCESSING,
                        content={"message": "Processing your request..."}
                    )
                    await send_event(websocket, event)

                    # Run the agent with the query in a separate task
                    task = asyncio.create_task(
                        run_agent_async(websocket, user_input, resume, files)
                    )
                    active_tasks[websocket] = task

                elif msg_type == "approval_response":
                    # ── Gap 2: Handle approval response from frontend ──
                    approval_id = content.get("approval_id")
                    approved = content.get("approved", False)
                    agent = active_agents.get(websocket)
                    if agent and approval_id:
                        # Walk the tool list to find the ApprovalTool and deliver the response
                        if hasattr(agent, 'tool_manager'):
                            for tool in agent.tool_manager.get_tools():
                                if hasattr(tool, '_pending') and approval_id in tool._pending:
                                    tool._pending[approval_id] = approved
                                    logger.info("Approval %s: %s", approval_id, "approved" if approved else "denied")
                                    break

                elif msg_type == "get_status":
                    # Get agent status
                    agent = active_agents.get(websocket)
                    if not agent:
                        await send_error_event(
                            websocket,
                            "No active agent for this connection",
                            "no_agent"
                        )
                        continue
                    
                    # Determine current status
                    status = "idle"  # Default status
                    
                    # Check if there's an active task
                    if websocket in active_tasks and not active_tasks[websocket].done():
                        status = "executing"
                    # Check if agent has completed
                    elif hasattr(agent, '_is_cancelled') and agent._is_cancelled:
                        status = "cancelled"
                    elif hasattr(agent, 'turn_count') and agent.turn_count >= agent.max_turns:
                        status = "completed"
                    
                    event = RealtimeEvent(
                        type=EventType.SYSTEM,
                        content={
                            "status": status,
                            "session_id": str(session_uuid),
                            "agent_initialized": True,
                            "status_update": True  # Flag to indicate this is a status update
                        }
                    )
                    await send_event(websocket, event)

                elif msg_type == "update_oauth_token":
                    # Handle OAuth token update
                    new_token = content.get("oauth_token")
                    if new_token and websocket in active_mcp_wrappers:
                        mcp_wrapper = active_mcp_wrappers[websocket]
                        mcp_wrapper.update_oauth_token(new_token)
                        logger.info("OAuth token updated for MCP wrapper")
                        
                        event = RealtimeEvent(
                            type=EventType.SYSTEM,
                            content={
                                "message": "OAuth token updated successfully",
                                "oauth_update": True
                            }
                        )
                        await send_event(websocket, event)
                    else:
                        await send_error_event(
                            websocket,
                            "No MCP wrapper to update token for",
                            "no_mcp_wrapper"
                        )

                elif msg_type == "get_thoughts":
                    # Get thought trail
                    agent = active_agents.get(websocket)
                    if not agent:
                        await send_error_event(
                            websocket,
                            "No active agent for this connection",
                            "no_agent"
                        )
                        continue
                    
                    # Extract thoughts from agent history or events
                    thoughts = []
                    
                    # Try to get from database events first
                    if hasattr(agent, 'db_manager') and agent.session_id:
                        try:
                            with agent.db_manager.get_session() as db_session:
                                events = (
                                    db_session.query(Event)
                                    .filter(Event.session_id == str(agent.session_id))
                                    .order_by(asc(Event.timestamp))
                                    .all()
                                )
                                
                                for event in events:
                                    event_data = json.loads(event.event_payload) if isinstance(event.event_payload, str) else event.event_payload
                                    
                                    # Extract thought-like events
                                    if event.event_type in ["agent_thinking", "tool_call", "tool_result"]:
                                        thought_type = "thought"
                                        if event.event_type == "tool_call":
                                            thought_type = "action"
                                        elif event.event_type == "tool_result":
                                            thought_type = "observation"
                                        
                                        content_text = ""
                                        if isinstance(event_data, dict) and "content" in event_data:
                                            content_data = event_data["content"]
                                            if isinstance(content_data, dict):
                                                content_text = content_data.get("text", str(content_data))
                                            else:
                                                content_text = str(content_data)
                                        else:
                                            content_text = str(event_data)
                                        
                                        thoughts.append({
                                            "id": str(event.id),
                                            "type": thought_type,
                                            "content": content_text,
                                            "timestamp": event.timestamp.isoformat(),
                                            "metadata": event_data.get("content", {}) if isinstance(event_data, dict) else {}
                                        })
                        except Exception as e:
                            logger.error(f"Error fetching thoughts from database: {e}")
                    
                    event = RealtimeEvent(
                        type=EventType.SYSTEM,
                        content={
                            "thoughts": thoughts,
                            "thought_trail": True  # Flag to indicate this is a thought trail
                        }
                    )
                    await send_event(websocket, event)

                elif msg_type == "check_agent":
                    # Debug: Check if agent exists
                    agent = active_agents.get(websocket)
                    session_id = connection_to_session.get(websocket)
                    
                    event = RealtimeEvent(
                        type=EventType.SYSTEM,
                        content={
                            "agent_exists": agent is not None,
                            "session_id": str(session_id) if session_id else None,
                            "active_agents_count": len(active_agents),
                            "message": "Agent is initialized" if agent else "No agent found"
                        }
                    )
                    await send_event(websocket, event)

                elif msg_type == "list_agent_tools":
                    # List all tools available to the agent
                    agent = active_agents.get(websocket)
                    if not agent:
                        await send_error_event(
                            websocket,
                            "No active agent for this connection",
                            "no_agent"
                        )
                        continue
                    
                    tool_list = []
                    if hasattr(agent, 'tool_manager') and agent.tool_manager:
                        tools = agent.tool_manager.get_tools()
                        for tool in tools:
                            tool_info = {
                                "name": tool.name,
                                "type": type(tool).__name__,
                                "description": tool.description[:100] + "..." if len(tool.description) > 100 else tool.description,
                                "is_mcp": hasattr(tool, 'mcp_wrapper') or 'MCP' in type(tool).__name__ or tool.name in ['list_banking_apis', 'get_api_structure', 'invoke_banking_api']
                            }
                            
                            # Add extra info for MCP tools
                            if tool_info["is_mcp"] and hasattr(tool, 'category'):
                                tool_info["category"] = getattr(tool, 'category', 'unknown')
                                tool_info["tags"] = getattr(tool, 'tags', [])
                            
                            tool_list.append(tool_info)
                    
                    event = RealtimeEvent(
                        type=EventType.SYSTEM,
                        content={
                            "tools": tool_list,
                            "total": len(tool_list),
                            "mcp_count": sum(1 for t in tool_list if t["is_mcp"]),
                            "system_count": sum(1 for t in tool_list if not t["is_mcp"]),
                            "tool_list": True  # Flag to indicate this is a tool list
                        }
                    )
                    await send_event(websocket, event)

                elif msg_type == "workspace_info":
                    # Send information about the current workspace
                    if workspace_manager:
                        event = RealtimeEvent(
                            type=EventType.WORKSPACE_INFO,
                            content={
                                "path": str(workspace_manager.root),
                                "session_id": str(session_uuid),
                            }
                        )
                        await send_event(websocket, event)
                    else:
                        await send_error_event(
                            websocket,
                            "Workspace not initialized",
                            "no_workspace"
                        )

                elif msg_type == "list_active_sessions":
                    # ── @mention support: return ALL agents (live + DB) ──
                    # The frontend uses this to populate the @mention
                    # autocomplete dropdown. Agents are tagged with status
                    # "live" (currently running) or "asleep" (DB-only).
                    my_sid = connection_to_session.get(websocket)

                    # 1) Collect live agents from session registry
                    live_names_lower: set = set()
                    agents_list = []
                    for sid, agent in session_to_agent.items():
                        if sid == my_sid:
                            continue  # skip self
                        name = getattr(agent, "agent_name", None) or type(agent).__name__
                        agents_list.append({
                            "session_id": str(sid),
                            "name": name,
                            "type": type(agent).__name__,
                            "status": "live",
                        })
                        live_names_lower.add(name.lower().replace(" ", ""))

                    # 2) Merge DB agents (asleep) — use device_id as owner_id
                    try:
                        _owner_id = str(websocket.query_params.get("device_id", ""))
                        if _owner_id:
                            _mgr = _get_agent_manager()
                            _db_agents = _mgr.list_agents_by_owner(_owner_id)
                            for _ag in _db_agents:
                                _ag_name = _ag.get("name", "")
                                _ag_key = _ag_name.lower().replace(" ", "")
                                if _ag_key in live_names_lower:
                                    continue  # already listed as live
                                agents_list.append({
                                    "session_id": _ag.get("id", ""),
                                    "name": _ag_name,
                                    "type": _ag.get("model_name", "agent"),
                                    "status": "asleep",
                                })
                    except Exception as _e:
                        logger.warning("Failed to fetch DB agents for @mention: %s", _e)

                    event = RealtimeEvent(
                        type=EventType.ACTIVE_SESSIONS,
                        content={"sessions": agents_list},
                    )
                    await send_event(websocket, event)

                elif msg_type == "ping":
                    # Simple ping to keep connection alive
                    event = RealtimeEvent(type=EventType.PONG, content={})
                    await send_event(websocket, event)

                elif msg_type == "a2ui_action":
                    # User interacted with an A2UI form (e.g., clicked Submit)
                    agent = active_agents.get(websocket)
                    if not agent:
                        await send_error_event(
                            websocket,
                            "No agent initialized to handle A2UI action.",
                            "agent_not_initialized"
                        )
                        continue

                    action_name = content.get("action_name", "submit")
                    surface_id  = content.get("surface_id", "")
                    ctx         = content.get("context", {})

                    # ── Banking form routing ──────────────────────────
                    # If the form was created by FormBuilder for a banking operation,
                    # the context will contain _target_agent and _endpoint metadata.
                    # Route the completed form data directly to the target specialist
                    # agent (e.g. Customer Service Agent) via the RM's sessions_send.
                    _target_agent = ctx.pop("_target_agent", None)
                    _endpoint     = ctx.pop("_endpoint", None)
                    _prefilled    = ctx.pop("_prefilled_data", None)

                    if _target_agent and action_name == "submit":
                        # Merge prefilled data with form-submitted data
                        import json as _json
                        _merged = {}
                        if _prefilled:
                            try:
                                _merged = _json.loads(_prefilled) if isinstance(_prefilled, str) else _prefilled
                            except Exception:
                                _merged = {}
                        # Form fields override / supplement prefilled data
                        for k, v in ctx.items():
                            if not k.startswith("_") and v:  # skip metadata, skip empty
                                _merged[k] = v

                        logger.info(
                            "[A2UI-SUBMIT] Banking form submitted: target=%s, endpoint=%s, fields=%d",
                            _target_agent, _endpoint, len(_merged),
                        )

                        # Build a synthetic query with the submitted form data.
                        # The RM's soul text determines routing (e.g. VALIDATED → CPC Maker).
                        # We provide the data and endpoint — the LLM decides the next agent.
                        form_summary = _json.dumps(_merged, indent=2, default=str)
                        synthetic_query = (
                            f"FORM_SUBMITTED: The user completed the onboarding form. "
                            f"Data is validated and ready for API execution.\n\n"
                            + (f"Endpoint: {_endpoint}\n\n" if _endpoint else "")
                            + f"Validated payload:\n```json\n{form_summary}\n```\n\n"
                            f"Route this validated payload to the appropriate agent "
                            f"for API execution via sessions_send."
                        )
                    else:
                        # Default: convert form data into a natural-language query for the agent
                        form_values_str = ", ".join(f"{k}={v}" for k, v in ctx.items())
                        synthetic_query = (
                            f"[A2UI Action '{action_name}' on surface '{surface_id}'] "
                            f"User submitted form with values: {form_values_str}. "
                            "Please process this input."
                        )

                    # Clear tool loop detection history for this session (new agent turn from form submit)
                    if websocket in connection_to_session:
                        clear_tool_history(str(connection_to_session[websocket]))

                    # Send processing acknowledgment
                    event = RealtimeEvent(
                        type=EventType.PROCESSING,
                        content={"message": "Processing form submission..."}
                    )
                    await send_event(websocket, event)

                    # Run agent with the synthetic query
                    task = asyncio.create_task(
                        run_agent_async(websocket, synthetic_query, resume=True)
                    )
                    active_tasks[websocket] = task

                elif msg_type == "a2ui_eval_result":
                    # Client-side JavaScript eval completed — inject result into agent
                    agent = active_agents.get(websocket)
                    if agent and hasattr(agent, '_pending_injections'):
                        eval_result = {
                            "canvas_eval_result": True,
                            "eval_id": content.get("eval_id", ""),
                            "surface_id": content.get("surface_id", ""),
                            "result": content.get("result", ""),
                        }
                        try:
                            agent._pending_injections.put_nowait(eval_result)
                            logger.info("[Canvas] Eval result injected: %s", content.get("eval_id", "")[:8])
                        except Exception as e:
                            logger.error("[Canvas] Failed to inject eval result: %s", e)

                elif msg_type == "a2ui_snapshot_response":
                    # Client captured surface snapshot — inject into agent
                    agent = active_agents.get(websocket)
                    if agent and hasattr(agent, '_pending_injections'):
                        snapshot = {
                            "canvas_snapshot": True,
                            "snapshot_id": content.get("snapshot_id", ""),
                            "surface_id": content.get("surface_id", ""),
                            "messages": content.get("messages", []),
                            "timestamp": content.get("timestamp", 0),
                        }
                        try:
                            agent._pending_injections.put_nowait(snapshot)
                            logger.info("[Canvas] Snapshot injected: %s", content.get("snapshot_id", "")[:8])
                        except Exception as e:
                            logger.error("[Canvas] Failed to inject snapshot: %s", e)

                elif msg_type == "cancel":
                    # Get the agent for this connection
                    agent = active_agents.get(websocket)
                    if not agent:
                        await send_error_event(
                            websocket,
                            "No active agent for this connection",
                            "no_agent"
                        )
                        continue

                    agent.cancel()

                    # Send acknowledgment that cancellation was received
                    event = RealtimeEvent(
                        type=EventType.SYSTEM,
                        content={"message": "Query cancelled"}
                    )
                    await send_event(websocket, event)

                elif msg_type == "enhance_prompt":
                    # Process a request to enhance a prompt using an LLM
                    model_name = content.get("model_name", DEFAULT_MODEL)
                    user_input = content.get("text", "")
                    files = content.get("files", [])
                    
                    # Initialize LLM client
                    try:
                        client = map_model_name_to_client(model_name, content)
                    except Exception as e:
                        await send_error_event(
                            websocket,
                            f"Failed to initialize LLM client: {str(e)}",
                            "llm_init_failed"
                        )
                        continue
                    
                    # Call the enhance_prompt function from the module
                    success, message, enhanced_prompt = await enhance_user_prompt(
                        client=client,
                        user_input=user_input,
                        files=files,
                    )

                    if success and enhanced_prompt:
                        # Send the enhanced prompt back to the client
                        event = RealtimeEvent(
                            type=EventType.PROMPT_GENERATED,
                            content={
                                "result": enhanced_prompt,
                                "original_request": user_input,
                            }
                        )
                        await send_event(websocket, event)
                    else:
                        # Send error message
                        await send_error_event(
                            websocket,
                            message,
                            "prompt_enhancement_failed"
                        )

                # MCP-related message handlers
                elif msg_type == "get_mcp_prompt":
                    # Handle MCP prompt requests
                    mcp_wrapper = active_mcp_wrappers.get(websocket)
                    if not mcp_wrapper:
                        await send_error_event(
                            websocket,
                            "MCP not initialized for this connection",
                            "mcp_not_initialized"
                        )
                        continue
                    
                    prompt_name = content.get("prompt_name")
                    prompt_args = content.get("arguments", {})
                    
                    try:
                        prompt_result = await mcp_wrapper.get_prompt(prompt_name, prompt_args)
                        event = RealtimeEvent(
                            type=EventType.SYSTEM,
                            content={
                                "prompt_name": prompt_name,
                                "prompt_content": prompt_result,
                                "success": True,
                                "mcp_prompt": True  # Flag to indicate this is an MCP prompt
                            }
                        )
                        await send_event(websocket, event)
                    except Exception as e:
                        await send_error_event(
                            websocket,
                            f"Failed to get MCP prompt: {str(e)}",
                            "mcp_prompt_failed",
                            prompt_name=prompt_name
                        )

                elif msg_type == "list_mcp_prompts":
                    # List available MCP prompts
                    mcp_wrapper = active_mcp_wrappers.get(websocket)
                    if not mcp_wrapper:
                        await send_error_event(
                            websocket,
                            "MCP not initialized for this connection",
                            "mcp_not_initialized"
                        )
                        continue
                    
                    try:
                        prompts = await mcp_wrapper.list_prompts()
                        event = RealtimeEvent(
                            type=EventType.SYSTEM,
                            content={
                                "prompts": prompts,
                                "count": len(prompts),
                                "mcp_prompts_list": True  # Flag to indicate this is an MCP prompts list
                            }
                        )
                        await send_event(websocket, event)
                    except Exception as e:
                        await send_error_event(
                            websocket,
                            f"Failed to list MCP prompts: {str(e)}",
                            "mcp_list_failed"
                        )

                else:
                    # Unknown message type
                    await send_error_event(
                        websocket,
                        f"Unknown message type: {msg_type}",
                        "unknown_message_type"
                    )

            except json.JSONDecodeError as e:
                await send_error_event(
                    websocket,
                    f"Invalid JSON format: {str(e)}",
                    "json_decode_error"
                )
            except Exception as e:
                logger.error(f"Error processing message: {str(e)}", exc_info=True)
                await send_error_event(
                    websocket,
                    f"Error processing request: {str(e)}",
                    "processing_error"
                )

    except WebSocketDisconnect:
        # Handle disconnection
        logger.info("Client disconnected")
        cleanup_connection(websocket)
    except Exception as e:
        # Handle other exceptions
        logger.error(f"WebSocket error: {str(e)}")
        cleanup_connection(websocket)


async def poll_inter_agent_injections(agent: BaseAgent, websocket: WebSocket):
    """Background poller: auto-trigger agent turn when inter-agent messages arrive.

    Browser-connected agents only drain _pending_injections at the start
    of run_agent(). If the agent is idle (no active query), inter-agent
    messages sit in the queue indefinitely. This poller watches for them
    and auto-kicks a run_agent turn so the target agent actually processes
    the incoming message and produces a reply.

    Works for both AnthropicFC and PiNativeAgent:
    - AnthropicFC: _drain_pending_injections() runs at the start of the
      turn loop, so the injection is picked up automatically.
    - PiNativeAgent: The injections are drained AFTER the initial prompt.
      So we peek at the injection content and pass it as the prompt text,
      ensuring Pi gets the actual message on the first round (not a
      synthetic placeholder). The injection is put back in the queue so
      _drain_pending_injections still captures reply_queues properly.

    This is ii-agent's equivalent of OpenClaw's Gateway always-listening
    pattern for browser sessions.
    """
    POLL_INTERVAL = 0.5  # seconds between checks

    while True:
        try:
            await asyncio.sleep(POLL_INTERVAL)

            # Only act if agent has pending injections
            if not hasattr(agent, '_pending_injections'):
                continue
            if agent._pending_injections.empty():
                continue

            # Only act if no active task is running for this connection
            if websocket in active_tasks and not active_tasks[websocket].done():
                continue  # Agent is busy — injections will be drained on next turn

            # Peek at the injection to build a useful prompt
            # (don't remove it — _drain_pending_injections needs it for reply_queue tracking)
            try:
                injection = agent._pending_injections.get_nowait()
                agent._pending_injections.put_nowait(injection)  # Put it back
            except Exception:
                continue

            sender = injection.get("sender_label", "Another Agent") if isinstance(injection, dict) else "System"
            msg = injection.get("message", "") if isinstance(injection, dict) else str(injection)
            is_inter_agent = isinstance(injection, dict) and injection.get("inter_agent_message")

            logger.info(
                "[injection-poller] %s message detected for %s from '%s', "
                "auto-triggering agent turn",
                "Inter-agent" if is_inter_agent else "Pending",
                getattr(agent, 'agent_name', 'agent'),
                sender,
            )

            # Notify frontend that the agent is processing an incoming message
            try:
                await send_event(websocket, RealtimeEvent(
                    type=EventType.PROCESSING,
                    content={
                        "message": f"Processing message from {sender}...",
                    },
                ))
            except Exception:
                pass

            # Build prompt text:
            # - For AnthropicFC: this is just a trigger; the real message is
            #   injected via _drain_pending_injections as a user message.
            # - For PiNativeAgent: the injection drains AFTER the first prompt,
            #   so we include the actual message content here so Pi can act on
            #   it in the initial response (avoiding a wasted round trip).
            # Extract extraSystemPrompt from injection (OpenClaw pattern)
            _extra_sys = ""
            if isinstance(injection, dict) and injection.get("_extra_context"):
                _extra_sys = injection["_extra_context"]
                logger.info("[injection-poller] Extracted _extra_context for extraSystemPrompt (%d chars): %s",
                           len(_extra_sys), _extra_sys[:100])

            if is_inter_agent and msg:
                prompt = (
                    f"## Inter-Agent Notification\n"
                    f"[Message from {sender}]\n\n{msg}"
                )
            else:
                prompt = "[You have pending notifications — processing them now]"

            task = asyncio.create_task(
                run_agent_async(
                    websocket,
                    prompt,
                    resume=True,  # Continue the conversation, don't reset
                    extra_system_prompt=_extra_sys,  # OpenClaw extraSystemPrompt pattern
                )
            )
            active_tasks[websocket] = task

            # Wait for this turn to complete before polling again
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.error("[injection-poller] Error: %s", e)
            await asyncio.sleep(2)  # Back off on error


async def process_agent_messages(agent: BaseAgent, websocket: WebSocket):
    """Process messages from agent's queue with special handling for UI presentation."""
    try:
        while True:
            try:
                # Get event from agent's message queue
                event = await agent.message_queue.get()
                
                # Save to database if we have a session
                if agent.session_id is not None:
                    # Use PostgreSQL for DB-backed agents (Phase 2.4)
                    if hasattr(agent, 'agent_manager') and hasattr(agent, 'agent_session_id'):
                        try:
                            _role = "assistant" if event.type in (
                                EventType.AGENT_RESPONSE,
                                EventType.AGENT_THINKING,
                            ) else "system"
                            agent.agent_manager.save_agent_message(
                                session_id=uuid.UUID(str(agent.agent_session_id)),
                                role=_role,
                                content=str(
                                    event.content.get("text",
                                    event.content.get("message", ""))
                                ),
                                event_type=event.type.value,
                                event_payload=event.content,
                            )
                        except Exception as _pg_err:
                            logger.warning("PG event save failed: %s", _pg_err)
                    else:
                        # Legacy SQLite path
                        agent.db_manager.save_event(agent.session_id, event)
                
                # Handle special cases for UI presentation
                if event.type == EventType.TOOL_CALL:
                    tool_name = event.content.get("tool_name")
                    
                    # Convert sequential thinking to AGENT_THINKING
                    if tool_name == "sequential_thinking":
                        thought = event.content.get("tool_input", {}).get("thought", "")
                        if thought:
                            thinking_event = RealtimeEvent(
                                type=EventType.AGENT_THINKING,
                                content={"text": thought}
                            )
                            await send_event(websocket, thinking_event)
                        continue  # Don't send the original tool call
                    
                    # ── A2UI v0.9: intercept return_a2ui_to_user tool call ──
                    elif tool_name == "return_a2ui_to_user":
                        import json as _json
                        tool_input = event.content.get("tool_input", {})
                        raw_msgs = tool_input.get("a2ui_messages", "[]")
                        summary = tool_input.get("summary", "")
                        logger.info(f"[A2UI] Intercepted return_a2ui_to_user — raw type: {type(raw_msgs).__name__}, summary: {summary!r}")

                        # Parse a2ui_messages — may be string (JSON) or already a list
                        a2ui_messages = []
                        if isinstance(raw_msgs, list):
                            a2ui_messages = raw_msgs
                        elif isinstance(raw_msgs, str):
                            raw_str = raw_msgs.strip()
                            try:
                                a2ui_messages = _json.loads(raw_str)
                            except _json.JSONDecodeError:
                                # Try extracting first JSON array from the string
                                start = raw_str.find("[")
                                if start != -1:
                                    depth = 0
                                    end = start
                                    for i in range(start, len(raw_str)):
                                        if raw_str[i] == "[": depth += 1
                                        elif raw_str[i] == "]":
                                            depth -= 1
                                            if depth == 0:
                                                end = i + 1
                                                break
                                    try:
                                        a2ui_messages = _json.loads(raw_str[start:end])
                                    except _json.JSONDecodeError as e2:
                                        logger.error(f"[A2UI] Failed to parse a2ui_messages JSON: {e2}")
                                        logger.error(f"[A2UI] Raw string (first 500 chars): {raw_str[:500]}")
                                else:
                                    logger.error(f"[A2UI] No JSON array found in a2ui_messages string")
                        else:
                            logger.error(f"[A2UI] Unexpected a2ui_messages type: {type(raw_msgs).__name__}")

                        if not isinstance(a2ui_messages, list):
                            logger.error(f"[A2UI] Parsed result is not a list: {type(a2ui_messages).__name__}")
                            a2ui_messages = []

                        if a2ui_messages and len(a2ui_messages) > 0:
                            # ── Sanitize: fix common LLM format errors ──
                            # LLMs often generate {"type":"createSurface",...}
                            # instead of correct {"createSurface":{...}} format
                            try:
                                from src.ii_agent.tools.canvas_tool import CanvasTool
                                a2ui_messages = CanvasTool._sanitize_a2ui_messages(
                                    a2ui_messages, "bancs-surface"
                                )
                                logger.info("[A2UI] Sanitized %d messages", len(a2ui_messages))
                            except Exception as _san_err:
                                logger.warning("[A2UI] Sanitizer failed (non-fatal): %s", _san_err)

                            # Extract surface_id from first createSurface message
                            surface_id = "bancs-surface"
                            first_msg = a2ui_messages[0] if a2ui_messages else {}
                            if isinstance(first_msg, dict) and "createSurface" in first_msg:
                                surface_id = first_msg["createSurface"].get("surfaceId", "bancs-surface")

                            logger.info(f"[A2UI] Emitting A2UI_SURFACE event — surface_id={surface_id}, {len(a2ui_messages)} messages")

                            # Emit A2UI_SURFACE event
                            a2ui_event = RealtimeEvent(
                                type=EventType.A2UI_SURFACE,
                                content={
                                    "messages": a2ui_messages,
                                    "surface_id": surface_id,
                                    "summary": summary or "",
                                },
                            )
                            await send_event(websocket, a2ui_event)

                            # Also emit summary as AGENT_RESPONSE for the chat panel
                            if summary:
                                response_event = RealtimeEvent(
                                    type=EventType.AGENT_RESPONSE,
                                    content={"text": summary},
                                )
                                await send_event(websocket, response_event)
                        else:
                            logger.error(f"[A2UI] No valid messages parsed — FORM tab will NOT open")
                        continue

                    # Skip UI-irrelevant tools
                    elif tool_name in ["return_control_to_user", "message_user"]:
                        # Get the message content
                        message = event.content.get("tool_input", {}).get("message", "") or event.content.get("tool_input", {}).get("text", "")
                        if message:
                            # Send as agent response
                            response_event = RealtimeEvent(
                                type=EventType.AGENT_RESPONSE,
                                content={"text": message}
                            )
                            await send_event(websocket, response_event)            
                    # For all other tools, send as normal
                    else:
                        await send_event(websocket, event)
                
                elif event.type == EventType.TOOL_RESULT:
                    tool_name = event.content.get("tool_name")
                    
                    # Skip results for thinking and control tools
                    if tool_name in ["sequential_thinking", "return_control_to_user", "message_user", "return_a2ui_to_user"]:
                        continue
                    
                    # Send other tool results
                    await send_event(websocket, event)
                
                else:
                    # Send all other events as-is
                    await send_event(websocket, event)
                    
            except asyncio.CancelledError:
                logger.info("Message processor cancelled")
                break
            except Exception as e:
                logger.error(f"Error processing message: {e}")
                
    except Exception as e:
        logger.error(f"Fatal error in message processor: {e}")


async def run_agent_async(
    websocket: WebSocket, user_input: str, resume: bool = False, files: List[str] = [],
    extra_system_prompt: str = "",
):
    """Run the agent asynchronously and send results back to the websocket."""

    logger.info(f"run_agent_async called for websocket {id(websocket)}")
    logger.info(f"Active agents: {len(active_agents)}, WebSocket IDs: {[id(ws) for ws in active_agents.keys()]}")

    # Try to get agent by websocket first
    agent = active_agents.get(websocket)

    # If not found, try by session
    if not agent and websocket in connection_to_session:
        session_id = connection_to_session[websocket]
        agent = session_to_agent.get(session_id)
        
        if agent:
            logger.info(f"Found agent by session ID: {session_id}")
            # Update the websocket mapping
            active_agents[websocket] = agent

    if not agent:
        logger.error(f"No agent found for websocket {id(websocket)}")
        await send_error_event(
            websocket,
            "Agent not initialized for this connection. Please initialize the agent first by sending an 'init_agent' message.",
            "agent_not_initialized",
            session_id=str(connection_to_session.get(websocket)) if websocket in connection_to_session else None
        )
        return

    try:
        # Pass extraSystemPrompt to the agent for this turn (OpenClaw pattern)
        # PiNativeAgent/PiSession will include it in the JSONL prompt command
        if extra_system_prompt:
            agent._extra_system_prompt = extra_system_prompt
            logger.info("[extraSystemPrompt] Set on agent (%d chars): %s",
                       len(extra_system_prompt), extra_system_prompt[:100])
        else:
            agent._extra_system_prompt = None

        # Run the agent with the query
        await anyio.to_thread.run_sync(
            agent.run_agent, user_input, files, resume, abandon_on_cancel=True
        )
        
        # Send completion signal (not AGENT_RESPONSE, to avoid duplicating
        # the response already emitted by the agent via message_queue).
        event = RealtimeEvent(
            type=EventType.STREAM_COMPLETE,
            content={
                "message": "Task completed",
                "status": "completed",
            }
        )
        await send_event(websocket, event)

    except RuntimeError as e:
        error_msg = str(e).lower()
        logger.error(f"Runtime error in agent: {str(e)}")
        
        # Handle auth errors
        if "401" in error_msg or "unauthorized" in error_msg:
            await send_error_event(
                websocket,
                "Authentication failed. OAuth token may be expired or invalid.",
                "auth_error",
                suggestions=[
                    "Refresh your OAuth token",
                    "Re-authenticate with the server",
                    "Check if OAuth is properly configured"
                ]
            )
        # Handle Ollama-specific errors
        elif "out of memory" in error_msg:
            await send_error_event(
                websocket,
                "Model ran out of memory. Try a smaller model or reduce context length.",
                "ollama_oom",
                suggestions=[
                    "Switch to a smaller model (e.g., from llama3.1:8b to mistral:latest)",
                    "Clear conversation history and start fresh",
                    "Reduce the complexity of your request"
                ]
            )
        elif "context length" in error_msg:
            await send_error_event(
                websocket,
                "Context length exceeded. The conversation is too long for this model.",
                "context_exceeded",
                suggestions=[
                    "Start a new conversation",
                    "Use a model with larger context window",
                    "Enable context summarization"
                ]
            )
        elif "cannot connect to ollama" in error_msg:
            await send_error_event(
                websocket,
                "Cannot connect to Ollama server. Please ensure Ollama is running.",
                "ollama_connection",
                suggestions=[
                    "Start Ollama with: ollama serve",
                    "Check if Ollama is running on the correct port",
                    "Verify the Ollama base URL configuration"
                ]
            )
        else:
            # Generic runtime error
            await send_error_event(
                websocket,
                f"Runtime error: {str(e)}",
                "runtime_error"
            )
            
    except ValueError as e:
        # Handle validation errors
        logger.error(f"Validation error in agent: {str(e)}")
        await send_error_event(
            websocket,
            f"Invalid input: {str(e)}",
            "validation_error"
        )
        
    except asyncio.CancelledError:
        # Handle cancellation
        logger.info("Agent task was cancelled")
        event = RealtimeEvent(
            type=EventType.SYSTEM,
            content={"message": "Task cancelled by user"}
        )
        await send_event(websocket, event)
        raise  # Re-raise to properly handle cancellation
        
    except Exception as e:
        logger.error(f"Unexpected error running agent: {str(e)}")
        import traceback
        traceback.print_exc()
        
        await send_error_event(
            websocket,
            f"Unexpected error: {str(e)}",
            "unexpected_error",
            details=traceback.format_exc() if getattr(global_args, 'debug', False) else None
        )
    finally:
        # Clean up the task reference
        if websocket in active_tasks:
            del active_tasks[websocket]


def cleanup_connection(websocket: WebSocket):
    """Clean up resources associated with a websocket connection."""
    
    # Cancel message processor first
    if websocket in message_processors:
        processor = message_processors[websocket]
        processor.cancel()

        # Cancellation is fire-and-forget in sync context
        # The event loop will handle the CancelledError on next iteration

        del message_processors[websocket]

    # Cancel injection poller
    if websocket in injection_pollers:
        injection_pollers[websocket].cancel()
        del injection_pollers[websocket]

    # Cleanup MCP wrapper
    if websocket in active_mcp_wrappers:
        del active_mcp_wrappers[websocket]
    
    # Then cleanup agent
    if websocket in active_agents:
        agent = active_agents[websocket]

        # Stop any Pi coding sessions (tool-based or native)
        if hasattr(agent, "pi_session"):
            # PiNativeAgent — Pi IS the runtime
            try:
                agent.pi_session.stop()
            except Exception:
                pass
        if hasattr(agent, "tool_manager"):
            for tool in agent.tool_manager.tools:
                if hasattr(tool, "pi_session"):
                    try:
                        tool.pi_session.stop()
                    except Exception:
                        pass

        # Cancel any running sub-agents (OpenClaw cleanup pattern)
        if websocket in connection_to_session:
            try:
                from src.ii_agent.agents.subagent import SubagentRegistry
                registry = SubagentRegistry.get_instance()
                parent_id = str(connection_to_session[websocket])
                cancelled = registry.remove_all_for_parent(parent_id)
                if cancelled:
                    logger.info("Cleaned up %d sub-agents for session %s", cancelled, parent_id)
            except Exception:
                pass

        # Drain any remaining messages
        while not agent.message_queue.empty():
            try:
                agent.message_queue.get_nowait()
            except:
                break

        del active_agents[websocket]

    # Clean up session_to_agent registry (prevents stale entries in inter-agent messaging)
    if websocket in connection_to_session:
        sid = connection_to_session[websocket]
        _unregister_session(sid)
        del connection_to_session[websocket]

    # Remove from active connections
    active_connections.discard(websocket)


def setup_workspace(app, workspace_path):
    try:
        app.mount(
            "/workspace",
            StaticFiles(directory=workspace_path, html=True),
            name="workspace",
        )
    except RuntimeError:
        # Directory might not exist yet
        os.makedirs(workspace_path, exist_ok=True)
        app.mount(
            "/workspace",
            StaticFiles(directory=workspace_path, html=True),
            name="workspace",
        )


def main():
    """Main entry point for the WebSocket server."""
    global global_args

    # Parse command-line arguments
    parser = argparse.ArgumentParser(
        description="WebSocket Server for interacting with the Agent"
    )
    parser = parse_common_args(parser)
    parser.add_argument(
        "--host",
        type=str,
        default="0.0.0.0",
        help="Host to run the server on",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=9001,
        help="Port to run the server on",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug mode",
    )
    args = parser.parse_args()
    global_args = args

    global _server_port
    _server_port = args.port

    setup_workspace(app, args.workspace)

    # Log OAuth status
    logger.info(f"OAuth support: {'Available' if OAUTH_AVAILABLE else 'Not available'}")
    if OAUTH_AVAILABLE:
        logger.info(f"OAuth enabled: {os.getenv('ENABLE_OAUTH', 'false')}")

    # Start the FastAPI server
    logger.info(f"Starting WebSocket server on {args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port)


# HTTP endpoints remain the same...
# [Keep all the existing HTTP endpoints like upload, sessions, etc. as they are]

# ======================================================================
# SESSION WORKSPACE FILES — List & serve files solo agents drop in
# their per-session workspace dir (workspace/<session_id>/...).
# Mirrors the offices/drops endpoints above for solo-agent flows.
# ======================================================================

# _MAX_WORKSPACE_FILE_BYTES moved to src/ii_agent/server/constants.py.
# _resolve_session_workspace / _validate_session_owner moved to deps.py.


# ======================================================================
# WORKFLOW API
# ======================================================================

# ======================================================================
# SUBAGENT RUNS API
# ======================================================================

# ======================================================================
# USER PROFILE — Global USER.md (OpenClaw parity)
# ======================================================================

# Internal-bridge routes + _execute_bridge_tool moved to
# src/ii_agent/server/routers/internal.py and websocket/bridge.py.


if __name__ == "__main__":
    main()