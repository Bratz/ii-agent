"""HeadlessAgentFactory — Create fully-wired agents without a WebSocket.

This is the ii-agent equivalent of OpenClaw's Gateway agent runtime.
It creates agents from DB definitions, registers them in the global
session registry, and runs them headlessly (cron tasks, auto-wake for
inter-agent messaging, webhooks).

Architecture:
    HeadlessAgentFactory.create_headless_agent(agent_id)
      -> Loads agent definition from PostgreSQL (spinedb.agent)
      -> Creates LLM client via agent_builder.create_client_from_config()
      -> Assembles tools via agent_builder.assemble_tools_from_config()
      -> Creates AnthropicFC with websocket=None
      -> Wires all tool plumbing (sessions_send, subagent, cron, etc.)
      -> Registers in session_to_agent for inter-agent discoverability
      -> Returns (agent, session_uuid) ready for execution

    run_headless_turn(agent, instruction)
      -> Creates a temporary asyncio event loop (for daemon threads)
      -> Runs agent.run_agent(instruction) via executor
      -> Drains the message queue (DB persistence still works)
      -> Returns the agent's text result

    NOTE: run_headless_loop was REMOVED (OpenClaw refactor).
    Instead, sessions_send calls run_agent_step() directly per message.
    Cleanup is handled by threading.Timer in sessions_send_tool.py.
"""

from __future__ import annotations

import asyncio
import logging
import os
import queue as thread_queue
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from src.ii_agent.agents.session_registry import (
    session_to_agent,
    register_session,
    unregister_session,
)

if TYPE_CHECKING:
    from src.ii_agent.db.pg_manager import AgentManager

logger = logging.getLogger("websocket_server")

# Defaults (matching ws_server.py)
TOKEN_BUDGET = 120_000
MAX_OUTPUT_TOKENS_PER_TURN = 16384
MAX_TURNS = 200
HEADLESS_WORKSPACE_ROOT = Path.home() / ".ii-agent" / "headless"

def wire_agent_tools(
    agent: Any,
    tools: list,
    agent_def: Optional[Dict[str, Any]] = None,
    workspace_manager: Optional[Any] = None,
    agent_manager: Optional[Any] = None,
    office_slug: str = "",
    office_agent_ids: Optional[set] = None,
) -> None:
    """Wire tool plumbing on a newly-created agent.

    Replicates the wiring done in ws_server.py lines 772-810 and 1171-1232.
    Extracted here so both ws_server.py and HeadlessAgentFactory can reuse it.

    office_slug + office_agent_ids: when this agent was spawned in an office
    context, the sessions_send tool's `list` action will scope its DB roster
    to that office's agents only (otherwise the agent would see every agent
    from every office in the deployment, which is noisy and wrong).
    """
    if not hasattr(agent, '_pending_injections'):
        return

    log = getattr(agent, 'logger_for_agent_logs', logger)

    # 1. SpawnSubagentTool → completion queue + agent_manager for DB persistence
    for tool in tools:
        if hasattr(tool, 'completion_queue'):
            agent._pending_injections = tool.completion_queue
            if agent_manager and hasattr(tool, '_agent_manager'):
                tool._agent_manager = agent_manager
                log.info("Wired sub-agent DB persistence (agent_manager)")
            log.info("Wired sub-agent completion queue")
            break

    # 2. SessionsSendTool → live session registry + agent_manager for auto-wake
    _agent_display_name = (agent_def or {}).get("name") or getattr(agent, 'agent_name', None) or "Agent"
    for tool in tools:
        if (
            hasattr(tool, '_session_registry')
            and hasattr(tool, 'name')
            and tool.name == 'sessions_send'
        ):
            tool._session_registry = session_to_agent
            if agent_manager and hasattr(tool, '_agent_manager'):
                tool._agent_manager = agent_manager
            # Set sender_name so replies show the real agent name, not "Agent"
            tool._sender_name = _agent_display_name
            # Headless agents don't have a direct websocket — set to None explicitly
            if hasattr(tool, '_websocket'):
                tool._websocket = None
            # Office scoping (Feature: per-office roster)
            if office_slug and hasattr(tool, '_office_slug'):
                tool._office_slug = office_slug
                tool._office_agent_ids = office_agent_ids
            log.info(
                "Wired sessions_send to global session registry (auto-wake=%s, sender_name=%s, office=%s, office_agents=%s)",
                agent_manager is not None,
                _agent_display_name,
                office_slug or "none",
                len(office_agent_ids) if office_agent_ids else "none",
            )
            break

    # 3. CronTool → injection queue
    for tool in tools:
        if (
            hasattr(tool, '_injection_queue')
            and hasattr(tool, 'name')
            and tool.name == 'cron'
        ):
            tool._injection_queue = agent._pending_injections
            log.info("Wired cron tool injection queue")
            break

    # 4. CanvasTool → pending injections
    for tool in tools:
        if hasattr(tool, 'IS_CANVAS_TOOL') and tool.IS_CANVAS_TOOL:
            tool._pending_injections = agent._pending_injections
            log.info("Wired canvas tool to pending_injections")
            break

    # 5. ReadSkillTool — populate with DB + filesystem skill catalogs
    if agent_def:
        for tool in tools:
            if hasattr(tool, 'IS_READ_SKILL_TOOL') and tool.IS_READ_SKILL_TOOL:
                # DB skills
                tool._db_index = {}
                for s in agent_def.get("skills", []):
                    if s.get("is_enabled", True):
                        tool._db_index[s["name"].lower()] = s

                # Filesystem skills
                tool._fs_index = {}
                try:
                    from src.ii_agent.skills.loader import load_skills
                    ws_path = getattr(workspace_manager, 'workspace_dir', None) if workspace_manager else None
                    fs_skills = load_skills(workspace_dir=ws_path)
                    for s in fs_skills:
                        tool._fs_index[s.name.lower()] = s
                except Exception:
                    pass

                log.info(
                    "Wired ReadSkillTool: %d DB skills, %d FS skills",
                    len(tool._db_index), len(tool._fs_index),
                )
                break


class HeadlessAgentFactory:
    """Creates fully-wired agents from DB definitions without WebSocket.

    Usage::

        factory = HeadlessAgentFactory(agent_manager)
        agent, session_id = factory.create_headless_agent(
            agent_id=uuid.UUID("..."),
            run_kind="cron",
        )
        result = run_headless_turn(agent, "Do the thing")
        factory.cleanup(session_id)
    """

    def __init__(self, agent_manager: "AgentManager"):
        self._mgr = agent_manager

    def create_headless_agent(
        self,
        agent_id: uuid.UUID,
        *,
        instruction: str = "",
        run_kind: str = "default",
        context_mode: str = "lightweight",
        session_type: str = "headless",
        spawned_by: Optional[str] = None,
        stable_session_id: Optional[str] = None,
        office_dir: Optional[Path] = None,
        office_slug: str = "",
        office_agent_ids: Optional[set] = None,
        device_id: Optional[str] = None,
    ) -> Tuple[Any, uuid.UUID]:
        """Create a headless agent from a DB definition.

        Args:
            agent_id: UUID of the agent definition in spinedb.agent.
            instruction: Optional instruction to prepend to context.
            run_kind: "default", "cron", or "heartbeat" — controls bootstrap context.
            context_mode: "full" or "lightweight" — controls prompt verbosity.
            session_type: "headless", "cron", "hook" — for registry tracking.
            spawned_by: Optional parent session_id for spawn tree tracking.
            office_dir: Optional absolute path of an office workspace. Required
                for the bash bridge tool to set `cwd` correctly when this agent
                executes shell commands. If omitted (and no office context is
                inferable), bash falls back to the server's cwd.
            office_slug: Optional office slug (informational; used by the bash
                bridge for OFFICE_DIR env-var setting).
            device_id: Optional device_id of the office's owner. When set,
                this is written to the new memory.sessions row AND populated
                in `state._session_device_map[session_uuid]` so the bash
                bridge's office-discovery code path resolves correctly. This
                closes the "scheduled task fires headless, bash has no
                OFFICE_DIR" gap (see ARCHITECTURE.md / lessons.md #9).

        Returns:
            (agent, session_uuid) tuple.

        Raises:
            RuntimeError: If agent definition not found or creation fails.
        """
        # ── 1. Load agent definition from DB ────────────────────────────
        agent_def = self._mgr.get_agent_for_runtime(agent_id)
        if agent_def is None:
            raise RuntimeError(f"Agent {agent_id} not found in database")

        agent_name = agent_def.get("name", "headless-agent")
        model_name = agent_def["model_name"]
        thinking_tokens = agent_def.get("thinking_tokens", 0)
        tool_config = agent_def.get("tool_config", {})
        skills = agent_def.get("skills", [])
        identity = agent_def.get("identity") or {}

        logger.info(
            "Creating headless agent: name=%s model=%s run_kind=%s",
            agent_name, model_name, run_kind,
        )

        # ── Agent-stamped logging prefix ──
        _tag = f"[HEADLESS:{agent_name}]"
        logger.info("%s === AGENT DEFINITION LOADED ===", _tag)
        logger.info("%s   model_name     = %s", _tag, model_name)
        logger.info("%s   thinking_tokens= %s", _tag, thinking_tokens)
        logger.info("%s   tool_config    = %s", _tag, tool_config)
        # Render identity readably: distinguish missing/null from real values.
        # Previously str(None) → "None" (literal string) which masked whether
        # the field was actually populated.
        if identity:
            _id_render = {
                k: ("(unset)" if v in (None, "None", "") else str(v)[:60])
                for k, v in identity.items()
            }
        else:
            _id_render = "(none)"
        logger.info("%s   identity       = %s", _tag, _id_render)
        _soul_preview = (agent_def.get("soul_text") or "")[:200].replace('\n', ' | ')
        logger.info("%s   soul_text      = %s...", _tag, _soul_preview)
        logger.info("%s   skills_count   = %d", _tag, len(skills))
        for i, sk in enumerate(skills):
            logger.info("%s   skill[%d]       = name=%s enabled=%s desc=%s",
                        _tag, i, sk.get("name"), sk.get("is_enabled", True),
                        (sk.get("description") or "")[:80])

        # ── 2. Create workspace ─────────────────────────────────────────
        # Use stable session ID if provided (for office chat persistence)
        # Otherwise generate a random UUID (one-off headless runs)
        if stable_session_id:
            # Pad to valid UUID format
            _padded = stable_session_id.ljust(32, '0')[:32]
            session_uuid = uuid.UUID(_padded)
            workspace_dir = HEADLESS_WORKSPACE_ROOT / str(agent_id) / stable_session_id
            logger.info("Using stable session: %s (workspace=%s)", stable_session_id, workspace_dir)
        else:
            session_uuid = uuid.uuid4()
            workspace_dir = HEADLESS_WORKSPACE_ROOT / str(agent_id) / str(session_uuid)[:8]
        workspace_dir.mkdir(parents=True, exist_ok=True)

        from src.ii_agent.utils.workspace_manager import WorkspaceManager
        workspace_manager = WorkspaceManager(workspace_dir)

        # ── 3. Create DB session for tracking ───────────────────────────
        db_session = self._mgr.create_agent_session(agent_id=agent_id)
        db_session_id = uuid.UUID(db_session["id"])

        # Register in memory.sessions so headless agents can use
        # simple_memory without FK violations on working_session_state.
        # This MUST succeed for memory to work — log clearly if it fails.
        _memory_session_ok = False
        try:
            from src.ii_agent.db.memory_manager import MemoryManager
            _mm = MemoryManager()
            # Pass device_id when known so /api/sessions/{device_id} can
            # surface scheduled-task and office-chat sessions in the UI
            # (closes the "device_id always NULL on headless rows" gap).
            _mm.create_session(
                session_uuid,
                workspace_path=workspace_dir,
                device_id=(device_id or None),
            )
            _memory_session_ok = True
            logger.info("%s Memory session created: %s", _tag, session_uuid)
        except Exception as _mem_err:
            logger.error(
                "%s MEMORY SESSION CREATION FAILED — memory tools will NOT persist data. "
                "Error: %s. Check PG_HOST/PG_DATABASE/PG_PASSWORD env vars and PostgreSQL connectivity.",
                _tag, _mem_err,
            )

        # ── 4. Build system prompt ──────────────────────────────────────
        from src.ii_agent.agents.agent_builder import (
            build_system_prompt,
            create_client_from_config,
            assemble_tools_from_config,
        )

        # Build bootstrap files dict from agent definition
        bootstrap_files = {}
        if agent_def.get("bootstrap_prompt_md"):
            bootstrap_files["bootstrap_md"] = agent_def["bootstrap_prompt_md"]
        # Global USER.md from PgUserProfile (OpenClaw parity)
        _owner_id = agent_def.get("owner_id", "")
        if _owner_id:
            try:
                _user_profile = self._mgr.get_user_profile(_owner_id)
                if _user_profile and _user_profile.get("user_md"):
                    bootstrap_files["user_md"] = _user_profile["user_md"]
            except Exception:
                pass
        # Per-agent fallback
        if "user_md" not in bootstrap_files and agent_def.get("bootstrap_user_md"):
            bootstrap_files["user_md"] = agent_def["bootstrap_user_md"]

        # Load memory summary for context — try multiple sources:
        #   1. Context summary from previous session (get_latest_summary)
        #   2. Scratchpad/MEMORY.md content (get_scratchpad)
        #   3. MEMORY.md file on disk (direct read)
        memory_summary = None
        try:
            from src.ii_agent.db.memory_manager import MemoryManager
            memory_mgr = MemoryManager()

            # Try 1: Latest context summary from DB
            summary = memory_mgr.get_latest_summary(session_uuid)
            if summary:
                memory_summary = summary[:1500]
                logger.info("%s Loaded context summary from DB (%d chars)", _tag, len(memory_summary))

            # Try 2: Scratchpad (MEMORY.md synced to DB)
            if not memory_summary:
                scratchpad = memory_mgr.get_scratchpad(session_uuid)
                if scratchpad and scratchpad.strip():
                    memory_summary = scratchpad[:1500]
                    logger.info("%s Loaded scratchpad from DB (%d chars)", _tag, len(memory_summary))

            # Try 3: MEMORY.md file on disk (source of truth for file-based memory)
            if not memory_summary:
                _mem_file = workspace_dir / "memory" / "MEMORY.md"
                if _mem_file.exists():
                    _content = _mem_file.read_text(encoding="utf-8").strip()
                    if _content:
                        memory_summary = _content[:1500]
                        logger.info("%s Loaded MEMORY.md from disk (%d chars)", _tag, len(memory_summary))

            if not memory_summary:
                logger.info("%s No memory context found for agent", _tag)
        except Exception as _mem_err:
            logger.warning("%s Failed to load memory context: %s", _tag, _mem_err)

        system_prompt = build_system_prompt(
            soul_text=agent_def.get("soul_text", ""),
            skills=skills,
            memory_summary=memory_summary,
            identity=identity,
            bootstrap_files=bootstrap_files or None,
            context_mode=context_mode,
            run_kind=run_kind,
        )

        # P8.a-10 (2026-05-26) — Inject A2UI v0.9 rules when the agent has
        # `return_a2ui_to_user` enabled. Only the RULES block (~2 KB) is
        # always-loaded; the full schema reference (component types,
        # patterns, examples — ~4.5 KB more) lives in per-agent DB skills
        # `a2ui-shape` / `a2ui-shape-customer` and is loaded lazily via
        # `read_skill` only when the agent actually authors a surface.
        #
        # Previously injected the full A2UI_PROMPT_INSTRUCTIONS — that
        # ~7 KB block was 80% reference, and its "FOR THE FORM TAB"
        # framing leaked into customer-channel agent decisions (Aura).
        # See tasks/todo.md P8.a-10 for the rationale + lessons.md entry.
        #
        # Only fires when the operator explicitly opted the agent in by
        # listing the tool in tool_config.enabled_tools — agents that have
        # the tool wired but not enabled keep their current prompt
        # unchanged.
        _enabled_tools = (tool_config or {}).get("enabled_tools") or []
        if "return_a2ui_to_user" in _enabled_tools:
            from src.ii_agent.prompts.a2ui_instructions import A2UI_RULES
            system_prompt = system_prompt + "\n\n" + A2UI_RULES

        logger.info("%s === SYSTEM PROMPT BUILT ===", _tag)
        logger.info("%s   prompt_length  = %d chars", _tag, len(system_prompt))
        _prompt_preview = system_prompt[:300].replace('\n', ' | ')
        logger.info("%s   prompt_preview = %s...", _tag, _prompt_preview)

        # Append instruction context for cron runs
        if run_kind == "cron" and instruction:
            system_prompt += (
                "\n\n## Scheduled Task Context\n\n"
                "This is an automated scheduled task run. "
                "Execute the following instruction and report the result concisely.\n"
            )

        # ── 5. Create LLM client ───────────────────────────────────────
        client = create_client_from_config(
            model_name=model_name,
            thinking_tokens=thinking_tokens,
        )

        # ── 6. Assemble tools ──────────────────────────────────────────
        # Gap #10: Use a placeholder asyncio.Queue here. run_headless_turn()
        # will replace it with a fresh Queue bound to the correct event loop.
        # This avoids "Queue is bound to a different event loop" errors when
        # the turn creates its own asyncio loop in a daemon thread.
        message_queue = asyncio.Queue()

        # Memory manager for memory tools
        memory_manager_inst = None
        memory_file = None
        try:
            from src.ii_agent.db.memory_manager import MemoryManager
            memory_manager_inst = MemoryManager()
            memory_file = workspace_dir / "memory" / "MEMORY.md"
            memory_file.parent.mkdir(parents=True, exist_ok=True)
            logger.info("%s Memory manager initialized, file=%s", _tag, memory_file)
        except Exception as _mm_err:
            logger.error(
                "%s MEMORY MANAGER INIT FAILED — agent will have NO memory tools. "
                "Error: %s. Ensure PostgreSQL is running and PG_* env vars are set.",
                _tag, _mm_err,
            )

        # ── Embedding provider (for vector memory search) ──
        # Reuses the singleton factory — same provider instance across all
        # headless agents. Provider is stateless and thread-safe.
        embedding_provider = None
        try:
            from src.ii_agent.memory.embedding import create_embedding_provider
            embedding_provider = create_embedding_provider()
            if embedding_provider:
                logger.info("%s Embedding provider: %s (%dd)",
                            _tag, type(embedding_provider).__name__,
                            embedding_provider.dimension)
            else:
                logger.info("%s No embedding provider — memory search will use keywords only", _tag)
        except Exception as _emb_err:
            logger.warning("%s Embedding provider init failed: %s", _tag, _emb_err)

        # ── MCP wrapper for banking tools (headless agents need this too) ──
        # Must pass OAuth token for authenticated MCP servers (matches ws_server.py pattern)
        mcp_wrapper = None
        mcp_cfg = agent_def.get("mcp_config")

        # Auto-inherit MCP config from environment when banking=true but no explicit config
        if tool_config.get("banking", False) and not mcp_cfg:
            _default_url = os.getenv("CORE_BANKING_URL", "http://localhost:8082")
            _default_sse = os.getenv("MCP_SSE_ENDPOINT", "/sse")
            mcp_cfg = {"base_url": _default_url, "sse_endpoint": _default_sse}
            logger.info("%s Auto-inherited MCP config for banking: %s", _tag, _default_url)

        if tool_config.get("banking", False) and mcp_cfg:
            try:
                from wrappers.mcp_client_wrapper import MCPClientWrapper
                import asyncio as _asyncio

                # Get OAuth token — create a fresh token manager from env
                # Can't use asyncio.run() here because uvicorn's loop is already running.
                # Use a dedicated thread with its own event loop instead.
                oauth_token = None
                _oauth_mgr = None
                try:
                    from src.ii_agent.utils.oauth_utils import OAuthTokenManager
                    _oauth_mgr = OAuthTokenManager.from_env()
                    if _oauth_mgr:
                        import concurrent.futures
                        def _fetch_token():
                            """Run in a separate thread with its own event loop."""
                            loop = _asyncio.new_event_loop()
                            try:
                                return loop.run_until_complete(_oauth_mgr.get_valid_token())
                            finally:
                                loop.close()
                        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                            oauth_token = pool.submit(_fetch_token).result(timeout=15)
                        if oauth_token:
                            logger.info("OAuth token acquired for headless MCP wrapper (from env)")
                        else:
                            logger.warning("OAuth token manager returned None token")
                    else:
                        logger.debug("No OAuth token manager from env (ENABLE_OAUTH or OAUTH_REFRESH_TOKEN missing)")
                except Exception as oauth_err:
                    logger.warning("Failed to get OAuth token for headless MCP: %s", oauth_err)

                _base = mcp_cfg.get("base_url", "http://localhost:8082")
                _sse = mcp_cfg.get("sse_endpoint", "")
                # Resolve relative SSE endpoint — SSE runs on port 8084/mcp
                if _sse and not _sse.startswith("http"):
                    import os as _os
                    _sse = _os.getenv("MCP_SSE_ENDPOINT", "http://localhost:8084/mcp")
                mcp_wrapper = MCPClientWrapper(
                    base_url=_base,
                    sse_endpoint=_sse or "http://localhost:8084/mcp",
                    api_key=mcp_cfg.get("api_key", ""),
                    oauth_token=oauth_token,
                )

                # Set the token manager for auto-refresh (like ws_server.py line 1380)
                if _oauth_mgr and hasattr(mcp_wrapper, 'set_oauth_token_manager'):
                    mcp_wrapper.set_oauth_token_manager(_oauth_mgr)
                    logger.info("OAuth token manager set for headless MCP wrapper")

                # Initialize MCP wrapper synchronously from this thread.
                # We may be inside a running event loop (uvicorn/anyio), so
                # use a fresh loop in a separate thread to avoid conflicts.
                #
                # CRITICAL: Do NOT close the event loop after init. The MCP
                # transport stores an httpx.AsyncClient bound to this loop.
                # Closing the loop causes "Event loop is closed" errors when
                # the bridge later calls execute_tool(). Instead, store the
                # loop on the wrapper and reuse it for tool execution.
                import concurrent.futures
                _mcp_loop = None
                def _init_mcp():
                    nonlocal _mcp_loop
                    _mcp_loop = _asyncio.new_event_loop()
                    _asyncio.set_event_loop(_mcp_loop)
                    _mcp_loop.run_until_complete(mcp_wrapper.initialize())
                    # DO NOT close _mcp_loop — transport's httpx client needs it
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as _pool:
                    _pool.submit(_init_mcp).result(timeout=30)
                # Store the loop on the wrapper so banking tools can use it
                mcp_wrapper._mcp_loop = _mcp_loop
                logger.info("%s MCP wrapper created (oauth=%s)", _tag, "yes" if oauth_token else "no")
                # Log discovered MCP tools from tool_registry (MCPClientWrapper stores tools there)
                if hasattr(mcp_wrapper, 'tool_registry') and mcp_wrapper.tool_registry:
                    try:
                        stats = mcp_wrapper.tool_registry.get_statistics()
                        logger.info("%s MCP tool registry: %s", _tag, stats)
                    except Exception:
                        logger.info("%s MCP tool_registry present (initialized=%s)", _tag, getattr(mcp_wrapper, '_initialized', '?'))
                else:
                    logger.warning("%s MCP wrapper has no tool_registry!", _tag)
            except Exception as mcp_err:
                logger.warning("MCP init failed for headless agent: %s", mcp_err)
                mcp_wrapper = None

        tools = assemble_tools_from_config(
            tool_config=tool_config,
            client=client,
            workspace_manager=workspace_manager,
            message_queue=message_queue,
            mcp_wrapper=mcp_wrapper,
            memory_manager=memory_manager_inst,
            session_id=session_uuid,
            memory_file=memory_file,
            office_dir=office_dir,
            embedding_provider=embedding_provider,
        )

        # ── Detailed tool logging ──
        tool_names = [getattr(t, 'name', type(t).__name__) for t in tools]
        mcp_tools = [n for n in tool_names if 'banking' in n.lower() or 'api' in n.lower() or 'mcp' in n.lower() or 'invoke' in n.lower()]
        logger.info("%s === TOOLS ASSEMBLED ===", _tag)
        logger.info("%s   total_tools    = %d", _tag, len(tools))
        logger.info("%s   mcp_wrapper    = %s", _tag, "YES" if mcp_wrapper else "NO")
        logger.info("%s   mcp_tools      = %s", _tag, mcp_tools or "none")
        logger.info("%s   all_tools      = %s", _tag, ", ".join(tool_names))

        # ── 7. Create context manager with model-aware token budget ────
        from src.ii_agent.llm.token_counter import TokenCounter
        from src.ii_agent.llm.context_manager import LLMSummarizingContextManager
        from src.ii_agent.core.context_window_guard import resolve_context_window

        token_counter = TokenCounter()

        # Resolve token budget from model metadata + agent config
        _agent_context_cap = agent_def.get("context_tokens")  # Optional per-agent cap
        _ctx_info = resolve_context_window(
            model_name=model_name,
            agent_context_tokens=_agent_context_cap,
        )
        logger.info(
            "%s   context_budget  = %d tokens (source=%s)",
            _tag, _ctx_info.tokens, _ctx_info.source,
        )

        context_manager = LLMSummarizingContextManager(
            client=client,
            token_counter=token_counter,
            logger=logger,
            token_budget=_ctx_info.tokens,
        )

        # ── 8. Create agent (PiNativeAgent or AnthropicFC) ───────────
        # Mirror ws_server.py decision logic: use PiNativeAgent when
        # pi_coding is enabled, fallback to AnthropicFC otherwise.
        _use_pi_runtime = tool_config.get("pi_coding", False)
        agent = None

        if _use_pi_runtime:
            try:
                from src.ii_agent.tools.pi.pi_session import PiSession
                from src.ii_agent.agents.pi_native_agent import PiNativeAgent

                pi_model = os.environ.get("PI_MODEL", "claude-sonnet-4-5")
                # PERF FIX: OpenClaw disables thinking for AnthropicFC subagents
                # (thinking_tokens=0). For Pi subagents, thinking adds 2048 tokens
                # PER API CALL × 3-5 calls = 6-10K tokens of thinking overhead.
                # With Sonnet 4 (budget-based, not adaptive), "off" skips the
                # thinking block entirely — matching OpenClaw's subagent strategy.
                # Override with PI_HEADLESS_THINKING_LEVEL env var if needed.
                if run_kind == "auto_wake":
                    _default_thinking = os.environ.get("PI_HEADLESS_THINKING_LEVEL", "off")
                else:
                    _default_thinking = "medium"
                pi_thinking = os.environ.get("PI_THINKING_LEVEL", _default_thinking)
                if run_kind == "auto_wake":
                    _default_timeout = int(os.environ.get("PI_HEADLESS_TIMEOUT", "600"))
                else:
                    _default_timeout = int(os.environ.get("PI_TIMEOUT", "300"))
                pi_timeout = _default_timeout

                # Build skill catalog for pi-runner
                _skill_catalog = [
                    {"name": s.get("name", ""), "description": s.get("description", "")}
                    for s in skills
                    if s.get("is_enabled", True)
                ]

                # Backend URL for pi-runner's HTTP bridge
                # Use WS_SERVER_PORT (default 9001) — the ws_server that owns
                # session_to_agent and has the bridge endpoints with tool access.
                # II_AGENT_PORT may point to main.py (9000) which has a separate
                # empty registry and can't find headless agent tools.
                _backend_port = int(os.environ.get("WS_SERVER_PORT", "9001"))
                _backend_url = f"http://localhost:{_backend_port}"

                # PERF FIX: For auto-wake headless agents, restrict Pi to ONLY
                # the tools this agent actually needs. Without this, Pi registers
                # 20+ bridge tools (email, cron, chart, pdf, subagent, etc.)
                # PLUS 15 built-in tools = 35 tools × full JSON schemas in every
                # Claude API call. This causes 5-10 minute response times.
                # With enabledTools, Pi only exposes the tools the agent has.
                _enabled_tools = None
                if run_kind in ("auto_wake", "office_chat"):
                    # ── OpenClaw pattern: tool_config.enabled_tools ──
                    # If the agent definition specifies an explicit enabled_tools
                    # list in tool_config, use it directly (user-configured).
                    # Otherwise fall back to role-based defaults.
                    _user_tools = tool_config.get("enabled_tools")

                    if _user_tools and isinstance(_user_tools, list):
                        # User-configured: use EXACTLY what they specified,
                        # PLUS the comms baseline that's not really optional:
                        #   - read_skill   — every agent loads skills lazily
                        #   - sessions_send — inter-agent fabric for office mode;
                        #     _build_pi_prompt unconditionally tells the agent
                        #     to use it, so dropping the tool produced phantom
                        #     "Tool sessions_send not found" turns (~7s waste).
                        # message_user is NOT forced — FormBuilder needs to be
                        # forced to use return_a2ui_to_user instead of text.
                        _essential_tools = {"read_skill", "sessions_send"} | set(_user_tools)
                        logger.info(
                            "[HEADLESS:%s] Using user-configured enabled_tools: %s",
                            agent_name, _essential_tools,
                        )
                    else:
                        # Fallback: role-based defaults
                        _has_banking = tool_config.get("banking", False)
                        _is_form_agent = "form" in agent_name.lower() or "form_builder" in agent_name.lower()

                        _essential_tools = {"read_skill", "sessions_send", "message_user"}
                        if _has_banking:
                            # invoke + get_api_structure for schema-driven validation
                            # (CSA checks required fields from schema before filling payload)
                            _essential_tools |= {"invoke_banking_api", "get_api_structure"}
                        if _is_form_agent:
                            _essential_tools |= {"canvas", "return_a2ui_to_user"}

                        logger.info(
                            "[HEADLESS:%s] Using role-based defaults: banking=%s, form=%s → %s",
                            agent_name, _has_banking, _is_form_agent, _essential_tools,
                        )
                    # Also include any tool from tool_config that's explicitly enabled
                    _tool_names = set()
                    for _t in tools:
                        _tname = getattr(_t, 'name', '')
                        if _tname and _tname in _essential_tools:
                            _tool_names.add(_tname)
                        # Also add mcp_tool_name for banking tools
                        _mcp_name = getattr(_t, 'mcp_tool_name', '')
                        if _mcp_name and _mcp_name in _essential_tools:
                            _tool_names.add(_mcp_name)
                    _enabled_tools = list(_tool_names) if _tool_names else None
                    logger.info(
                        "[HEADLESS:%s] Restricting Pi to %d essential tools: %s (from %d total Python tools)",
                        agent_name, len(_enabled_tools) if _enabled_tools else 0,
                        _enabled_tools, len(tools),
                    )

                # OpenClaw pattern: DON'T pre-load all skill texts into the
                # system prompt. Only names + descriptions go in (via
                # build_system_prompt). The agent calls read_skill(name)
                # at runtime to fetch the ONE skill it needs.
                # Pre-loading ALL skills causes cross-contamination — the LLM
                # sees tool names mentioned in unrelated skills and uses them.
                logger.info(
                    "[HEADLESS:%s] Using OpenClaw lazy-load pattern — %d skills available via read_skill, not pre-loaded",
                    agent_name, len([s for s in skills if s.get("is_enabled", True)]),
                )

                # ── Agent mode: bridge / coding / hybrid ─────────────────
                _agent_mode = tool_config.get("agent_mode", "bridge")
                _append_system_prompt = None

                if _agent_mode == "coding":
                    # Pi's default "You are an expert coding assistant" is the base.
                    # Identity/soul goes into appendSystemPrompt.
                    _parts = []
                    if identity:
                        if identity.get("name"):
                            _parts.append(f"Your name is {identity['name']}.")
                        if identity.get("creature"):
                            _parts.append(f"You are a {identity['creature']}.")
                        if identity.get("vibe"):
                            _parts.append(f"Your communication style is {identity['vibe']}.")
                        if identity.get("emoji"):
                            _parts.append(f"Your signature emoji is {identity['emoji']}.")
                    if agent_def.get("soul_text", "").strip():
                        _parts.append(agent_def["soul_text"].strip())
                    _append_system_prompt = "\n\n".join(_parts) if _parts else None
                    _enriched_prompt = None  # Pi uses its default prompt
                    logger.info(
                        "[HEADLESS:%s] coding mode: identity via appendSystemPrompt (%d chars)",
                        agent_name, len(_append_system_prompt or ""),
                    )
                elif _agent_mode == "hybrid":
                    _enriched_prompt = system_prompt  # our custom prompt + Pi native tools
                    logger.info("[HEADLESS:%s] hybrid mode: custom prompt + Pi native tools", agent_name)
                else:
                    _enriched_prompt = system_prompt  # bridge (current behavior)

                # When exec: true in tool_config, let Pi keep its built-in tools
                # (bash, read, write, edit) so the agent can run shell commands.
                # This matches OpenClaw's "coding" profile.
                _keep_builtins = tool_config.get("exec", False) is True

                # ── Session persistence (OpenClaw-aligned) ──
                # Default: continue_recent. pi-runner will resume the most
                # recent JSONL session in this dir, or create a new one.
                # That gives multi-turn continuity natively without our
                # server-side prompt-buffer workaround.
                # Override per agent via tool_config["session_mode"]
                # (values: "continue_recent" / "create" / "inmemory").
                # Override globally via env IIA_PI_SESSION_MODE=inmemory.
                _session_mode = (
                    tool_config.get("session_mode")
                    or os.getenv("IIA_PI_SESSION_MODE")
                    or "continue_recent"
                )
                # Stable per-agent session dir. Same agent across spawns
                # always reads/writes the same JSONL file, so prior turns
                # replay automatically.
                _pi_session_dir = workspace_dir / ".pi-session"
                try:
                    _pi_session_dir.mkdir(parents=True, exist_ok=True)
                except Exception:
                    _pi_session_dir = None  # fall back to pi default if mkdir fails

                pi_session = PiSession(
                    model=pi_model,
                    workspace_dir=workspace_dir,
                    timeout=pi_timeout,
                    thinking_level=pi_thinking,
                    use_embedded=True,
                    backend_url=_backend_url,
                    agent_id=str(agent_id),
                    session_id=str(session_uuid),
                    skill_catalog=_skill_catalog,
                    enabled_tools=_enabled_tools,
                    system_prompt=_enriched_prompt,
                    keep_builtin_tools=_keep_builtins,
                    agent_mode=_agent_mode,
                    append_system_prompt=_append_system_prompt,
                    session_dir=_pi_session_dir,
                    session_mode=_session_mode,
                )
                logger.info(
                    "[HEADLESS:%s] Pi session persistence: mode=%s dir=%s",
                    agent_name, _session_mode,
                    str(_pi_session_dir) if _pi_session_dir else "<pi default>",
                )
                agent = PiNativeAgent(
                    system_prompt=system_prompt,
                    workspace_manager=workspace_manager,
                    message_queue=message_queue,
                    logger_for_agent_logs=logger,
                    pi_session=pi_session,
                    websocket=None,            # ← Headless
                    session_id=session_uuid,
                    max_turns=MAX_TURNS,
                )
                # Store tools on the dummy tool_manager so the pi-runner bridge
                # can find MCP/banking tools for execution via _execute_bridge_tool()
                if hasattr(agent, 'tool_manager') and hasattr(agent.tool_manager, 'set_tools'):
                    agent.tool_manager.set_tools(tools)
                # Direct backup for bridge fallback — _execute_bridge_tool()
                # may not find tools via tool_manager.get_tools() on headless agents
                agent._bridge_tools = list(tools)
                logger.info(
                    "Created PiNativeAgent HEADLESS (model=%s, thinking=%s, skills=%d)",
                    pi_model, pi_thinking, len(_skill_catalog),
                )
            except Exception as pi_err:
                logger.warning(
                    "PiNativeAgent creation failed for headless, "
                    "falling back to AnthropicFC: %s", pi_err,
                )

        if agent is None:
            from src.ii_agent.agents.anthropic_fc import AnthropicFC

            agent = AnthropicFC(
                system_prompt=system_prompt,
                client=client,
                tools=tools,
                workspace_manager=workspace_manager,
                message_queue=message_queue,
                logger_for_agent_logs=logger,
                context_manager=context_manager,
                max_output_tokens_per_turn=MAX_OUTPUT_TOKENS_PER_TURN,
                max_turns=MAX_TURNS,
                websocket=None,           # ← Headless: no browser
                session_id=session_uuid,
                interactive_mode=False,   # ← Headless: don't wait for user
            )

        # ── 9. Wire tool plumbing ──────────────────────────────────────
        wire_agent_tools(
            agent=agent,
            tools=tools,
            agent_def=agent_def,
            workspace_manager=workspace_manager,
            agent_manager=self._mgr,
            office_slug=office_slug,
            office_agent_ids=office_agent_ids,
        )

        # ── Verify wiring results ──
        logger.info("%s === WIRING COMPLETE ===", _tag)
        # Check ReadSkillTool wiring
        for tool in tools:
            if hasattr(tool, 'IS_READ_SKILL_TOOL') and tool.IS_READ_SKILL_TOOL:
                db_skills = list(getattr(tool, '_db_index', {}).keys())
                fs_skills = list(getattr(tool, '_fs_index', {}).keys())
                logger.info("%s   ReadSkillTool: db_skills=%s fs_skills=%s", _tag, db_skills, fs_skills)
                break
        # Check sessions_send wiring
        for tool in tools:
            if getattr(tool, 'name', '') == 'sessions_send':
                has_registry = bool(getattr(tool, '_session_registry', None))
                has_mgr = bool(getattr(tool, '_agent_manager', None))
                logger.info("%s   sessions_send: registry=%s agent_manager=%s", _tag, has_registry, has_mgr)
                break

        # Store agent_def for bootstrap system (OpenClaw parity)
        agent._agent_def = agent_def

        # ── 10. Set metadata ───────────────────────────────────────────
        agent.session_id = session_uuid
        agent.agent_name = agent_name
        agent.agent_definition_id = str(agent_id)
        agent.agent_manager = self._mgr
        agent.agent_session_id = db_session_id
        # Routing context used downstream by run_agent_step to wire audit
        # metadata onto ApprovalTool (memory.approvals + allowlist scoping).
        # Stored on the agent so the wire site doesn't need them in its
        # own closure scope.
        agent.device_id = device_id
        agent.office_slug = office_slug

        # PG event persistence
        agent._use_pg_events = True
        agent._pg_agent_manager = self._mgr
        agent._pg_session_id = db_session_id

        # ── 11. Store agent metadata for run_agent_step access ────────
        agent._ask_fallback = agent_def.get("ask_fallback") or tool_config.get("ask_fallback", "deny")
        agent._mcp_wrapper = mcp_wrapper  # Store for cleanup after turn completes
        agent._embedding_provider = embedding_provider  # For episodic memory auto-embedding
        agent._memory_manager = memory_manager_inst  # For episodic memory persistence
        agent._session_uuid = session_uuid  # For episodic memory session scoping

        # ── 12. Register in global session registry ────────────────────
        register_session(session_uuid, agent, session_type=session_type, spawned_by=spawned_by)

        # ── 12b. Populate _session_device_map so the bash bridge can resolve
        # OFFICE_DIR + cwd correctly. The map is keyed by both UUID and string
        # representation because the bridge does its own UUID-vs-str conversion
        # depending on the call path. See bridge.py office-discovery block.
        if device_id:
            try:
                from src.ii_agent.server import state as _server_state
                _server_state._session_device_map[str(session_uuid)] = device_id
                logger.info(
                    "%s Bound session %s to device_id %s (office=%s) for bridge OFFICE_DIR resolution",
                    _tag, str(session_uuid)[:8], device_id, office_slug or "(none)",
                )
            except Exception as _bind_err:
                logger.warning(
                    "%s Failed to populate _session_device_map: %s", _tag, _bind_err
                )

        logger.info("%s === AGENT READY ===", _tag)
        logger.info("%s   session_id     = %s", _tag, str(session_uuid)[:8])
        logger.info("%s   runtime        = %s", _tag, type(agent).__name__)
        logger.info("%s   tools_count    = %d", _tag, len(tools))
        logger.info("%s   session_type   = %s", _tag, session_type)

        return agent, session_uuid

    def cleanup(self, session_uuid: uuid.UUID) -> None:
        """Unregister a headless agent and clean up resources."""
        agent = unregister_session(session_uuid)
        if agent:
            # Stop any Pi sessions
            if hasattr(agent, 'pi_session'):
                try:
                    agent.pi_session.stop()
                except Exception:
                    pass

            # Cancel sub-agents
            try:
                from src.ii_agent.agents.subagent import SubagentRegistry
                registry = SubagentRegistry.get_instance()
                cancelled = registry.remove_all_for_parent(str(session_uuid))
                if cancelled:
                    logger.info(
                        "Cleaned up %d sub-agents for headless session %s",
                        cancelled, str(session_uuid)[:8],
                    )
            except Exception:
                pass

            logger.info("Headless agent cleaned up: %s", str(session_uuid)[:8])


# ═══════════════════════════════════════════════════════════════════════
# Execution helpers — run agent turns in background/daemon threads
# ═══════════════════════════════════════════════════════════════════════


async def _process_messages_headless(agent: Any, event_bus=None) -> None:
    """Drain the agent's message_queue in the background.

    For PiNativeAgent, the Pi subprocess handles tool calls via the HTTP
    bridge so this queue is mostly idle.  We drain it to prevent backpressure
    and to allow any message_user / canvas calls to be processed.

    If *event_bus* (a :class:`RunEventBus`) is provided, events are
    forwarded there so the SSE generator can yield them in real-time.
    """
    q = getattr(agent, 'message_queue', None)
    if q is None:
        return
    try:
        while True:
            msg = await q.get()
            # Forward to RunEventBus if available (SSE real-time streaming)
            if event_bus is not None:
                try:
                    from src.ii_agent.core.event import RealtimeEvent
                    if isinstance(msg, RealtimeEvent):
                        event_bus.emit(msg)
                    elif isinstance(msg, dict) and "type" in msg:
                        # Raw dict — wrap in RealtimeEvent
                        event_bus.emit_raw(msg.get("type", "system"), msg)
                except Exception:
                    pass
            # DB persistence happens inside the tool implementations.
    except asyncio.CancelledError:
        pass


def run_agent_step(
    agent: Any,
    instruction: str,
    timeout_seconds: int = 600,
    extra_system_prompt: str = "",
    event_bus=None,
) -> str:
    """Run a single agent step — equivalent to OpenClaw's runAgentStep().

    Creates a temporary asyncio event loop (safe for daemon threads),
    runs the agent's LLM turn, drains the message queue, and returns
    the text result.  Each call is an ephemeral step — the agent process
    completes and returns; there is no persistent loop.

    Args:
        agent: The agent instance (PiNativeAgent or AnthropicFC).
        instruction: The user instruction to process.
        timeout_seconds: Maximum time for the step.
        extra_system_prompt: Per-step system prompt injection
            (OpenClaw extraSystemPrompt pattern).

    Returns:
        The agent's text response, or error message.
    """
    agent_name = getattr(agent, 'agent_name', type(agent).__name__)
    _tag = f"[HEADLESS:{agent_name}]"
    logger.info(
        "%s run_headless_turn START: runtime=%s, instruction=%d chars, timeout=%ds",
        _tag, type(agent).__name__, len(instruction), timeout_seconds,
    )
    logger.info("%s   instruction_preview: %s", _tag, instruction[:400].replace('\n', ' | '))
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    result_text = ""
    # Track the message-pump task so the finally block can cancel it on ALL
    # exit paths (success, TimeoutError, generic Exception, externally-killed
    # Pi process).  Previously the cancel lived in the success branch only,
    # which meant exception paths closed the loop with the task still
    # awaiting q.get() — the source of "Task was destroyed but it is
    # pending! / Event loop is closed" warnings.
    msg_task = None

    # Gap #10: Save the old message_queue and event loop so we can restore
    # them after the turn.  The old queue may be an asyncio.Queue bound to
    # a *different* (possibly closed) event loop.
    old_queue = getattr(agent, 'message_queue', None)
    old_loop = getattr(agent, '_loop', None)

    try:
        # Inject per-step system prompt (OpenClaw extraSystemPrompt pattern)
        if extra_system_prompt:
            agent._extra_system_hint = extra_system_prompt

        # Create a FRESH asyncio.Queue inside THIS loop so that all
        # coroutines (message processor, agent turn) share the same loop.
        if hasattr(agent, 'message_queue'):
            agent.message_queue = asyncio.Queue()

        # Update agent's loop reference so _emit_event targets the right loop
        if hasattr(agent, '_loop'):
            agent._loop = loop

        # Also patch the queue on any tool that holds a direct reference
        # (e.g. message_user tool stores its own message_queue ref).
        if hasattr(agent, 'tool_manager'):
            try:
                for tool in agent.tool_manager.get_tools():
                    if hasattr(tool, 'message_queue'):
                        tool.message_queue = agent.message_queue
            except Exception:
                pass

        # ── ApprovalTool: always-wire audit + policy context ──
        # Previously this whole block lived inside `if event_bus is not None:`,
        # which produced two real bugs:
        #   (1) cron-fired / auto-waked agents with no SSE consumer had no
        #       audit context wired — memory.approvals rows landed with
        #       NULL device_id, office_slug, agent_id, agent_name.
        #   (2) _ask_fallback was never set on the tool, so the tool kept
        #       its hard-coded "deny" default no matter what the agent
        #       definition said.
        # Audit context + policy must wire regardless of delivery channel.
        # event_bus wiring (the delivery channel itself) stays conditional
        # below — without an SSE subscriber, ApprovalTool falls back to the
        # legacy WebSocket-poll branch, which now also respects ask_fallback
        # (see approval_tool.py).
        _tools_list = []
        if hasattr(agent, 'tool_manager'):
            try:
                _tools_list = agent.tool_manager.get_tools()
            except Exception:
                pass
        elif hasattr(agent, '_tools'):
            _tools_list = agent._tools or []

        for _tool in _tools_list:
            if getattr(_tool, 'name', '') != 'request_approval':
                continue
            # Policy
            _fallback = getattr(agent, '_ask_fallback', 'deny')
            _tool._ask_fallback = _fallback
            # Audit context.  Three-tier fallback for agent_name because we
            # observed the audit row landing with NULL despite the agent
            # being well-known (Kavya 2026-06-10 06:45 incident — agent_id
            # 7b944a53 was correctly populated but agent_name was NULL).
            # Order: agent.agent_name → agent._agent_def["name"] → DB
            # lookup by agent_id.  Only the DB lookup can fail (network/
            # connection); guard it so a transient DB hiccup doesn't break
            # the wire path.
            _audit_device = getattr(agent, 'device_id', None)
            _audit_office = getattr(agent, 'office_slug', None) or None
            _audit_agent_id = getattr(agent, 'agent_definition_id', None)
            _audit_session = getattr(agent, 'session_id', None)
            _audit_agent_name = getattr(agent, 'agent_name', None) or (
                (getattr(agent, '_agent_def', None) or {}).get('name')
            )
            if not _audit_agent_name and _audit_agent_id:
                # Last-resort DB lookup.  AgentManager is on the agent
                # object as `agent_manager` (set in create_headless_agent).
                _mgr = getattr(agent, 'agent_manager', None)
                if _mgr is not None:
                    try:
                        import uuid as _uuid_mod
                        _def = _mgr.get_agent(_uuid_mod.UUID(str(_audit_agent_id)))
                        if _def:
                            _audit_agent_name = _def.get('name')
                    except Exception as _name_err:
                        logger.warning(
                            "Audit wiring: agent_name DB lookup failed for "
                            "agent_id=%s: %s", _audit_agent_id, _name_err,
                        )
            if not _audit_agent_name:
                logger.warning(
                    "Audit wiring: agent_name fallback chain exhausted "
                    "(agent_id=%s, has_agent_def=%s, has_agent_manager=%s) — "
                    "audit row will land with NULL agent_name",
                    _audit_agent_id,
                    getattr(agent, '_agent_def', None) is not None,
                    getattr(agent, 'agent_manager', None) is not None,
                )
            _tool._device_id = _audit_device
            _tool._office_slug = _audit_office
            _tool._agent_id = str(_audit_agent_id) if _audit_agent_id else None
            _tool._agent_name = _audit_agent_name
            _tool._session_id = str(_audit_session) if _audit_session else None
            logger.info(
                "Wired ApprovalTool audit+policy (askFallback=%s, device=%s, office=%s, agent=%s)",
                _fallback, _audit_device or "none", _audit_office or "none",
                _audit_agent_name or "none",
            )
            break

        # ── Event bus wiring — only when an SSE consumer is connected ──
        if event_bus is not None:
            _wired_approval_bus = False
            _wired_sessions_send = False
            for _tool in _tools_list:
                _tname = getattr(_tool, 'name', '')
                if _tname == 'request_approval' and not _wired_approval_bus:
                    _tool._event_bus = event_bus
                    logger.info("Wired RunEventBus onto ApprovalTool (SSE delivery)")
                    _wired_approval_bus = True
                elif _tname == 'sessions_send' and not _wired_sessions_send:
                    # P6.d Option B — lets sessions_send emit a synthetic
                    # INTER_AGENT_MESSAGE onto the parent's bus when a
                    # sub-agent replies. office_chat.py's P6.c handler
                    # renders it as an operator-only bubble.
                    _tool._event_bus = event_bus
                    logger.info("Wired RunEventBus onto SessionsSendTool (P6.d)")
                    _wired_sessions_send = True
                if _wired_approval_bus and _wired_sessions_send:
                    break

        # Start message processor (drains queue → DB persistence)
        # With websocket=None, it just persists events but doesn't send.
        # If event_bus is provided, events are forwarded via RunEventBus.
        msg_task = loop.create_task(_process_messages_headless(agent, event_bus=event_bus))

        # Run agent.run_agent() in executor (it's blocking)
        async def _run():
            return await loop.run_in_executor(
                None, agent.run_agent, instruction, None, False
            )

        result_text = loop.run_until_complete(
            asyncio.wait_for(_run(), timeout=timeout_seconds)
        ) or ""

        # Brief drain for any remaining queued messages
        loop.run_until_complete(asyncio.sleep(0.3))

        # Log token usage if available
        _usage = getattr(agent, '_usage', None)
        if _usage and hasattr(_usage, 'summary'):
            _usage_data = _usage.summary()
            if _usage_data.get("total", 0) > 0:
                logger.info(
                    "%s Token usage: in=%d out=%d cache_r=%d cache_w=%d total=%d api_calls=%d%s",
                    _tag,
                    _usage_data.get("input", 0), _usage_data.get("output", 0),
                    _usage_data.get("cache_read", 0), _usage_data.get("cache_write", 0),
                    _usage_data.get("total", 0), _usage_data.get("api_calls", 0),
                    f" latency={_usage_data['latency']}" if "latency" in _usage_data else "",
                )

        # ── Auto-create episodic memory with embedding ──
        # Store a summary of this turn as an episodic memory so future
        # memory_search calls can find it via vector similarity.
        _mm = getattr(agent, '_memory_manager', None)
        _ep = getattr(agent, '_embedding_provider', None)
        _sid = getattr(agent, '_session_uuid', None)
        if _mm and _sid and result_text and len(result_text.strip()) > 50:
            try:
                # Build a concise episode content from instruction + response
                _instr_preview = instruction[:300].strip()
                _reply_preview = result_text[:500].strip()
                _episode_content = (
                    f"Task: {_instr_preview}\n"
                    f"Response: {_reply_preview}"
                )

                # Generate embedding if provider is available
                _embedding = None
                if _ep:
                    try:
                        _embedding = _ep.embed(_episode_content)
                    except Exception as _embed_err:
                        logger.warning("%s Episodic embedding failed: %s", _tag, _embed_err)

                # Persist to DB
                from datetime import datetime as _ep_dt
                _mm.add_episode(
                    session_id=_sid,
                    content=_episode_content,
                    embedding=_embedding,
                    metadata={
                        "agent_name": agent_name,
                        "instruction_len": len(instruction),
                        "response_len": len(result_text),
                        "timestamp": _ep_dt.utcnow().isoformat(),
                        "has_embedding": _embedding is not None,
                    },
                )
                logger.info(
                    "%s Episodic memory stored (%d chars, embedding=%s)",
                    _tag, len(_episode_content), "yes" if _embedding else "no",
                )
            except Exception as _ep_err:
                logger.warning("%s Episodic memory creation failed: %s", _tag, _ep_err)

        # Success path cleanup moved into the finally block so it runs in
        # exception paths too.  (Pi-killed-externally was the original
        # reproducer — finally now catches what the success branch missed.)

    except asyncio.TimeoutError:
        result_text = f"Headless agent turn timed out after {timeout_seconds}s"
        logger.warning(result_text)
        # Kill the Pi process immediately to stop zombie bridge calls
        _pi = getattr(agent, 'pi_session', None)
        if _pi:
            try:
                _pi._write_command({"type": "abort"})
            except Exception:
                pass
            import time as _time_mod
            _time_mod.sleep(0.5)
            if _pi.is_alive():
                logger.warning("Killing zombie Pi process after headless turn timeout")
                try:
                    _pi._process.kill()
                except Exception:
                    pass
    except Exception as e:
        result_text = f"Headless agent turn failed: {e}"
        logger.error(result_text)
        logger.debug(traceback.format_exc())
    finally:
        # Cancel the message-pump task on every exit path before closing the
        # loop.  Order matters:
        #   1. Cancel the task — schedules CancelledError into _process_messages_headless
        #   2. Await it so the cancel propagates and the awaiting q.get()
        #      cleans up its internal getter future.
        #   3. Drain pending callbacks (asyncio.sleep(0)) — gives Queue.get's
        #      `getter.cancel()` call_soon a chance to land BEFORE the loop
        #      is closed.  Without this drain, the cancel callback fires
        #      after loop.close() and raises "Event loop is closed".
        #   4. Then close.
        if msg_task is not None and not msg_task.done():
            msg_task.cancel()
            try:
                loop.run_until_complete(msg_task)
            except (asyncio.CancelledError, Exception):
                pass
            try:
                loop.run_until_complete(asyncio.sleep(0))
            except Exception:
                pass
        try:
            loop.close()
        except Exception:
            pass
        # Gap #10: Restore the old queue and loop references.  The next call
        # to run_agent_step will swap them out again with fresh ones.
        if old_queue is not None and hasattr(agent, 'message_queue'):
            agent.message_queue = old_queue
        if old_loop is not None and hasattr(agent, '_loop'):
            agent._loop = old_loop

    return str(result_text)


# Backward-compat alias — scheduled_task_daemon.py, banking_core_tools.py etc.
run_headless_turn = run_agent_step


# NOTE: run_headless_loop was DELETED (OpenClaw refactor).
# The persistent polling loop with idle timers and grace periods
# is replaced by direct run_agent_step() calls from sessions_send.
# See: sessions_send_tool.py _action_send().





# ═══════════════════════════════════════════════════════════════════════
# Auto-wake helper — used by sessions_send when target is not active
# ═══════════════════════════════════════════════════════════════════════

def find_agent_id_by_name(
    agent_manager: "AgentManager",
    agent_name: str,
) -> Optional[uuid.UUID]:
    """Look up an agent ID by name from the database.

    Used by sessions_send auto-wake: when the target agent isn't in
    session_to_agent, we check the DB for a matching agent definition
    and spawn it headlessly.

    Args:
        agent_manager: The AgentManager instance.
        agent_name: Name to search for (case-insensitive partial match).

    Returns:
        Agent UUID if found, None otherwise.
    """
    try:
        # List all agents and find by name
        agents = agent_manager.list_agents()
        name_lower = agent_name.lower()
        # Also compare without spaces for @mention tokens (e.g. "ResearchAnalyst" → "Research Analyst")
        name_nospace = name_lower.replace(" ", "")
        for a in agents:
            a_name = a.get("name", "").lower()
            a_name_nospace = a_name.replace(" ", "")
            if (name_lower in a_name or a_name in name_lower
                    or name_nospace == a_name_nospace):
                return uuid.UUID(a["id"])
    except Exception as e:
        logger.warning("Failed to look up agent by name '%s': %s", agent_name, e)
    return None
