"""PiNativeAgent — OpenClaw-style agent where Pi IS the runtime.

Instead of ii-agent's LLM calling tools in a Python loop (AnthropicFC),
Pi runs the entire agent loop: LLM calls, tool use (Read/Write/Edit/Bash),
AND banking API access (via a CLI bridge script).

Architecture:
    ws_server.py
        → PiNativeAgent.run_agent(instruction)
            → PiSession.send_prompt(instruction)
                → Pi subprocess (--mode rpc)
                    → Pi's LLM makes all decisions
                    → Pi calls Read/Write/Edit/Bash/Grep/Find directly
                    → Pi calls `python _banking_bridge.py <cmd>` for banking
                → Returns structured events
            → Events translated to RealtimeEvent for frontend

This mirrors OpenClaw's pattern where Pi is the coding engine with
direct tool access, but adapted for ii-agent's Python WebSocket server.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import queue as thread_queue
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from fastapi import WebSocket

from src.ii_agent.agents.base import BaseAgent
from src.ii_agent.core.event import EventType, RealtimeEvent
from src.ii_agent.db.manager import DatabaseManager
from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput
from src.ii_agent.tools.pi.pi_session import PiSession, PiPromptResult
from src.ii_agent.utils.workspace_manager import WorkspaceManager
from src.ii_agent.agents.loop_detector import LoopDetector

if TYPE_CHECKING:
    from src.ii_agent.db.pg_manager import AgentManager

logger = logging.getLogger(__name__)


# Cap PLAN.md injection size (bytes) to avoid blowing up per-turn context.
_PLAN_MAX_BYTES = 16 * 1024


def _read_plan_section(workspace_root: Path) -> Optional[str]:
    """Read ``PLAN.md`` from the workspace root and render it as a prompt section.

    Returns a formatted ``## Current Plan`` block, or ``None`` if the file is
    missing, empty/whitespace, or unreadable. Truncates to ``_PLAN_MAX_BYTES``
    with a notice appended.
    """
    try:
        plan_path = Path(workspace_root) / "PLAN.md"
        if not plan_path.exists():
            return None
        raw = plan_path.read_bytes()
        if not raw.strip():
            return None
        total_bytes = len(raw)
        truncated = False
        if total_bytes > _PLAN_MAX_BYTES:
            raw = raw[:_PLAN_MAX_BYTES]
            truncated = True
        content = raw.decode("utf-8", errors="replace")
        if not content.strip():
            return None
        body = content
        if truncated:
            body += f"\n\n_(PLAN.md truncated — full file is {total_bytes} bytes)_"
        return (
            "## Current Plan\n\n"
            "_From `PLAN.md` — update this file as you complete steps._\n\n"
            f"{body}"
        )
    except Exception as e:  # noqa: BLE001 — graceful skip on any read error
        logger.debug("Skipping PLAN.md injection: %s", e)
        return None


# ── Banking bridge script template ────────────────────────────────────
# This script is written to the workspace so Pi can call it via Bash.
# It makes HTTP calls to the banking MCP server using JSON-RPC.

BANKING_BRIDGE_SCRIPT = '''\
#!/usr/bin/env python3
"""Banking API bridge — allows Pi to call the banking MCP server.

Usage:
    python _banking_bridge.py list                              # List available APIs
    python _banking_bridge.py schema <api_name>                 # Get API schema
    python _banking_bridge.py invoke <api_name> '<json_params>' # Invoke an API

Environment:
    BANKING_MCP_URL  — MCP server URL (default: http://localhost:8082)
    BANKING_API_KEY  — API key (default: test-api-key-123)
    BANKING_OAUTH_TOKEN — OAuth Bearer token (if MCP server requires auth)
"""

import json
import os
import sys
import urllib.request
import urllib.error
import urllib.parse

MCP_URL = __MCP_URL__
API_KEY = __API_KEY__
OAUTH_TOKEN = __OAUTH_TOKEN__
REQUEST_ID = 0


def _get_oauth_token():
    """Get a fresh OAuth token if possible, otherwise use the baked-in one."""
    # 1. Check environment override (token may be refreshed externally)
    env_token = os.environ.get("BANKING_OAUTH_TOKEN", "")
    if env_token:
        return env_token
    # 2. Try Keycloak refresh if configured
    refresh_token = os.environ.get("OAUTH_REFRESH_TOKEN", "")
    if refresh_token:
        try:
            keycloak_url = os.environ.get("KEYCLOAK_URL", "http://localhost:8080")
            realm = os.environ.get("KEYCLOAK_REALM", "banking-mcp")
            client_id = os.environ.get("OAUTH_CLIENT_ID", "banking-mcp-client-template")
            token_url = f"{keycloak_url}/realms/{realm}/protocol/openid-connect/token"
            body = urllib.parse.urlencode({
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": client_id,
            }).encode()
            req = urllib.request.Request(token_url, data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode())
                return data.get("access_token", "")
        except Exception:
            pass
    # 3. Fallback to baked-in token
    return OAUTH_TOKEN


def mcp_call(method: str, params: dict = None) -> dict:
    """Make a JSON-RPC call to the MCP server."""
    global REQUEST_ID
    REQUEST_ID += 1
    payload = {
        "jsonrpc": "2.0",
        "id": REQUEST_ID,
        "method": method,
        "params": params or {},
    }
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "X-API-Key": API_KEY,
    }
    token = _get_oauth_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        MCP_URL,
        data=data,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            if "error" in body:
                return {"error": body["error"]}
            return body.get("result", body)
    except urllib.error.HTTPError as e:
        return {"error": f"HTTP {e.code}: {e.read().decode()[:500]}"}
    except Exception as e:
        return {"error": str(e)}


def cmd_list():
    """List available banking API tools."""
    result = mcp_call("tools/list")
    if "error" in result:
        print(json.dumps(result, indent=2))
        return
    tools = result.get("tools", [])
    for tool in tools:
        print(f"  {tool['name']}: {tool.get('description', '')[:100]}")
    print(f"\\nTotal: {len(tools)} tools available")


def cmd_schema(api_name: str):
    """Get schema for a specific API."""
    result = mcp_call("tools/call", {
        "name": "get_api_endpoint_schema",
        "arguments": {"api_name": api_name},
    })
    if isinstance(result, dict) and "content" in result:
        for item in result["content"]:
            if item.get("type") == "text":
                print(item["text"])
                return
    print(json.dumps(result, indent=2))


def cmd_invoke(api_name: str, params_json: str = "{}"):
    """Invoke a banking API endpoint."""
    try:
        params = json.loads(params_json)
    except json.JSONDecodeError as e:
        print(f"Invalid JSON parameters: {e}")
        sys.exit(1)

    result = mcp_call("tools/call", {
        "name": "invoke_api_endpoint",
        "arguments": {"api_name": api_name, "parameters": params},
    })
    if isinstance(result, dict) and "content" in result:
        for item in result["content"]:
            if item.get("type") == "text":
                print(item["text"])
                return
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    cmd = sys.argv[1].lower()
    if cmd == "list":
        cmd_list()
    elif cmd == "schema" and len(sys.argv) >= 3:
        cmd_schema(sys.argv[2])
    elif cmd == "invoke" and len(sys.argv) >= 3:
        params = sys.argv[3] if len(sys.argv) >= 4 else "{}"
        cmd_invoke(sys.argv[2], params)
    else:
        print(__doc__)
        sys.exit(1)
'''


# ── Banking instructions injected into Pi's system prompt ─────────────

BANKING_BRIDGE_INSTRUCTIONS = """
## Banking API Access

You have access to a banking core system (TCS BaNCS) via a bridge script.
Use the Bash tool to call the banking bridge:

```bash
# List all available banking API endpoints
python _banking_bridge.py list

# Get the request/response schema for a specific API
python _banking_bridge.py schema <api_name>

# Invoke an API with JSON parameters
python _banking_bridge.py invoke <api_name> '{"param1": "value1"}'
```

Always use `list` first to discover available APIs, then `schema` to understand
the request format before calling `invoke`.
"""

INTER_AGENT_BRIDGE_INSTRUCTIONS = """
## Inter-Agent Communication (sessions_send)

You can communicate with other specialist agents using the sessions_send bridge.
Use the Bash tool to call it:

```bash
# List all active/available agents
curl -s -X POST http://localhost:{port}/api/internal/tool-execute \\
  -H "Content-Type: application/json" \\
  -d '{{"tool_name": "sessions_send", "input": {{"action": "list"}}, "agent_id": "{agent_id}", "session_id": "{session_id}"}}'

# Send a message to another agent and wait for reply (synchronous, 60s timeout)
curl -s -X POST http://localhost:{port}/api/internal/tool-execute \\
  -H "Content-Type: application/json" \\
  -d '{{"tool_name": "sessions_send", "input": {{"action": "send", "agent_name": "<AgentName>", "message": "<your task description>", "timeout_seconds": 60}}, "agent_id": "{agent_id}", "session_id": "{session_id}"}}'
```

IMPORTANT RULES:
- Always use action="send" with agent_name (the exact agent name) and message (task description)
- Set timeout_seconds=60 to wait for the reply synchronously
- The target agent will auto-wake if it's not currently running
- Parse the JSON response: {{"status": "ok", "reply": "...", "agent_name": "..."}}
- If status is "timeout", the agent is still processing — try again with a longer timeout
- NEVER answer questions that should be delegated to specialists — always route via sessions_send
"""


class PiNativeAgent(BaseAgent):
    """Agent where Pi IS the runtime — OpenClaw-style.

    Instead of ii-agent's Python LLM loop, Pi's subprocess handles:
    - All LLM calls (via its own model configuration)
    - File operations (Read/Write/Edit via built-in tools)
    - Code execution (Bash tool)
    - Banking API access (via _banking_bridge.py CLI script)

    This class is a drop-in replacement for AnthropicFC when
    ``tool_config.pi_coding`` is True.
    """

    name = "pi_native_agent"
    description = "Pi-native agent — autonomous coding + banking via Pi runtime"
    _supports_step_sessions = True  # Flag for ping-pong loop in sessions_send
    input_schema = {
        "type": "object",
        "properties": {
            "instruction": {
                "type": "string",
                "description": "The instruction to the agent.",
            },
        },
        "required": ["instruction"],
    }

    def __init__(
        self,
        system_prompt: str,
        workspace_manager: WorkspaceManager,
        message_queue: asyncio.Queue,
        logger_for_agent_logs: logging.Logger,
        pi_session: PiSession,
        mcp_config: Optional[Dict[str, str]] = None,
        websocket: Optional[WebSocket] = None,
        session_id: Optional[uuid.UUID] = None,
        max_turns: int = 25,
    ):
        super().__init__()
        self.system_prompt = system_prompt
        self.workspace_manager = workspace_manager
        self.message_queue = message_queue
        self.logger_for_agent_logs = logger_for_agent_logs
        self.pi_session = pi_session
        self.mcp_config = mcp_config or {}
        self.websocket = websocket
        self.session_id = session_id
        self.max_turns = max_turns

        self.interrupted = False
        self.db_manager = DatabaseManager()

        # Transient per-turn system prompt injection (OpenClaw extraSystemPrompt pattern).
        self._extra_system_hint: Optional[str] = None

        # ── Async sub-agent completion injection (OpenClaw auto-announce) ──
        # Same pattern as AnthropicFC: background threads push completions
        # here; after each Pi prompt, we check for completions and re-prompt.
        self._pending_injections: thread_queue.Queue = thread_queue.Queue()

        # ── Reply-back queues (OpenClaw synchronous reply) ──
        # When an inter-agent message has expects_reply=True, the sender's
        # reply_queue is stored here so we can push Pi's response back.
        self._reply_queues: List[tuple] = []

        # ── Loop detection (OpenClaw-style guardrails) ──
        # For PiNativeAgent, we detect loops at the Pi prompt-response level:
        # if Pi keeps producing similar results across consecutive re-prompts,
        # we detect and abort. Individual tool-level detection happens inside Pi.
        self._loop_detector = LoopDetector(
            generic_repeat_threshold=3,
            poll_threshold=3,
            ping_pong_threshold=2,
        )

        # PostgreSQL persistence flags — set by ws_server.py
        self._use_pg_events: bool = False
        self._pg_agent_manager: Optional["AgentManager"] = None
        self._pg_session_id: Optional[str] = None

        # Placeholders set by ws_server.py after construction
        self.agent_definition_id: Optional[str] = None
        self.agent_manager: Optional["AgentManager"] = None
        self.agent_session_id: Optional[str] = None
        self.memory_manager = None
        self.mcp_wrapper = None
        self.tool_manager = _DummyToolManager()  # Pi manages its own tools

        # Conversation history for Pi (list of prompt/response pairs)
        self._conversation: List[Dict[str, str]] = []

        # Track tool_use_id → mapped_name for matching results to calls
        self._tool_call_names: Dict[str, str] = {}
        # Track tool_use_ids that already had results emitted (dedup)
        self._emitted_results: set = set()

        # Write the banking bridge if MCP is configured
        self._bridge_written = False

        # Event loop reference — needed for thread-safe queue puts from
        # Pi's _stdout_reader background thread.
        # Capture now: __init__ runs inside the async WebSocket handler.
        # (ws_server uses its own process_agent_messages() instead of
        # start_message_processing(), so we can't rely on that method.)
        try:
            self._loop: Optional[asyncio.AbstractEventLoop] = asyncio.get_running_loop()
        except RuntimeError:
            self._loop = None

        # Wire real-time event streaming from Pi → frontend
        self.pi_session.on_event = self._on_pi_event

        # ── Token usage tracking (OpenClaw UsageAccumulator parity) ──
        from src.ii_agent.core.usage import UsageAccumulator
        self._usage = UsageAccumulator()
        # Legacy compat
        self._total_input_tokens = 0
        self._total_output_tokens = 0
        self._prompt_count = 0
        _CONTEXT_WARNING_THRESHOLD = 150_000  # tokens

    # ── Lifecycle (matching AnthropicFC interface) ─────────────────

    def start_message_processing(self):
        """Start processing the message queue (same as AnthropicFC)."""
        # Capture the running event loop — needed for thread-safe queue puts
        # from Pi's _stdout_reader background thread.
        self._loop = asyncio.get_running_loop()
        return asyncio.create_task(self._process_messages())

    def cancel(self):
        """Cancel the agent execution."""
        self.interrupted = True
        self.logger_for_agent_logs.info("PiNativeAgent cancellation requested")

    def clear(self):
        """Clear conversation history."""
        self._conversation.clear()
        self.interrupted = False

    # ── Agent Step (OpenClaw runAgentStep equivalent) ────────────

    def run_step(self, message: str, extra_system_prompt: str = "",
                 step_session: Optional[Any] = None,
                 exclude_tools: Optional[set] = None) -> str:
        """Run a single agent step with optional extraSystemPrompt.

        This is the ii-agent equivalent of OpenClaw's runAgentStep().
        Used by the ping-pong loop in sessions_send to alternate between
        requester and target agents.

        Unlike run_agent(), this:
        - Does NOT rebuild the full prompt (no _build_pi_prompt)
        - Does NOT drain injections or run the follow-up loop
        - Passes extraSystemPrompt directly to Pi's system prompt
        - Returns the response text (not the full result object)

        Args:
            message: The prompt text.
            extra_system_prompt: Additional system context for this step.
            step_session: Optional separate PiSession (from create_step_session).
                If provided, uses this independent session instead of the agent's
                main PiSession. This avoids queue conflicts and sequential deadlock
                when the main session has an in-flight prompt.
            exclude_tools: Optional set of tool names to exclude from the step
                session's enabled_tools list. Only used when step_session is
                provided (not when falling back to main session). Passed through
                to create_step_session() when step_session is None and the caller
                wants tool filtering.

        Callable from any thread (ThreadPoolExecutor safe).
        """
        if self.interrupted:
            return "REPLY_SKIP"

        session = step_session or self.pi_session

        self.logger_for_agent_logs.info(
            "PiNativeAgent.run_step: %s (extra_sys=%d chars, step_session=%s)",
            message[:100], len(extra_system_prompt),
            "YES" if step_session else "main",
        )

        try:
            result = session.send_prompt(
                message,
                extra_system_prompt=extra_system_prompt,
            )
        except RuntimeError as e:
            self.logger_for_agent_logs.error("Pi run_step failed: %s", e)
            return f"Error: {e}"

        response = result.output_text or result.summary() or ""

        # Flush reply queues (if any senders are waiting)
        self._flush_reply_queues(response)

        return response

    def create_step_session(self, exclude_tools: Optional[set] = None) -> Any:
        """Create an independent PiSession for a single ping-pong step.

        Returns a fresh PiSession with the same config as the agent's
        main session but a SEPARATE subprocess. This eliminates both
        queue conflicts and sequential deadlock because the new subprocess
        is fully independent — its own stdin/stdout, its own event queues.

        This mirrors OpenClaw's pattern where runAgentStep() creates a
        new agent RUN with a unique runId.

        The caller MUST call stop() on the returned session when done.

        Args:
            exclude_tools: Optional set of tool names to remove from the
                step session's enabled_tools list. Used to prevent nested
                blocking calls (e.g. sessions_send) during ping-pong turns.

        Cost: ~100ms subprocess spawn + ~42ms createAgentSession = ~142ms.
        Negligible vs 10-60s LLM execution time.
        """
        from src.ii_agent.tools.pi.pi_session import PiSession

        main = self.pi_session

        # Filter out excluded tools from the step session's enabled_tools
        _step_tools = getattr(main, 'enabled_tools', None)
        if _step_tools and exclude_tools:
            _step_tools = [t for t in _step_tools if t not in exclude_tools]

        step = PiSession(
            model=main.model,
            workspace_dir=main.workspace_dir,
            timeout=120,  # Shorter timeout for step sessions
            thinking_level=main.thinking_level,
            api_key=main.api_key,
            on_event=main.on_event,  # Forward events to frontend (same as parent)
            use_embedded=getattr(main, 'use_embedded', True),
            backend_url=getattr(main, 'backend_url', 'http://localhost:9001'),
            agent_id=getattr(main, 'agent_id', None),
            session_id=getattr(main, 'session_id', None),
            skill_catalog=getattr(main, 'skill_catalog', None),
            enabled_tools=_step_tools,
            system_prompt=getattr(main, 'system_prompt', None),
        )

        self.logger_for_agent_logs.info(
            "Created step session (model=%s, timeout=120s, tools=%s%s)",
            main.model,
            _step_tools if _step_tools else 'all',
            f", excluded={exclude_tools}" if exclude_tools else "",
        )

        return step

    # ── Main agent loop ───────────────────────────────────────────

    def run_agent(
        self,
        instruction: str,
        files: list[str] | None = None,
        resume: bool = False,
        orientation_instruction: str | None = None,
    ) -> str:
        """Run the agent — delegates everything to Pi.

        This is called by ws_server.py via anyio.to_thread.run_sync().
        It's synchronous (blocking) — Pi handles the async LLM loop.

        After each Pi prompt completes, we check for pending sub-agent
        completions and re-prompt Pi with them (OpenClaw auto-announce
        equivalent for PiNativeAgent).
        """
        if not resume:
            self._conversation.clear()
            self.interrupted = False

        # Reset per-turn tracking
        self._tool_call_names.clear()
        self._emitted_results.clear()
        self._loop_detector.reset()

        # Banking bridge no longer needed — MCP tools are wired directly
        # through assemble_tools_from_config(mcp_wrapper=...) in headless_factory
        # self._ensure_banking_bridge()

        # Build the full prompt for Pi
        full_prompt = self._build_pi_prompt(instruction, files)

        self.logger_for_agent_logs.info(
            "PiNativeAgent delegating to Pi: %s", instruction[:200]
        )

        # Emit processing event
        self._emit_event(EventType.PROCESSING, {
            "message": "Pi is processing your request...",
        })

        if self.interrupted:
            self._emit_event(EventType.AGENT_RESPONSE, {
                "text": "Agent interrupted by user.",
            })
            return "Agent interrupted by user."

        try:
            # Pass extraSystemPrompt if set by run_agent_async (OpenClaw pattern)
            _extra_sys = getattr(self, '_extra_system_prompt', None) or ""
            if _extra_sys:
                self._extra_system_prompt = None  # Clear after use — one-shot per turn

            # Events are streamed in real-time via _on_pi_event callback
            result = self.pi_session.send_prompt(full_prompt, extra_system_prompt=_extra_sys)
        except RuntimeError as e:
            error_msg = f"Pi execution failed: {e}"
            self.logger_for_agent_logs.error(error_msg)
            self._emit_event(EventType.ERROR, {"message": error_msg})
            return error_msg

        # Store in conversation history
        self._conversation.append({
            "role": "user",
            "content": instruction,
        })
        self._conversation.append({
            "role": "assistant",
            "content": result.output_text or result.summary(),
        })

        # Build response text
        response = self._build_response_text(result)

        # ── Reply-back: push response to waiting senders ──
        self._flush_reply_queues(response)

        # ── Post-prompt injection loop (sub-agents, cron, inter-agent msgs) ──
        # After Pi finishes, check for pending injections (sub-agent
        # completions, cron firings, inter-agent messages). If any arrived
        # while Pi was working, re-prompt Pi with them. This gives
        # PiNativeAgent the same injection support as AnthropicFC.
        max_completion_rounds = 5  # Safety limit
        for _round in range(max_completion_rounds):
            if self.interrupted:
                break

            # Drain any injections that arrived
            completions = self._drain_pending_injections()
            if not completions:
                # No injections — check if children are still running
                if self._has_active_subagents():
                    self.logger_for_agent_logs.info(
                        "PiNativeAgent: sub-agents still running, waiting..."
                    )
                    self._emit_event(EventType.PROCESSING, {
                        "message": "Waiting for sub-agents to complete...",
                    })
                    # Wait for a completion (up to 120s)
                    try:
                        completion = self._pending_injections.get(timeout=120.0)
                        completions = [completion]
                        # Drain any others that arrived simultaneously
                        completions.extend(self._drain_pending_injections())
                    except thread_queue.Empty:
                        self.logger_for_agent_logs.warning(
                            "Timeout waiting for sub-agent completions"
                        )
                        break
                else:
                    break  # No active children, no injections — done

            # Build a follow-up prompt with the injection results
            followup = self._build_completion_followup(completions)
            self.logger_for_agent_logs.info(
                "PiNativeAgent re-prompting Pi with %d injections "
                "(sub-agents/cron/inter-agent)",
                len(completions),
            )

            # Reset per-turn tracking for the follow-up
            self._tool_call_names.clear()
            self._emitted_results.clear()

            try:
                result = self.pi_session.send_prompt(followup)
            except RuntimeError as e:
                self.logger_for_agent_logs.error(
                    "Pi follow-up failed: %s", e
                )
                break

            # Update conversation and response
            self._conversation.append({"role": "user", "content": followup})
            self._conversation.append({
                "role": "assistant",
                "content": result.output_text or result.summary(),
            })
            response = self._build_response_text(result)

            # ── Reply-back: push re-prompt response to waiting senders ──
            self._flush_reply_queues(response)

            # ── Loop detection at Pi prompt-response level ──
            # Record this re-prompt cycle as a "tool call" for loop detection
            self._loop_detector.record_call("pi_prompt", {"followup": followup[:500]})
            self._loop_detector.record_result(response[:5000] if response else "")
            loop_result = self._loop_detector.check()
            if loop_result.detected:
                self.logger_for_agent_logs.warning(
                    "Pi loop detected (%s): %s",
                    loop_result.detector, loop_result.message,
                )
                if self._loop_detector.consecutive_warnings >= 2:
                    self.logger_for_agent_logs.error(
                        "Pi loop detector: persistent loop — aborting re-prompt cycle"
                    )
                    response += (
                        "\n\n[Loop detected: Pi is producing repetitive results. "
                        "Stopping to avoid burning tokens.]"
                    )
                    break

        # Emit final response
        if result.tool_calls and result.output_text:
            segments = result.output_text.split("\n\n")
            final_text = segments[-1].strip() if segments else response
            self._emit_event(EventType.AGENT_RESPONSE, {"text": final_text})
        else:
            self._emit_event(EventType.AGENT_RESPONSE, {"text": response})

        self._prompt_count += 1
        _usage_summary = self._usage.summary()
        self.logger_for_agent_logs.info(
            "PiNativeAgent completed: success=%s, files=%d, tools=%d, "
            "tokens_in=%d, tokens_out=%d, cache_read=%d, cache_write=%d, "
            "api_calls=%d, prompts=%d%s%s",
            result.success, len(result.files_modified), len(result.tool_calls),
            _usage_summary.get("input", 0), _usage_summary.get("output", 0),
            _usage_summary.get("cache_read", 0), _usage_summary.get("cache_write", 0),
            _usage_summary.get("api_calls", 0),
            self._prompt_count,
            f", latency={_usage_summary['latency']}" if "latency" in _usage_summary else "",
            f", error={result.error[:200]}" if result.error else "",
        )

        return response

    # ── Reply-back helper (OpenClaw synchronous reply) ──────────────

    def _flush_reply_queues(self, response_text: str) -> None:
        """Push the agent's response to any waiting sender reply queues.

        Called after each Pi prompt/re-prompt completes. If inter-agent
        messages with expects_reply=True were drained, their reply queues
        are stored in self._reply_queues. This pushes the response and
        clears the list.
        """
        if not self._reply_queues or not response_text:
            return

        for rq, sender_sid in self._reply_queues:
            try:
                rq.put_nowait(response_text)
                self.logger_for_agent_logs.info(
                    "Pushed reply (%d chars) to sender %s",
                    len(response_text), sender_sid[:8] if len(sender_sid) > 8 else sender_sid,
                )
            except Exception as e:
                self.logger_for_agent_logs.warning(
                    "Failed to push reply to sender %s: %s",
                    sender_sid[:8] if len(sender_sid) > 8 else sender_sid, e,
                )
        # Record last_reply_at for session persistence (headless reuse)
        if self.session_id is not None:
            try:
                from src.ii_agent.agents.session_registry import record_last_reply
                record_last_reply(self.session_id)
            except Exception:
                pass  # Non-critical — don't break reply flow
        self._reply_queues.clear()

    # ── Sub-agent injection helpers (matching AnthropicFC pattern) ────

    def _drain_pending_injections(self) -> List[dict]:
        """Drain all pending injections from the queue.

        Handles five types of injections (same as AnthropicFC):
        - Inter-agent messages (sessions_send)
        - Cron task firings (scheduled tasks)
        - Canvas eval results (a2ui_eval_result)
        - Canvas snapshots (a2ui_snapshot_response)
        - Sub-agent completions (auto-announce)

        Returns a list of dicts (may be empty).
        """
        completions = []
        while True:
            try:
                completion = self._pending_injections.get_nowait()
                completions.append(completion)

                # Capture reply queues from inter-agent messages
                if completion.get("inter_agent_message"):
                    expects_reply = completion.get("expects_reply", False)
                    reply_queue = completion.get("_reply_queue")
                    if expects_reply and reply_queue is not None:
                        sender_sid = completion.get("sender_session_id", "?")
                        self._reply_queues.append((reply_queue, sender_sid))

                # Emit appropriate event to frontend based on type
                if completion.get("inter_agent_message"):
                    self._emit_event(EventType.INTER_AGENT_MESSAGE, completion)
                elif "cron_task" in completion:
                    self._emit_event(EventType.CRON_TASK_FIRED, completion)
                elif completion.get("canvas_eval_result"):
                    pass  # Already handled client-side; just include in completions
                elif completion.get("canvas_snapshot"):
                    pass  # Already handled client-side; just include in completions
                else:
                    self._emit_event(EventType.SUBAGENT_COMPLETED, completion)
            except thread_queue.Empty:
                break
        return completions

    def _has_active_subagents(self) -> bool:
        """Check if there are any running sub-agents for this session."""
        try:
            from src.ii_agent.agents.subagent import SubagentRegistry
            registry = SubagentRegistry.get_instance()
            session_id_str = str(self.session_id) if self.session_id else ""
            return registry.get_active_count(session_id_str) > 0
        except Exception:
            return False

    # ── Context compaction constants (OpenClaw-aligned) ──────────
    _MAX_MSG_CHARS = 2000       # Per individual injection message
    _MAX_TOTAL_INJECTION = 8000  # Total injection prompt size

    def _build_completion_followup(self, completions: List[dict]) -> str:
        """Build a follow-up prompt for Pi containing injected events.

        Handles five injection types:
        - Inter-agent messages (sessions_send)
        - Cron task firings (scheduled tasks)
        - Canvas eval results
        - Canvas snapshot responses
        - Sub-agent completions (auto-announce)

        OpenClaw equivalent: auto-announce formats child results as user
        messages for the parent session.

        Context compaction: individual messages capped at _MAX_MSG_CHARS,
        total prompt capped at _MAX_TOTAL_INJECTION to prevent context bloat
        across multiple ping-pong turns.
        """
        parts = ["## Notifications\n"]

        has_inter_agent = any(c.get("inter_agent_message") for c in completions)
        has_cron = any("cron_task" in c for c in completions)
        has_canvas_eval = any(c.get("canvas_eval_result") for c in completions)
        has_canvas_snap = any(c.get("canvas_snapshot") for c in completions)
        has_subagent = any("subagent_id" in c for c in completions)

        if has_inter_agent:
            parts.append("### Inter-Agent Messages\n")
            for comp in completions:
                if not comp.get("inter_agent_message"):
                    continue
                sender = comp.get("sender_label", "Unknown Agent")
                sender_sid = comp.get("sender_session_id", "?")[:8]
                msg = comp.get("message", "")
                # Context compaction: truncate long messages
                if len(msg) > self._MAX_MSG_CHARS:
                    msg = msg[:self._MAX_MSG_CHARS] + f"\n[...truncated from {len(msg)} chars]"
                reply_tag = ""
                if comp.get("expects_reply"):
                    reply_tag = " [REPLY REQUESTED]"
                parts.append(
                    f"**From {sender} (session {sender_sid}){reply_tag}:**\n\n{msg}\n"
                )

        if has_cron:
            parts.append("### Scheduled Task Firings\n")
            for comp in completions:
                if "cron_task" not in comp:
                    continue
                cron_name = comp.get("cron_job_name", "unnamed")
                cron_task = comp.get("cron_task", "")
                parts.append(
                    f"**Scheduled Task '{cron_name}' fired.**\n\n"
                    f"Task instruction: {cron_task}\n\n"
                    f"Please execute this scheduled task now.\n"
                )

        if has_canvas_eval:
            parts.append("### Canvas Eval Results\n")
            for comp in completions:
                if not comp.get("canvas_eval_result"):
                    continue
                eval_id = comp.get("eval_id", "?")
                surface_id = comp.get("surface_id", "")
                result = comp.get("result", "")
                parts.append(
                    f"**Eval result (surface '{surface_id}', id={eval_id}):**\n\n"
                    f"```\n{result}\n```\n"
                )

        if has_canvas_snap:
            parts.append("### Canvas Snapshots\n")
            for comp in completions:
                if not comp.get("canvas_snapshot"):
                    continue
                snapshot_id = comp.get("snapshot_id", "?")
                surface_id = comp.get("surface_id", "")
                messages = comp.get("messages", [])
                parts.append(
                    f"**Snapshot (surface '{surface_id}', id={snapshot_id}):**\n\n"
                    f"Captured {len(messages)} A2UI messages.\n"
                )

        if has_subagent:
            parts.append("### Sub-Agent Completion Results\n")
            parts.append(
                "The following sub-agents have completed. "
                "Review their results and continue with the overall task.\n"
            )
            for comp in completions:
                if "subagent_id" not in comp:
                    continue
                sid = comp.get("subagent_id", "?")[:8]
                label = comp.get("subagent_label", "")
                status = comp.get("status", "completed")
                result = comp.get("result", "")
                error = comp.get("error")

                label_str = f" ({label})" if label else ""

                if status == "completed":
                    parts.append(
                        f"#### Sub-agent{label_str} {sid} — Completed\n\n{result}\n"
                    )
                else:
                    parts.append(
                        f"#### Sub-agent{label_str} {sid} — Failed\n\n"
                        f"Error: {error or 'Unknown error'}\n"
                    )

        result_text = "\n".join(parts)

        # Context compaction: cap total injection prompt size
        if len(result_text) > self._MAX_TOTAL_INJECTION:
            self.logger_for_agent_logs.warning(
                "Injection followup truncated: %d → %d chars",
                len(result_text), self._MAX_TOTAL_INJECTION,
            )
            result_text = result_text[:self._MAX_TOTAL_INJECTION] + (
                f"\n\n[Injection prompt truncated for context management]"
            )

        return result_text

    def _build_response_text(self, result: PiPromptResult) -> str:
        """Build response text from a Pi result."""
        if result.error:
            return f"Error: {result.error}\n\n{result.summary()}"
        elif result.output_text:
            return result.output_text
        else:
            return result.summary()

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        """LLMTool interface — called by run_agent via BaseAgent.run()."""
        instruction = tool_input["instruction"]
        files = tool_input.get("files")
        result = self.run_agent(instruction, files)
        return ToolImplOutput(
            tool_output=result,
            tool_result_message="Task completed",
        )

    def get_tool_start_message(self, tool_input: dict[str, Any]) -> str:
        return f"Pi agent started: {tool_input['instruction'][:100]}"

    # ── Pi prompt construction ────────────────────────────────────

    def _build_pi_prompt(
        self, instruction: str, files: Optional[List[str]] = None
    ) -> str:
        """Build the prompt sent to Pi.

        PERF FIX: The ii-agent system prompt (SOUL, bootstrap, skills, memory)
        is now injected into Pi's params.system via pi-runner (prompt-cached).
        The user message should contain ONLY:
          - Banking/inter-agent bridge instructions (first turn)
          - Routing context (extraSystemPrompt, one-turn only)
          - The actual user instruction
        This reduces the first user message from ~10-50K tokens to ~1-2K tokens
        and enables prompt caching across Pi's 3-5 internal API calls.
        """
        parts: list[str] = []

        if not self._conversation:
            # First turn — only include bridge instructions that Pi doesn't
            # know about natively.  The full system prompt (SOUL, bootstrap,
            # skills, memory) is already in params.system via pi-runner.
            #
            # PERF FIX: When Pi has custom bridge tools registered (e.g.
            # list_banking_apis, sessions_send), do NOT include the Bash/curl
            # instructions. Pi was choosing Bash+curl over the custom tools,
            # causing 300s hangs on Windows (curl aliased to Invoke-WebRequest).
            # Only include Bash bridge instructions when Pi has NO custom tools
            # (legacy RPC mode without enabledTools).
            # Check if Pi has custom bridge tools (sessions_send, banking).
            # True for BOTH browser agents (all tools registered via pi-runner)
            # AND headless agents (enabled_tools filtered subset).
            # Old check only looked at enabled_tools which is None for browser agents.
            _has_custom_tools = False
            _pi = getattr(self, '_pi_session', None) or getattr(self, 'pi_session', None)
            if _pi:
                if getattr(_pi, 'enabled_tools', None):
                    _has_custom_tools = True  # headless: explicit tool list
                elif getattr(_pi, 'use_embedded', False):
                    _has_custom_tools = True  # browser: embedded pi-runner has all tools

            if _has_custom_tools:
                # Pi has custom bridge tools — just tell it to use them directly
                if self.mcp_config:
                    parts.append(
                        "## Banking API Access\n\n"
                        "You have direct tool access to the banking system. Use these tools:\n"
                        "- `list_banking_apis` — List available API endpoints (use tag parameter to filter)\n"
                        "- `get_api_structure` — Get request/response schema for a specific API\n"
                        "- `invoke_banking_api` — Call an API with parameters\n\n"
                        "Always call list_banking_apis first, then get_api_structure, then invoke_banking_api."
                    )
                parts.append(
                    "## Inter-Agent Communication\n\n"
                    "Use the `sessions_send` tool to communicate with other agents.\n"
                    "- action='list' to discover available agents\n"
                    "- action='send' with agent_name and message to send a task"
                )
            else:
                # Legacy: no custom tools — fall back to Bash/curl instructions
                if self.mcp_config:
                    parts.append(BANKING_BRIDGE_INSTRUCTIONS)
                _port = os.environ.get("II_AGENT_PORT", "9001")
                _agent_id = str(getattr(self, 'agent_definition_id', '') or '')
                _session_id = str(self.session_id or '')
                parts.append(INTER_AGENT_BRIDGE_INSTRUCTIONS.format(
                    port=_port, agent_id=_agent_id, session_id=_session_id,
                ))

        # Plan file injection — read PLAN.md every turn so Pi stays oriented
        # across long-horizon tasks.  Graceful skip on any error.
        _plan_section = _read_plan_section(self.workspace_manager.root)
        if _plan_section:
            parts.append(_plan_section)

        # OpenClaw extraSystemPrompt pattern: inject transient routing context
        if getattr(self, '_extra_system_hint', None):
            parts.append(f"## Routing Context\n\n{self._extra_system_hint}")
            self._extra_system_hint = None  # one-turn only

        # User instruction
        parts.append(f"## User Request\n\n{instruction}")

        # Attached files
        if files:
            parts.append("\n\n## Attached Files")
            for f in files:
                rel = self.workspace_manager.relative_path(f)
                parts.append(f"- {rel}")

        return "\n\n".join(parts)

    # ── Banking bridge deployment ─────────────────────────────────

    def _ensure_banking_bridge(self) -> None:
        """Write the banking bridge script to the workspace if MCP is configured."""
        if self._bridge_written or not self.mcp_config:
            return

        mcp_url = self.mcp_config.get("base_url", "http://localhost:8082")
        api_key = self.mcp_config.get("api_key", "test-api-key-123")

        # Get OAuth token for the bridge (same as headless_factory pattern)
        oauth_token = self.mcp_config.get("oauth_token", "")
        if not oauth_token:
            try:
                import asyncio as _asyncio
                from src.ii_agent.utils.oauth_utils import OAuthTokenManager
                _mgr = OAuthTokenManager.from_env()
                if _mgr:
                    oauth_token = _asyncio.run(_mgr.get_valid_token()) or ""
                    if oauth_token:
                        self.logger_for_agent_logs.info("OAuth token injected into banking bridge")
            except Exception as e:
                self.logger_for_agent_logs.debug("OAuth token not available for bridge: %s", e)

        # Substitute config values into the script template
        script = BANKING_BRIDGE_SCRIPT
        script = script.replace("__MCP_URL__", repr(mcp_url))
        script = script.replace("__API_KEY__", repr(api_key))
        script = script.replace("__OAUTH_TOKEN__", repr(oauth_token))

        bridge_path = Path(self.workspace_manager.root) / "_banking_bridge.py"
        try:
            bridge_path.write_text(script, encoding="utf-8")
            self.logger_for_agent_logs.info(
                "Banking bridge deployed: %s → %s", mcp_url, bridge_path
            )
            self._bridge_written = True
        except Exception as e:
            self.logger_for_agent_logs.warning(
                "Failed to write banking bridge: %s", e
            )

    # ── Real-time event streaming (Pi → ii-agent RealtimeEvent) ──

    # Map Pi tool names → ii-agent TOOL enum names for frontend display
    # Custom tools (pdf_report, canvas, etc.) pass through as-is so
    # the frontend can match them for special handling (e.g. auto-open PDF tab).
    _PI_TOOL_MAP = {
        "bash": "bash",
        "write": "str_replace_editor",
        "edit": "str_replace_editor",
        "edit-diff": "str_replace_editor",
        "read": "pi:Read",
        "grep": "pi:Grep",
        "find": "pi:Find",
        # Custom tools — pass through names (frontend checks for these)
        "pdf_report": "generate_pdf_report",
        "prepare_report": "prepare_report",
        "canvas": "canvas",
        # Sub-agent tools (OpenClaw inter-agent communication)
        "spawn_subagent": "spawn_subagent",
        "manage_subagents": "manage_subagents",
        # Inter-agent messaging (OpenClaw sessions_send)
        "sessions_send": "sessions_send",
        # Inter-agent history (OpenClaw sessions_history)
        "sessions_history": "sessions_history",
    }

    def _on_pi_event(self, event_type: str, event: dict) -> None:
        """Real-time callback — invoked by PiSession._stdout_reader for each
        JSONL event as it arrives from Pi.  Translates Pi events into
        ii-agent RealtimeEvents so the frontend shows live tool activity.

        Key Pi events we handle:
          - tool_execution_start → TOOL_CALL (show tool in chat, pop terminal)
          - tool_execution_end   → TOOL_RESULT (show output in chat/terminal)
          - message_update       → TEXT_DELTA (progressive text streaming)
          - message_end (assistant, text blocks) → AGENT_THINKING
        """
        try:
            if event_type == "tool_execution_start":
                self._handle_tool_execution_start(event)
            elif event_type == "tool_execution_end":
                self._handle_tool_execution_end(event)
            elif event_type == "message_update":
                self._handle_pi_message_update(event)
            elif event_type == "message_end":
                self._handle_pi_message_end(event)

            # ── Token usage tracking via UsageAccumulator ──
            # IMPORTANT: Only count usage from FINAL events per API call.
            # Streaming events (message_update, content_block_delta, etc.)
            # contain CUMULATIVE usage that would cause massive over-counting
            # if added on every chunk. Only these events are safe to count:
            #   - api_response / request_end → per-API-call final usage
            #   - message_end → message-level final usage (if not already counted)
            #   - turn_end → turn-level summary (skip — already counted via message_end)
            #
            # SKIP: message_update, content_block_delta, content_block_start,
            #        content_block_stop — these have cumulative usage, not incremental.

            # Events to explicitly IGNORE for usage tracking
            _CUMULATIVE_EVENTS = {
                "message_update", "content_block_delta", "content_block_start",
                "content_block_stop", "message_start", "turn_end",
            }

            if event_type in ("api_request", "request_start"):
                self._usage.mark_api_call_start()
            elif event_type in ("api_response", "request_end"):
                # Primary source of token counts — from the actual API response
                raw_usage = event.get("usage") or {}
                # Also check nested locations (Pi SDK variants)
                if not raw_usage and isinstance(event.get("message"), dict):
                    raw_usage = event["message"].get("usage") or {}
                if not raw_usage and isinstance(event.get("response"), dict):
                    raw_usage = event["response"].get("usage") or {}
                # Also check top-level fields (Pi sometimes flattens them)
                if not raw_usage:
                    raw_usage = {
                        k: event[k] for k in (
                            "input_tokens", "output_tokens",
                            "cache_read_input_tokens", "cache_creation_input_tokens",
                        ) if k in event
                    }
                model = event.get("model", "")
                normalized = self._usage.add(raw_usage, model=model)
                if normalized:
                    self.logger_for_agent_logs.info(
                        "API usage (%s): in=%d out=%d cache_r=%d cache_w=%d (total: %d)",
                        event_type, normalized.input, normalized.output,
                        normalized.cache_read, normalized.cache_write,
                        self._usage.total,
                    )
            elif event_type == "message_end":
                # Secondary source — message_end has final usage for this message.
                # Only count if it has usage we haven't seen via api_response.
                usage = event.get("usage")
                if not usage and isinstance(event.get("message"), dict):
                    usage = event["message"].get("usage")
                if isinstance(usage, dict) and usage:
                    model = event.get("model") or event.get("message", {}).get("model", "")
                    normalized = self._usage.add(usage, model=model)
                    if normalized:
                        self.logger_for_agent_logs.info(
                            "Token usage (message_end): in=%d out=%d (total: %d)",
                            normalized.input, normalized.output,
                            self._usage.total,
                        )
            elif event_type not in _CUMULATIVE_EVENTS:
                # Unknown event type — check if it has usage, but log for diagnosis
                usage = event.get("usage")
                if isinstance(usage, dict) and usage:
                    model = event.get("model", "")
                    normalized = self._usage.add(usage, model=model)
                    if normalized:
                        self.logger_for_agent_logs.info(
                            "Token usage (unexpected %s): in=%d out=%d (total: %d)",
                            event_type, normalized.input, normalized.output,
                            self._usage.total,
                        )

            # Update legacy counters for backward compat
            self._total_input_tokens = self._usage.input
            self._total_output_tokens = self._usage.output

            # Warn if approaching context limits
            if self._usage.input > 150_000:
                self.logger_for_agent_logs.warning(
                    "⚠️ Context growing large: %d input tokens "
                    "(threshold: 150K). Consider session rotation.",
                    self._usage.input,
                )
        except Exception as e:
            self.logger_for_agent_logs.error(
                "Error in _on_pi_event(%s): %s", event_type, e
            )

    def _handle_tool_execution_start(self, event: dict) -> None:
        """Handle Pi's tool_execution_start event → emit TOOL_CALL.

        Pi sends: {"type":"tool_execution_start","toolCallId":"toolu_...",
                    "toolName":"write","args":{"path":"hello.py","content":"..."}}
        """
        call_id = event.get("toolCallId", str(uuid.uuid4()))
        pi_name = event.get("toolName", "unknown")
        mapped_name = self._PI_TOOL_MAP.get(pi_name.lower(), f"pi:{pi_name}")
        tool_input = event.get("args", {})

        # Track for result matching
        self._tool_call_names[call_id] = mapped_name

        self._emit_event(EventType.TOOL_CALL, {
            "tool_call_id": call_id,
            "tool_name": mapped_name,
            "tool_input": tool_input,
        })

    def _handle_tool_execution_end(self, event: dict) -> None:
        """Handle Pi's tool_execution_end event → emit TOOL_RESULT.

        Pi sends: {"type":"tool_execution_end","toolCallId":"toolu_...",
                    "toolName":"bash","result":{"content":[{"type":"text","text":"Hello!"}]},
                    "isError":false}
        """
        call_id = event.get("toolCallId", str(uuid.uuid4()))

        # Dedup
        if call_id in self._emitted_results:
            return
        self._emitted_results.add(call_id)

        # Resolve mapped name
        pi_name = event.get("toolName", "unknown")
        mapped_name = (
            self._tool_call_names.pop(call_id, None)
            or self._PI_TOOL_MAP.get(pi_name.lower(), f"pi:{pi_name}")
        )

        # Extract output text from result
        result_data = event.get("result", {})
        output = ""
        if isinstance(result_data, dict):
            content = result_data.get("content", [])
            if isinstance(content, list):
                parts = []
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "text":
                        parts.append(item.get("text", ""))
                    elif isinstance(item, str):
                        parts.append(item)
                output = "\n".join(parts)
            elif isinstance(content, str):
                output = content
        elif isinstance(result_data, str):
            output = result_data

        is_error = event.get("isError", False)
        if is_error:
            output = f"[ERROR] {output}"

        self._emit_event(EventType.TOOL_RESULT, {
            "tool_call_id": call_id,
            "tool_name": mapped_name,
            "result": str(output)[:5000],
        })

    def _handle_pi_message_update(self, event: dict) -> None:
        """Process Pi's message_update event → emit TEXT_DELTA for real-time streaming.

        Pi SDK sends incremental updates during assistant message generation.
        The event structure varies by SDK version — we handle multiple formats:

        Format A (accumulated): {"message":{"role":"assistant","content":[{"type":"text","text":"full text so far"}]}}
        Format B (delta):       {"delta":{"type":"text_delta","text":"new chunk"}}
        Format C (content):     {"content":[{"type":"text","text":"full text"}]}

        We track the previous length and emit only the new delta.
        """
        # ── Try Format B first (delta — most efficient) ──
        delta_obj = event.get("delta", {})
        if isinstance(delta_obj, dict):
            delta_text = delta_obj.get("text", "")
            if delta_text:
                self._emit_event(EventType.TEXT_DELTA, {
                    "delta": delta_text,
                })
                return

        # ── Try Format A / C (accumulated text — compute delta) ──
        msg = event.get("message", event)  # fallback to event itself
        content = msg.get("content", [])
        role = msg.get("role", "assistant")

        if role != "assistant" and "content" not in event:
            return

        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    full_text = block.get("text", "")
                    prev_len = getattr(self, '_last_text_len', 0)
                    if len(full_text) > prev_len:
                        delta = full_text[prev_len:]
                        self._last_text_len = len(full_text)
                        self._emit_event(EventType.TEXT_DELTA, {
                            "delta": delta,
                            "full_length": len(full_text),
                        })
                    break
        elif isinstance(content, str) and content:
            # Plain string content
            prev_len = getattr(self, '_last_text_len', 0)
            if len(content) > prev_len:
                delta = content[prev_len:]
                self._last_text_len = len(content)
                self._emit_event(EventType.TEXT_DELTA, {
                    "delta": delta,
                    "full_length": len(content),
                })

    def _handle_pi_message_end(self, event: dict) -> None:
        """Process a Pi message_end event.

        We only extract text blocks from assistant messages for AGENT_THINKING.
        Tool calls and results are handled via tool_execution_start/end events.
        """
        # Reset delta tracker for next message
        self._last_text_len = 0
        msg = event.get("message", {})
        role = msg.get("role", "")

        if role == "assistant":
            for block in msg.get("content", []):
                block_type = block.get("type", "")
                if block_type == "text":
                    text = block.get("text", "").strip()
                    if text:
                        self._emit_event(
                            EventType.AGENT_THINKING, {"text": text}
                        )

    def _emit_event(self, event_type: EventType, content: dict) -> None:
        """Emit a RealtimeEvent to the message queue (thread-safe).

        This is called from Pi's _stdout_reader background thread
        (via _on_pi_event), so we use call_soon_threadsafe to schedule
        the put_nowait on the asyncio event loop.
        """
        event = RealtimeEvent(type=event_type, content=content)

        # Lazily resolve the event loop if not yet captured
        loop = self._loop
        if loop is None:
            try:
                loop = asyncio.get_event_loop()
                self._loop = loop
            except RuntimeError:
                loop = None

        try:
            if loop and loop.is_running():
                loop.call_soon_threadsafe(
                    self.message_queue.put_nowait, event
                )
            else:
                self.message_queue.put_nowait(event)
        except Exception as e:
            self.logger_for_agent_logs.error(
                "Failed to emit %s event: %s", event_type.value, e
            )

    # ── Message processing (same as AnthropicFC) ──────────────────

    async def _process_messages(self):
        """Process events from message_queue → WebSocket + DB.

        Identical to AnthropicFC._process_messages() for compatibility.
        """
        try:
            while True:
                try:
                    message: RealtimeEvent = await self.message_queue.get()

                    # Persist to database
                    if self.session_id is not None:
                        if (
                            self._use_pg_events
                            and self._pg_agent_manager
                            and self._pg_session_id
                        ):
                            try:
                                content_text = ""
                                if isinstance(message.content, dict):
                                    content_text = message.content.get(
                                        "text",
                                        message.content.get("message", ""),
                                    )
                                elif isinstance(message.content, str):
                                    content_text = message.content

                                self._pg_agent_manager.save_agent_message(
                                    session_id=uuid.UUID(str(self._pg_session_id)),
                                    role=self._event_to_role(message),
                                    content=(
                                        str(content_text)[:10000]
                                        if content_text
                                        else None
                                    ),
                                    event_type=(
                                        message.type.value
                                        if hasattr(message.type, "value")
                                        else str(message.type)
                                    ),
                                    event_payload=(
                                        message.content
                                        if isinstance(message.content, dict)
                                        else {"text": str(message.content)}
                                    ),
                                )
                            except Exception as pg_err:
                                self.logger_for_agent_logs.warning(
                                    "PG event persistence failed: %s", pg_err
                                )
                                self.db_manager.save_event(self.session_id, message)
                        else:
                            self.db_manager.save_event(self.session_id, message)

                    # Send to WebSocket (skip user messages)
                    if (
                        message.type != EventType.USER_MESSAGE
                        and self.websocket is not None
                    ):
                        try:
                            await self.websocket.send_json(message.model_dump())
                        except Exception as e:
                            self.logger_for_agent_logs.warning(
                                "WebSocket send failed: %s", e
                            )
                            self.websocket = None

                    self.message_queue.task_done()
                except asyncio.CancelledError:
                    break
                except Exception as e:
                    self.logger_for_agent_logs.error(
                        "Error processing message: %s", e
                    )
        except asyncio.CancelledError:
            self.logger_for_agent_logs.info("PiNativeAgent message processor stopped")

    def _event_to_role(self, event: RealtimeEvent) -> str:
        """Map event type to DB role string."""
        role_map = {
            EventType.USER_MESSAGE: "user",
            EventType.AGENT_RESPONSE: "assistant",
            EventType.AGENT_THINKING: "assistant",
            EventType.TOOL_CALL: "tool",
            EventType.TOOL_RESULT: "tool",
            EventType.PROCESSING: "system",
            EventType.ERROR: "system",
        }
        return role_map.get(event.type, "system")


class _DummyToolManager:
    """Minimal tool manager stub — Pi manages its own tools internally.

    PiNativeAgent doesn't use ii-agent's AgentToolManager, but ws_server.py
    accesses agent.tool_manager.tools for cleanup and the pi-runner bridge
    uses get_tools() to find MCP/banking tools for execution.
    """

    def __init__(self):
        self.tools: List[LLMTool] = []
        self._tools: List[LLMTool] = []

    def set_tools(self, tools: List[LLMTool]):
        """Store tools so the bridge can dispatch to them."""
        self.tools = list(tools)
        self._tools = list(tools)

    def get_tools(self) -> List[LLMTool]:
        return self._tools

    def reset(self):
        pass
