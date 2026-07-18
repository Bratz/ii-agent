"""Sessions Send — Inter-agent messaging.

OpenClaw equivalent: sessions_send tool — lets one agent send a message
to another active agent session.

Architecture:
    Agent A calls sessions_send(target_session_id="...", message="...")
      -> SessionsSendTool looks up the target agent in the session registry
      -> Pushes the message into the target's _pending_injections queue
      -> Target agent's turn loop drains it as a synthetic user message
      -> Target agent sees and responds to the inter-agent message

This is the glue that makes multi-agent systems useful:
    - A banking agent can ask a research agent for data
    - A coordinator agent can broadcast instructions to worker agents
    - Agents can report results to a supervisor agent
"""

from __future__ import annotations

import asyncio
import fnmatch
import json
import logging
import queue as thread_queue
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput

logger = logging.getLogger("websocket_server")

# ── Gap #6: Early-exit tokens for multi-turn reply flows ──────────────
REPLY_SKIP_TOKEN = "REPLY_SKIP"
ANNOUNCE_SKIP_TOKEN = "ANNOUNCE_SKIP"

# Lock for auto-wake to prevent concurrent spawns of the same agent
_auto_wake_lock = threading.Lock()

# Guard against nested ping-pong: tracks sender session IDs currently
# inside a ping-pong loop. Prevents step sessions (which share the parent's
# session_id) from triggering recursive ping-pong loops.
_active_ping_pong_sessions: set = set()
_active_ping_pong_lock = threading.Lock()

# Session cleanup timers — replaces headless loop idle timer + grace period.
# Maps session_id (str) → threading.Timer.  Each _action_send resets the timer.
_cleanup_timers: Dict[str, threading.Timer] = {}

# Tools to exclude from SENDER step sessions during ping-pong turns.
# Prevents nested blocking inter-agent calls that cause 127s+ delays.
_PING_PONG_EXCLUDED_TOOLS = {
    'sessions_send',      # Prevents nested inter-agent calls
    'sessions_history',   # Not useful during ping-pong, just noise
    'spawn_subagent',     # Prevents spawning sub-agents during turns
    'manage_subagents',   # Not useful during ping-pong
}

# Module-level thread pool for async ping-pong (avoids creating new pools each time)
_ping_pong_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pp-worker")


# ── Gap #7: Credential redaction patterns ──────────────────────────────
_REDACT_PATTERNS = [
    (re.compile(r'sk-[a-zA-Z0-9]{20,}'), 'sk-***REDACTED***'),
    (re.compile(r'(token[=:]\s*["\']?)[a-zA-Z0-9_\-]{20,}'), r'\1***REDACTED***'),
    (re.compile(r'(password[=:]\s*["\']?)[^\s"\']{8,}'), r'\1***REDACTED***'),
    (re.compile(r'(Bearer\s+)[a-zA-Z0-9._\-]{20,}'), r'\1***REDACTED***'),
]


def _redact_sensitive(text: str) -> str:
    """Redact potential credentials (API keys, tokens, passwords, Bearer tokens)."""
    for pattern, replacement in _REDACT_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _sanitize_message(text: str, max_bytes: int = 80_000) -> str:
    """Sanitize inter-agent message content before LLM processing.

    - Truncates base64-encoded images/data
    - Strips verbose tool execution details (long hex strings)
    - Caps total size to max_bytes
    """
    # 1. Truncate base64 data URIs: data:image/...;base64,<long string>
    text = re.sub(
        r'data:[a-zA-Z]+/[a-zA-Z+.\-]+;base64,[A-Za-z0-9+/=]{100,}',
        '[BASE64_IMAGE_TRUNCATED]',
        text,
    )

    # 2. Truncate long hex strings (often file hashes, tokens)
    text = re.sub(r'[0-9a-fA-F]{64,}', '[LONG_HEX_TRUNCATED]', text)

    # 3. Truncate very long JSON blocks (tool outputs > 2KB)
    def _truncate_json(m: re.Match) -> str:
        content = m.group(0)
        if len(content) > 2048:
            return content[:2048] + '... [TRUNCATED]}'
        return content

    text = re.sub(r'\{[^{}]{2048,}\}', _truncate_json, text)

    # 4. Cap total size
    encoded = text.encode('utf-8', errors='replace')
    if len(encoded) > max_bytes:
        text = encoded[:max_bytes].decode('utf-8', errors='replace')
        text += '\n[MESSAGE_TRUNCATED_AT_80KB]'

    return text


def _build_announce_context(
    original_message: str,
    target_agent_name: str,
    sender_label: str,
    replies: list,
    ended_early: bool = False,
    sender_session_id: str = "",
    target_session_id: str = "",
) -> str:
    """Build post-conversation announce context (OpenClaw parity)."""
    _req_sid = sender_session_id[:8] if sender_session_id else "?"
    _tgt_sid = target_session_id[:8] if target_session_id else "?"
    lines = [
        "Agent-to-agent announce step:",
        f"Requester: {sender_label} (session {_req_sid})",
        f"Target: {target_agent_name} (session {_tgt_sid})",
        f"Original request: {original_message}",
    ]
    if replies:
        lines.append(f"Round 1 reply: {replies[0][:500]}")
    else:
        lines.append("Round 1 reply: (no reply received)")
    if len(replies) > 1:
        lines.append(f"Latest reply (turn {len(replies)}): {replies[-1][:500]}")
    lines.append(f"Total turns: {len(replies)}")
    if ended_early:
        lines.append("Conversation ended early via REPLY_SKIP.")
    lines.append(f'To suppress further action, reply exactly "{ANNOUNCE_SKIP_TOKEN}".')
    lines.append("The agent-to-agent conversation is now complete.")
    return "\n".join(lines)


async def _run_ping_pong_background(
    sender_agent,
    target_agent,
    sender_label: str,
    target_label: str,
    initial_reply: str,
    message: str,
    max_turns: int,
    sender_sid: str,
    target_sid: str,
    sender_name: str,
    websocket_send_fn=None,
):
    """
    OpenClaw-style async ping-pong. Fire-and-forget.

    Runs in background after sessions_send returns the initial reply.
    The requester agent never sees these results — only the announce
    step (if configured) sends a summary to the user channel.

    Threading: run_step() and create_step_session() are synchronous.
    We use run_in_executor() to offload them to the thread pool.
    """
    loop = asyncio.get_event_loop()

    try:
        with _active_ping_pong_lock:
            _active_ping_pong_sessions.add(sender_sid)

        _current_agent = sender_agent
        _next_agent = target_agent
        _current_label = sender_label
        _other_label = target_label
        _incoming = initial_reply
        _current_is_target = False
        _last_turn = 0

        for _turn in range(1, max_turns + 1):
            _last_turn = _turn
            _current_role = "requester" if _current_agent is sender_agent else "target"
            _other_role = "target" if _current_role == "requester" else "requester"

            _reply_context = (
                f"Agent-to-agent reply step.\n"
                f"Current agent: {_current_label} ({_current_role}).\n"
                f"Reply from: {_other_label} ({_other_role}).\n"
                f"Turn {_turn} of {max_turns}.\n"
                f"Requester session: {sender_sid[:8]}.\n"
                f"Target session: {target_sid[:8]}.\n"
                f"\n"
                f"CRITICAL: Read the incoming message carefully.\n"
                f"- If FORM_NEEDED -> acknowledge missing fields\n"
                f"- If VALIDATED -> acknowledge validated data\n"
                f"- Do NOT fabricate validation status\n"
                f"\n"
                f"Reply with TEXT only. Your response is automatically routed.\n"
                f"If done, reply exactly \"{REPLY_SKIP_TOKEN}\"."
            )

            _step_msg = (
                f"## Inter-Agent Notification\n"
                f"[Message from {_other_label}]\n\n{_incoming}"
            )

            logger.info(
                "A2A ping-pong [bg] turn %d/%d: running step on '%s' "
                "(reply from '%s', %d chars)",
                _turn, max_turns, _current_label,
                _other_label, len(_incoming),
            )

            _step_reply = None

            try:
                if _current_is_target and hasattr(_current_agent, 'run_step'):
                    # Target agent: reuse main session (context preserved)
                    logger.info("Ping-pong [bg] turn %d: reusing target session", _turn)
                    _step_reply = await loop.run_in_executor(
                        _ping_pong_executor,
                        lambda msg=_step_msg, ctx=_reply_context: _current_agent.run_step(
                            message=msg, extra_system_prompt=ctx
                        )
                    )
                elif hasattr(_current_agent, 'create_step_session'):
                    # Sender agent: isolated step session
                    logger.info("Ping-pong [bg] turn %d: sender step session", _turn)

                    def _run_sender_step(msg=_step_msg, ctx=_reply_context):
                        sess = _current_agent.create_step_session(
                            exclude_tools=_PING_PONG_EXCLUDED_TOOLS
                        )
                        try:
                            return _current_agent.run_step(
                                message=msg, extra_system_prompt=ctx, step_session=sess
                            )
                        finally:
                            try:
                                sess.stop()
                            except Exception:
                                pass

                    _step_reply = await loop.run_in_executor(
                        _ping_pong_executor, _run_sender_step
                    )
                else:
                    logger.info("Ping-pong [bg] turn %d: no step support, stopping", _turn)
                    break

            except Exception as e:
                logger.error("Ping-pong [bg] turn %d error: %s", _turn, e)
                break

            logger.info(
                "A2A ping-pong [bg] turn %d/%d: '%s' replied (%d chars)",
                _turn, max_turns, _current_label,
                len(_step_reply) if _step_reply else 0,
            )

            # Check for exit
            if not _step_reply or REPLY_SKIP_TOKEN in _step_reply:
                logger.info("A2A ping-pong [bg]: '%s' sent REPLY_SKIP at turn %d", _current_label, _turn)
                break

            _incoming = _step_reply

            # Swap agents
            _current_agent, _next_agent = _next_agent, _current_agent
            _current_label, _other_label = _other_label, _current_label
            _current_is_target = not _current_is_target

        # Announce step: notify user channel that ping-pong completed
        logger.info(
            "A2A ping-pong [bg] complete: %d turns between '%s' and '%s'",
            _last_turn, sender_label, target_label,
        )

        if websocket_send_fn:
            try:
                _announce = {
                    "type": "agent_event",
                    "content": {
                        "event": "inter_agent_complete",
                        "sender": sender_label,
                        "target": target_label,
                        "turns": _last_turn,
                        "summary": f"Inter-agent coordination complete between {sender_label} and {target_label} ({_last_turn} turns).",
                    }
                }
                await websocket_send_fn(_announce)
            except Exception as e:
                logger.warning("Announce step failed: %s", e)

    except Exception as e:
        logger.error("Async ping-pong background error: %s", e)
    finally:
        with _active_ping_pong_lock:
            _active_ping_pong_sessions.discard(sender_sid)


class SessionsSendTool(LLMTool):
    """Send a message to another active agent session.

    This enables inter-agent communication. The target agent receives
    your message as a notification and can act on it.

    If the target agent is not currently active, it will be automatically
    woken up (spawned headlessly from its DB definition) — mirroring
    OpenClaw's Gateway always-alive pattern.

    Common patterns:
    - Ask another agent for information
    - Send results to a coordinator agent
    - Broadcast updates to multiple agents
    """

    name = "sessions_send"

    # ── Gap #1: Lane Isolation — max routing depth to prevent circular loops ──
    MAX_ROUTING_DEPTH = 5

    description = (
        "Send a message to another active agent session and optionally wait for a reply. "
        "Use this for inter-agent communication — ask another agent for help, "
        "send results, or coordinate multi-agent workflows. "
        "Use action='list' to see available sessions, "
        "or action='send' to deliver a message to a specific session. "
        "IMPORTANT: ALWAYS set timeout_seconds=300 to wait for the target's reply. "
        "This returns the target agent's actual response. "
        "If the target agent is not active, it will be auto-woken from its definition. "
        "PATIENCE: Auto-woken agents need ~120-180s to think + ~60s to execute tools. "
        "Do NOT send follow-up status checks — just wait for the reply. "
        "Send ONE message with timeout_seconds=300 and wait. "
        "Multiple messages waste tokens and confuse the target agent. "
        "Target agents can include 'REPLY_SKIP' in their response to end the "
        "multi-turn reply conversation early without waiting for timeout."
    )

    input_schema = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["send", "list"],
                "description": "Action: 'send' a message or 'list' active sessions",
            },
            "target_session_id": {
                "type": "string",
                "description": "UUID of the target session (use this OR agent_name for 'send')",
            },
            "agent_name": {
                "type": "string",
                "description": "Target agent name (e.g., 'Health Monitor'). "
                               "Alternative to target_session_id — system resolves the name.",
            },
            "message": {
                "type": "string",
                "description": "The message to send to the target agent (required for 'send')",
            },
            "sender_label": {
                "type": "string",
                "description": "Optional label identifying the sender (e.g., 'research-agent')",
            },
            "timeout_seconds": {
                "type": "number",
                "description": (
                    "How long to wait for the target agent's reply (seconds). "
                    "Set to 120 for auto-woken agents (they need ~60-90s startup). "
                    "0 = fire-and-forget (no reply captured). Max 180. "
                    "RECOMMENDED: Always set timeout_seconds=120 when you need the answer. "
                    "Do NOT send multiple messages — send ONE and wait."
                ),
            },
            # ── Feature #9: Richer sessions_list filtering parameters ──
            "kinds": {
                "type": "string",
                "description": "Comma-separated session kinds to filter: browser,headless,cron,hook. Default: all kinds.",
            },
            "activeMinutes": {
                "type": "integer",
                "description": "Only show sessions active within the last N minutes. Default: show all.",
            },
            "messageLimit": {
                "type": "integer",
                "description": "Include up to N latest messages per session in the response. Default: 0 (no messages). Max: 20.",
            },
        },
        "required": ["action"],
    }

    def __init__(
        self,
        session_id: str,
        session_registry: Dict[Any, Any],   # session_to_agent: Dict[uuid.UUID, BaseAgent]
        sender_name: str = "Agent",
        agent_manager: Optional[Any] = None,  # AgentManager for auto-wake DB lookups
    ) -> None:
        self._session_id = session_id
        self._session_registry = session_registry  # Reference to session_registry.session_to_agent
        self._sender_name = sender_name
        self._agent_manager = agent_manager  # For auto-wake: look up DB + create headless agent

        # ── Gap #1: Lane Isolation — current routing depth for this agent's turn ──
        # This is set externally (e.g. by run_headless_loop) when the agent is
        # processing an injection that carries _routing_depth metadata.
        self._current_routing_depth: int = 0

        # ── Gap #2: Visibility / Access Control ──
        # Controls which agents this tool is allowed to message.
        # "all"   — anyone (default, current behaviour)
        # "self"  — only agents with the same agent_definition_id
        # "owner" — only agents with the same owner_id (device_id)
        self._visibility_mode: str = "all"

        # ── Gap #7: Per-Agent A2A (Agent-to-Agent) Policy ──
        # Controls which agents this sender can message and timeout limits.
        # Structure: {"allow": ["*"], "deny": [], "max_timeout": 120}
        self._a2a_policy: Optional[dict] = None

        # ── Anti-impatience: track in-flight sends per target ──
        # Maps target_session_id -> (send_timestamp, timeout_seconds)
        # Prevents duplicate sends to the same target while one is pending.
        self._pending_sends: Dict[str, tuple] = {}
        self._pending_sends_lock = threading.Lock()

        # WebSocket reference for announce step (async ping-pong completion).
        # Set by ws_server.py for browser agents; None for headless agents.
        self._websocket = None

        # Office scoping for the `list` action. When set, _action_list filters
        # the auto-wake roster to ONLY include agents that belong to this
        # office. Without scoping, an agent in office A would see agents from
        # offices B/C/D in its roster — confusing and noisy.
        # Set externally by ws_server.py / headless_factory when an agent is
        # spawned in an office context.
        self._office_slug: str = ""
        self._office_agent_ids: Optional[set] = None  # set of agent UUIDs in office

        # P6.d Option B — parent agent's RunEventBus, wired externally by
        # headless_factory.run_agent_step() (same pattern as ApprovalTool).
        # When set, _action_send emits a synthetic INTER_AGENT_MESSAGE
        # event onto this bus after the sub-agent replies, so the operator
        # console can surface the sub-agent reply as its own bubble.
        # Customer flow is unaffected: the synthetic frames are tagged
        # _sub_agent: true and the BFF filter drops them.
        self._event_bus: Optional[Any] = None

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        action = tool_input["action"]

        if action == "list":
            return self._action_list(tool_input)
        elif action == "send":
            return self._action_send(tool_input)
        else:
            return ToolImplOutput(
                tool_output=f"Unknown action: {action}",
                tool_result_message="Invalid action",
            )

    def _get_agent_display_name(self, agent: Any) -> str:
        """Extract best display name for an agent."""
        # Priority 1: agent_name attribute (set from DB agent definition)
        name = getattr(agent, 'agent_name', None)
        if name:
            return name
        # Priority 2: generic name attribute
        name = getattr(agent, 'name', None)
        if name and name != 'unknown':
            return name
        # Priority 3: identity from system prompt
        sp = getattr(agent, 'system_prompt', '') or ''
        for line in sp.split("\n")[:10]:
            if "name" in line.lower() or "you are" in line.lower():
                return line.strip()[:80]
        return type(agent).__name__

    def _resolve_target(self, tool_input: dict) -> tuple[Optional[Any], Optional[str], Optional[str]]:
        """Resolve target agent from session_id or agent_name.

        If the target is not found in the live session registry and
        agent_manager is available, attempts auto-wake: looks up the
        agent by name in the DB, creates a headless instance via
        HeadlessAgentFactory, and starts a background injection loop.

        Returns: (agent, session_id_str, error_message)
        """
        target_id = tool_input.get("target_session_id")
        agent_name = tool_input.get("agent_name", "").strip()

        # Guard: reject names that look like email-extracted tokens or generic words.
        # The LLM sometimes extracts "example" from "user@example.com" as an @mention.
        _REJECT_NAMES = {"example", "com", "org", "net", "io", "ai", "dev", "test", "user", "admin"}
        if agent_name and (len(agent_name) < 3 or agent_name.lower() in _REJECT_NAMES):
            return None, None, (
                f"'{agent_name}' does not look like a valid agent name. "
                f"Use action='list' to discover available agents."
            )

        # Resolve by name if no session ID given
        if not target_id and agent_name:
            name_lower = agent_name.lower()
            # Also try matching without spaces (for @mention tokens like @ResearchAnalyst)
            name_nospace = name_lower.replace(" ", "")
            for sid, agent in self._session_registry.items():
                sid_str = str(sid)
                if sid_str == self._session_id:
                    continue
                display = self._get_agent_display_name(agent).lower()
                display_nospace = display.replace(" ", "")
                if (name_lower in display or display in name_lower
                        or name_nospace == display_nospace):
                    # Check if this is a headless session — only reuse if warm.
                    # A "warm" session replied within HEADLESS_REUSE_WINDOW (120s)
                    # and still has context from previous conversation turns.
                    # Stale headless sessions are skipped; auto-wake spawns fresh.
                    from src.ii_agent.agents.session_registry import (
                        get_session_type, is_session_warm, get_last_reply_age,
                    )
                    _session_type = get_session_type(sid)
                    if _session_type == "headless":
                        if is_session_warm(sid):
                            _age = get_last_reply_age(sid)
                            logger.info(
                                "Reusing active headless session %s for '%s' (last reply %ds ago)",
                                sid_str[:8], agent_name,
                                int(_age) if _age is not None else -1,
                            )
                            # Fall through to return this agent below
                        else:
                            _age = get_last_reply_age(sid)
                            logger.info(
                                "Skipping stale headless session %s for '%s' (last reply %s ago) — will auto-wake fresh",
                                sid_str[:8], agent_name,
                                "%ds" % int(_age) if _age is not None else "never",
                            )
                            continue
                    return agent, sid_str, None

            # ── Auto-wake: target not in registry → spawn from DB ──
            agent, sid_str, wake_error = self._try_auto_wake(agent_name)
            if agent:
                return agent, sid_str, None
            if wake_error:
                return None, None, wake_error

            # Include available DB agent names so the caller can correct
            available_names = []
            if self._agent_manager:
                try:
                    all_defs = self._agent_manager.list_agents()
                    available_names = [
                        a["name"] for a in all_defs
                        if a.get("name") and a.get("name") != self._sender_name
                    ]
                except Exception:
                    pass
            avail_hint = ""
            if available_names:
                avail_hint = (
                    f" Available agents: {', '.join(available_names)}. "
                    f"Use the EXACT name from this list."
                )
            return None, None, (
                f"No agent named '{agent_name}' found. "
                f"No active session and no matching DB definition.{avail_hint}"
            )

        if not target_id:
            return None, None, (
                "Either 'target_session_id' or 'agent_name' is required. "
                "Use action='list' to discover available sessions."
            )

        if target_id == self._session_id:
            return None, None, "Cannot send a message to yourself."

        # Resolve by session ID
        for sid, agent in self._session_registry.items():
            if str(sid) == target_id:
                return agent, target_id, None

        return None, None, (
            f"Session '{target_id}' not found or no longer active. "
            f"Use action='list' to see available sessions."
        )

    def _check_visibility(self, target_agent: Any, target_id: str) -> tuple[bool, str]:
        """Check whether the visibility policy allows messaging the target.

        Returns: (is_blocked: bool, reason: str)
        """
        if self._visibility_mode == "all":
            return False, ""

        # Find the sender agent in the registry to compare attributes
        sender_agent = None
        for sid, agent in self._session_registry.items():
            if str(sid) == self._session_id:
                sender_agent = agent
                break

        if self._visibility_mode == "self":
            sender_def_id = getattr(sender_agent, 'agent_definition_id', None) if sender_agent else None
            target_def_id = getattr(target_agent, 'agent_definition_id', None)
            if sender_def_id and target_def_id and sender_def_id == target_def_id:
                return False, ""
            return True, (
                f"Visibility policy 'self' does not allow messaging agent '{target_id}'. "
                f"Only agents with the same agent_definition_id can communicate."
            )

        if self._visibility_mode == "owner":
            sender_owner = getattr(sender_agent, 'owner_id', None) if sender_agent else None
            if sender_owner is None and sender_agent:
                sender_owner = getattr(sender_agent, 'device_id', None)
            target_owner = getattr(target_agent, 'owner_id', None)
            if target_owner is None:
                target_owner = getattr(target_agent, 'device_id', None)
            if sender_owner and target_owner and sender_owner == target_owner:
                return False, ""
            return True, (
                f"Visibility policy 'owner' does not allow messaging agent '{target_id}'. "
                f"Only agents with the same owner_id can communicate."
            )

        return False, ""

    def _check_a2a_policy(self, target_agent_name: str, timeout_seconds: int) -> Optional[str]:
        """Check per-agent A2A policy for allow/deny and max_timeout.

        Returns None if allowed, or an error string if denied.
        Uses fnmatch for glob pattern matching (e.g. "Research*" matches "Research Analyst").
        Deny list takes priority over allow list.
        """
        if self._a2a_policy is None:
            return None  # No policy = allow everything (backward compatible)

        deny_list: List[str] = self._a2a_policy.get("deny", [])
        allow_list: List[str] = self._a2a_policy.get("allow", ["*"])

        # Check deny list first (takes priority)
        for pattern in deny_list:
            if fnmatch.fnmatch(target_agent_name, pattern):
                return (
                    f"A2A policy denied: agent '{target_agent_name}' matches "
                    f"deny pattern '{pattern}'."
                )

        # Check allow list
        allowed = False
        for pattern in allow_list:
            if fnmatch.fnmatch(target_agent_name, pattern):
                allowed = True
                break
        if not allowed:
            return (
                f"A2A policy denied: agent '{target_agent_name}' does not match "
                f"any allow pattern in {allow_list}."
            )

        # Check max_timeout (clamp, don't deny)
        max_timeout = self._a2a_policy.get("max_timeout")
        if max_timeout is not None and timeout_seconds > max_timeout:
            logger.info(
                "A2A policy: clamping timeout from %d to %d for target '%s'",
                timeout_seconds, max_timeout, target_agent_name,
            )

        return None  # Allowed

    def set_a2a_policy(self, policy: dict) -> None:
        """Set the A2A (Agent-to-Agent) policy for this tool instance."""
        self._a2a_policy = policy

    # ── Helpers (OpenClaw parity) ──────────────────────────────────

    def _resolve_bootstrap_prompt(self, target_agent: Any, sender_label: str) -> str:
        """Build the system hint for the target agent (OpenClaw extraSystemPrompt).

        Uses v2-dynamic bootstrap if available, else legacy fallback.
        """
        try:
            from src.ii_agent.agents.headless_bootstrap import (
                resolve_headless_bootstrap_context,
                is_bootstrap_v2_enabled,
            )
            if is_bootstrap_v2_enabled():
                _agent_def = getattr(target_agent, '_agent_def', None) or {}
                _bootstrap = resolve_headless_bootstrap_context(
                    agent_def=_agent_def,
                    run_kind="auto-wake",
                    sender_label=sender_label,
                )
                agent_name = getattr(target_agent, 'agent_name', 'Agent')
                logger.info(
                    "[HEADLESS:Bootstrap] Using v2-dynamic wake instruction for %s",
                    agent_name,
                )
                return _bootstrap["wake_instruction"]
        except ImportError:
            pass
        # Legacy fallback
        return (
            "EXECUTE the task using your tools. "
            "Do NOT just describe what you would do — actually call the tools. "
            f"Your final text response is automatically routed back to {sender_label}."
        )

    @staticmethod
    def _schedule_session_cleanup(
        agent: Any, session_id: str, seconds: int = 600
    ) -> None:
        """Schedule cleanup of a headless session after inactivity.

        Replaces the polling idle-timer + grace-period with a simple
        threading.Timer — no race conditions, no polling.
        Each call resets the timer (re-schedules cleanup).
        """
        global _cleanup_timers

        # Cancel existing timer for this session
        old_timer = _cleanup_timers.pop(session_id, None)
        if old_timer:
            old_timer.cancel()

        def _do_cleanup():
            _cleanup_timers.pop(session_id, None)
            try:
                from src.ii_agent.agents.session_registry import unregister_session
                sid_uuid = uuid.UUID(session_id)
                # Use headless factory cleanup if available (handles Pi process + workspace)
                _factory = getattr(agent, '_headless_factory', None)
                if _factory:
                    try:
                        _factory.cleanup(sid_uuid)
                    except Exception:
                        pass
                else:
                    # Manual cleanup: unregister + stop Pi
                    unregistered = unregister_session(sid_uuid)
                    if unregistered:
                        _pi = getattr(unregistered, 'pi_session', None)
                        if _pi:
                            try:
                                _pi.stop()
                            except Exception:
                                pass
                agent_name = getattr(agent, 'agent_name', 'unknown')
                logger.info(
                    "Cleanup timer: archived session %s ('%s') after %ds inactivity",
                    session_id[:8], agent_name, seconds,
                )
            except Exception as e:
                logger.warning("Cleanup timer failed for %s: %s", session_id[:8], e)

        timer = threading.Timer(seconds, _do_cleanup)
        timer.daemon = True
        timer.name = f"cleanup-{session_id[:8]}"
        timer.start()
        _cleanup_timers[session_id] = timer

    def _try_auto_wake(
        self, agent_name: str
    ) -> tuple[Optional[Any], Optional[str], Optional[str]]:
        """Attempt to auto-wake a sleeping agent from its DB definition.

        This is the ii-agent equivalent of OpenClaw's Gateway always-alive
        pattern: when an agent isn't in memory, we instantiate it on demand.

        Returns: (agent, session_id_str, error_message_or_none)
        """
        if not self._agent_manager:
            logger.debug("Auto-wake skipped: no agent_manager available")
            return None, None, None  # No error — just not available

        try:
            from src.ii_agent.agents.headless_factory import (
                HeadlessAgentFactory,
                find_agent_id_by_name,
            )

            # Look up agent in DB by name
            agent_id = find_agent_id_by_name(self._agent_manager, agent_name)
            if not agent_id:
                return None, None, None  # Not found in DB either

            # Dedup guard: a prior headless run for this agent may have died
            # while a request_approval was in-flight, leaving a "pending" row
            # that won't resolve until APPROVAL_TIMEOUT_SECONDS elapses.
            # Spawning a fresh agent now would re-run the entire workflow and
            # produce another duplicate artifact + another pending row.  Decline
            # until the prior request resolves.  Best-effort: a DB failure
            # falls through to the spawn (failing open preserves liveness).
            try:
                from datetime import datetime, timedelta
                from src.ii_agent.db.connection import get_session_factory
                from src.ii_agent.db.pg_models import PgApproval
                _dedup_cutoff = datetime.utcnow() - timedelta(minutes=5)
                with get_session_factory()() as _db:
                    _pending = (
                        _db.query(PgApproval)
                        .filter(
                            PgApproval.agent_id == agent_id,
                            PgApproval.status == "pending",
                            PgApproval.requested_at > _dedup_cutoff,
                        )
                        .order_by(PgApproval.requested_at.desc())
                        .first()
                    )
                    if _pending:
                        _desc = (_pending.action_description or "")[:120]
                        _aid = _pending.approval_id
                        logger.info(
                            "Auto-wake declined for '%s': pending approval %s "
                            "awaiting human decision (%s)",
                            agent_name, _aid, _desc,
                        )
                        return None, None, (
                            f"Agent '{agent_name}' has a pending approval "
                            f"(approval_id={_aid}) awaiting human decision: "
                            f"\"{_desc}\". Do not retry until the prior "
                            f"request resolves."
                        )
            except Exception as _dedup_err:
                logger.warning(
                    "Auto-wake dedup check failed for '%s' (proceeding to "
                    "spawn — fail open): %s", agent_name, _dedup_err,
                )

            # Prevent concurrent spawns of the same agent
            with _auto_wake_lock:
                # Re-check registry (another thread may have woken it)
                # Reuse warm headless sessions; skip stale ones.
                from src.ii_agent.agents.session_registry import (
                    get_session_type, is_session_warm, get_last_reply_age,
                )
                for sid, agent in self._session_registry.items():
                    display = self._get_agent_display_name(agent).lower()
                    display_ns = display.replace(" ", "")
                    name_ns = agent_name.lower().replace(" ", "")
                    if (agent_name.lower() in display or display in agent_name.lower()
                            or name_ns == display_ns):
                        if get_session_type(sid) == "headless":
                            if is_session_warm(sid):
                                _age = get_last_reply_age(sid)
                                logger.info(
                                    "Auto-wake re-check: reusing active headless session %s for '%s' (last reply %ds ago)",
                                    str(sid)[:8], agent_name,
                                    int(_age) if _age is not None else -1,
                                )
                                return agent, str(sid), None
                            else:
                                logger.info(
                                    "Auto-wake re-check: skipping stale headless %s for '%s'",
                                    str(sid)[:8], agent_name,
                                )
                                continue
                        return agent, str(sid), None

                # Clean up stale (non-warm) headless sessions of same agent before creating fresh
                from src.ii_agent.agents.session_registry import unregister_session
                _stale_sids = []
                for sid, agent in self._session_registry.items():
                    display = self._get_agent_display_name(agent).lower()
                    display_ns = display.replace(" ", "")
                    name_ns = agent_name.lower().replace(" ", "")
                    if ((agent_name.lower() in display or display in agent_name.lower()
                            or name_ns == display_ns)
                            and get_session_type(sid) == "headless"
                            and not is_session_warm(sid)):
                        _stale_sids.append(sid)
                for _stale in _stale_sids:
                    unregister_session(_stale)
                    logger.info("Auto-wake: cleaned up stale session %s before fresh spawn", str(_stale)[:8])

                # Create headless agent
                factory = HeadlessAgentFactory(self._agent_manager)
                agent, session_uuid = factory.create_headless_agent(
                    agent_id,
                    run_kind="auto_wake",
                    session_type="headless",
                    spawned_by=self._session_id,
                )

                # Fix (a) / BFF P1 (C2): propagate office context to the
                # spawned session. Without this, the spawned agent's bash
                # bridge (bridge.py:138) sees an empty _session_device_map
                # entry, so $OFFICE_DIR is empty, cwd is the headless
                # workspace, files land in the wrong place, and
                # request_approval fails with "no office context for this
                # session — cannot route to UI" (bridge.py:289). Once the
                # device_id is propagated, bridge auto-derives OFFICE_DIR
                # + cwd by scanning OFFICES_ROOT/<device>/* for an
                # office.json that contains this agent. Defensive: a
                # failure here must never break the spawn.
                try:
                    from src.ii_agent.server.state import (
                        _session_device_map,
                        _session_principal_map,
                    )
                    from src.ii_agent.server.auth import legacy_operator
                    _sender_dev = _session_device_map.get(self._session_id, "")
                    if _sender_dev:
                        _spawn_sid = str(session_uuid)
                        _session_device_map[_spawn_sid] = _sender_dev
                        _session_principal_map[_spawn_sid] = legacy_operator(_sender_dev)
                        logger.info(
                            "sessions_send: propagated office context to spawned "
                            "session %s (device=%s)", _spawn_sid[:8], _sender_dev,
                        )
                    else:
                        logger.warning(
                            "sessions_send: no device_id for sender session %s — "
                            "spawned agent will run without office context",
                            self._session_id[:8] if self._session_id else "?",
                        )
                except Exception as _ctx_err:
                    logger.warning(
                        "sessions_send: failed to propagate office context: %s",
                        _ctx_err,
                    )

                # Remove sessions_send from auto-woken agent's tools
                # to prevent it from trying to reply via sessions_send
                # (replies go through _reply_queue automatically)
                if hasattr(agent, 'tool_manager'):
                    try:
                        orig_tools = agent.tool_manager.get_tools()
                        filtered = [t for t in orig_tools if getattr(t, 'name', '') not in ('sessions_send', 'pi:sessions_send') and not getattr(t, 'name', '').endswith(':sessions_send')]
                        if len(filtered) < len(orig_tools):
                            agent.tool_manager._tools = filtered
                            # Flag for bridge guard — Pi-runner may still try to call
                            # sessions_send via HTTP bridge since it discovered the tool
                            # before we removed it. The bridge checks this flag.
                            agent._sessions_send_removed = True
                            logger.info("Removed sessions_send from auto-woken agent tools (bridge guard set)")
                    except Exception:
                        pass

                # Log detailed info about the woken agent
                _woke_tools = []
                if hasattr(agent, 'tool_manager'):
                    try:
                        _woke_tools = [getattr(t, 'name', type(t).__name__) for t in agent.tool_manager.get_tools()]
                    except Exception:
                        pass
                _woke_mcp = [t for t in _woke_tools if 'api' in t.lower() or 'banking' in t.lower() or 'invoke' in t.lower()]
                # Mark as auto-woken so anti-impatience guard knows to enforce minimum timeout
                agent._was_auto_woken = True

                logger.info(
                    "Auto-woke agent '%s' (id=%s, session=%s, runtime=%s, tools=%d, mcp_tools=%s)",
                    agent_name,
                    str(agent_id)[:8],
                    str(session_uuid)[:8],
                    type(agent).__name__,
                    len(_woke_tools),
                    _woke_mcp or "none",
                )

                # OpenClaw pattern: agent is returned to caller without a
                # background loop.  The caller invokes run_agent_step()
                # directly.  Cleanup happens via _schedule_session_cleanup().
                # Stash factory ref so cleanup timer can call factory.cleanup()
                agent._headless_factory = factory

                return agent, str(session_uuid), None

        except Exception as e:
            logger.error("Auto-wake failed for '%s': %s", agent_name, e)
            return None, None, (
                f"Failed to auto-wake agent '{agent_name}': {e}. "
                f"The agent definition may be misconfigured."
            )

    def _action_list(self, tool_input: Optional[dict] = None) -> ToolImplOutput:
        """List all active sessions (excluding self), with optional filtering.

        Feature #9 filters:
          - kinds: comma-separated session kinds (browser,headless,cron,hook)
          - activeMinutes: only sessions registered within the last N minutes
          - messageLimit: include up to N latest messages per session (max 20)
        """
        if tool_input is None:
            tool_input = {}

        # Extract Feature #9 filter parameters
        kinds_raw = tool_input.get("kinds", "")
        active_minutes = tool_input.get("activeMinutes")
        message_limit = tool_input.get("messageLimit", 0)
        if isinstance(message_limit, int):
            message_limit = max(0, min(message_limit, 20))
        else:
            message_limit = 0

        kind_set = None
        if kinds_raw:
            kind_set = {k.strip().lower() for k in kinds_raw.split(",") if k.strip()}

        from src.ii_agent.agents.session_registry import _session_types, _registered_at, get_spawn_parent

        logger.info(
            "sessions_send list: registry has %d entries, self_id='%s'",
            len(self._session_registry), self._session_id,
        )
        sessions = []
        now = time.time()
        for sid, agent in self._session_registry.items():
            sid_str = str(sid)
            display = self._get_agent_display_name(agent)
            logger.info(
                "  -> sid=%s name='%s' type=%s skip_self=%s",
                sid_str[:8], display, type(agent).__name__,
                sid_str == self._session_id,
            )
            if sid_str == self._session_id:
                continue

            # Feature #9: kinds filter
            if kind_set:
                session_type = _session_types.get(sid, "unknown").lower()
                if session_type not in kind_set:
                    continue

            # Feature #9: activeMinutes filter
            if active_minutes is not None and isinstance(active_minutes, (int, float)):
                registered_at = _registered_at.get(sid, 0)
                if now - registered_at > active_minutes * 60:
                    continue

            entry: Dict[str, Any] = {
                "session_id": sid_str,
                "agent_type": type(agent).__name__,
                "agent_name": display,
                "session_kind": _session_types.get(sid, "unknown"),
                "spawned_by": get_spawn_parent(sid_str),
            }

            # Feature #9: messageLimit — include recent messages if requested
            if message_limit > 0:
                pg_sid = getattr(agent, '_pg_session_id', None)
                if pg_sid and self._agent_manager:
                    try:
                        msgs = self._agent_manager.get_agent_messages(pg_sid)
                        # Take the last N messages
                        recent = msgs[-message_limit:] if len(msgs) > message_limit else msgs
                        entry["recent_messages"] = [
                            {"role": m.get("role", ""), "content": (m.get("content") or "")[:200]}
                            for m in recent
                        ]
                    except Exception:
                        pass

            sessions.append(entry)

        # ALWAYS include DB-registered agents available for auto-wake (filtered
        # to those not already shown as active sessions). Previously this was
        # gated behind `if not sessions`, which meant a caller with ANY active
        # peers could not see the full roster — the office's other defined
        # agents were invisible until they happened to be spawned. That broke
        # routing: e.g. RM saw {Meera, Form Builder, self} and never learned
        # that "Account Operations Agent" was available via auto-wake.
        db_agents_section = ""
        if self._agent_manager:
            try:
                all_defs = self._agent_manager.list_agents()
                # Names already present as active sessions — skip them so we
                # don't list the same agent twice.
                active_names = {s.get("agent_name") for s in sessions if s.get("agent_name")}
                logger.info(
                    "sessions_send list: DB has %d agents, sender_name='%s', active_names=%s",
                    len(all_defs), self._sender_name, sorted(active_names),
                )
                available = [
                    a for a in all_defs
                    if a.get("name")
                    and a.get("name") != self._sender_name
                    and a.get("name") not in active_names
                ]
                # Office scoping: when this tool was wired with an office
                # context, restrict the roster to agents that belong to this
                # office. Otherwise an agent in "Banking Ops" would see
                # agents from "Marketing", "Treasury" etc. — noise.
                if self._office_agent_ids is not None:
                    before = len(available)
                    available = [
                        a for a in available
                        if str(a.get("id", "")) in self._office_agent_ids
                    ]
                    logger.info(
                        "sessions_send list: office scoping (%s) trimmed roster %d → %d",
                        self._office_slug or "?", before, len(available),
                    )
                logger.info(
                    "sessions_send list: %d available after filtering self+active (%s)",
                    len(available),
                    [a.get("name") for a in available],
                )
                if available:
                    db_lines = [
                        "\nAvailable agents (not currently running — will auto-wake on send):\n"
                    ]
                    for a in available:
                        desc = a.get("description", "")
                        db_lines.append(
                            f"  * {a['name']}"
                            + (f" — {desc}" if desc else "")
                        )
                    db_lines.append(
                        f"\n{len(available)} agent(s) can be auto-woken. "
                        f"Use action='send' with agent_name to wake and message one."
                    )
                    db_agents_section = "\n".join(db_lines)
            except Exception as _list_err:
                logger.error("sessions_send list: DB query failed: %s", _list_err)

        if not sessions and not db_agents_section:
            logger.warning(
                "sessions_send list: returning 'no sessions' — agent_manager=%s",
                "present" if self._agent_manager else "NONE",
            )
            return ToolImplOutput(
                tool_output="No other active sessions found. Only your session is running.",
                tool_result_message="No other sessions",
            )
        if not sessions and db_agents_section:
            return ToolImplOutput(
                tool_output=(
                    "No other active sessions running.\n" + db_agents_section
                ),
                tool_result_message="No active sessions, but agents available for auto-wake",
            )

        lines = ["Active Agent Sessions:\n"]
        for s in sessions:
            spawned_line = f"    spawned_by: {s['spawned_by']}\n" if s.get('spawned_by') else ""
            lines.append(
                f"  * {s['agent_name']}\n"
                f"    session_id: {s['session_id']}\n"
                f"    runtime: {s['agent_type']}\n"
                f"    kind: {s.get('session_kind', 'unknown')}\n"
                f"{spawned_line}"
            )
            if s.get("recent_messages"):
                lines.append("    recent_messages:")
                for msg in s["recent_messages"]:
                    lines.append(f"      [{msg['role']}] {msg['content']}")
        lines.append(
            f"\n{len(sessions)} session(s) available. "
            f"Use action='send' with target_session_id or agent_name to message one."
        )

        # Gap #7: Redact potential credentials in session listing
        list_output = _redact_sensitive("\n".join(lines))
        return ToolImplOutput(
            tool_output=list_output,
            tool_result_message=f"{len(sessions)} active session(s)",
        )

    def _action_send(self, tool_input: dict) -> ToolImplOutput:
        """Send a message to a target session (by ID or agent name).

        Supports synchronous reply-back (OpenClaw timeoutSeconds):
        When timeout_seconds > 0, the sender blocks until the target
        agent replies or the timeout expires. Max 5 alternating turns.
        """
        message = tool_input.get("message")
        sender_label = tool_input.get("sender_label", self._sender_name)
        timeout_seconds = tool_input.get("timeout_seconds", 0)

        # Clamp timeout to [0, 600] — matching OpenClaw's agents.defaults.timeoutSeconds=600.
        # Pi agents need ~120-180s adaptive thinking + ~60s tool execution.
        if isinstance(timeout_seconds, (int, float)):
            timeout_seconds = max(0, min(timeout_seconds, 600))
        else:
            timeout_seconds = 0

        if not message:
            return ToolImplOutput(
                tool_output=json.dumps({"status": "error", "error": "'message' is required."}),
                tool_result_message="Missing message",
            )

        # ── Gap #1: Lane Isolation — reject if routing depth exceeded ──
        if self._current_routing_depth >= self.MAX_ROUTING_DEPTH:
            return ToolImplOutput(
                tool_output=json.dumps({
                    "status": "rejected",
                    "reason": "max_routing_depth_exceeded",
                    "depth": self._current_routing_depth,
                    "max": self.MAX_ROUTING_DEPTH,
                    "message": (
                        f"Circular routing detected: message has already been routed "
                        f"{self._current_routing_depth} times (max {self.MAX_ROUTING_DEPTH}). "
                        f"This prevents A→B→A→B infinite loops."
                    ),
                }),
                tool_result_message="Routing depth exceeded — circular loop prevented",
            )

        # Resolve target — supports both session_id and agent_name
        target_agent, target_id, error = self._resolve_target(tool_input)
        if error:
            return ToolImplOutput(
                tool_output=json.dumps({"status": "error", "error": error}),
                tool_result_message=error[:60],
            )
        if target_agent is None:
            return ToolImplOutput(
                tool_output=json.dumps({"status": "error", "error": "could not resolve target agent."}),
                tool_result_message="Target not resolved",
            )

        # ── Gap #2: Visibility / Access Control ──
        if self._visibility_mode != "all":
            blocked, block_reason = self._check_visibility(target_agent, target_id)
            if blocked:
                return ToolImplOutput(
                    tool_output=json.dumps({
                        "status": "forbidden",
                        "message": block_reason,
                    }),
                    tool_result_message=f"Blocked by visibility policy '{self._visibility_mode}'",
                )

        # ── Gap #7: Per-Agent A2A Policy ──
        target_display_for_policy = self._get_agent_display_name(target_agent)
        a2a_error = self._check_a2a_policy(target_display_for_policy, timeout_seconds)
        if a2a_error:
            return ToolImplOutput(
                tool_output=json.dumps({
                    "status": "policy_denied",
                    "message": a2a_error,
                }),
                tool_result_message=f"Blocked by A2A policy",
            )
        # Clamp timeout if A2A policy has max_timeout
        if self._a2a_policy and self._a2a_policy.get("max_timeout") is not None:
            policy_max = self._a2a_policy["max_timeout"]
            if isinstance(timeout_seconds, (int, float)) and timeout_seconds > policy_max:
                timeout_seconds = policy_max

        # Check if target has _pending_injections
        if not hasattr(target_agent, '_pending_injections'):
            return ToolImplOutput(
                tool_output=json.dumps({
                    "status": "error",
                    "error": (
                        f"target session '{target_id}' does not support message injection. "
                        f"The target agent type ({type(target_agent).__name__}) may not support inter-agent messaging."
                    ),
                }),
                tool_result_message="Target does not support messaging",
            )

        # ── Anti-impatience: block duplicate sends to same target ──
        # If we already have an in-flight send to this target that hasn't
        # timed out yet, reject the duplicate instead of confusing the target.
        with self._pending_sends_lock:
            if target_id in self._pending_sends:
                prev_ts, prev_timeout = self._pending_sends[target_id]
                elapsed_since_prev = time.time() - prev_ts
                # The previous send is still within its timeout window
                if elapsed_since_prev < (prev_timeout + 30):  # +30s grace for cleanup
                    remaining = (prev_timeout + 30) - elapsed_since_prev
                    target_display = self._get_agent_display_name(target_agent)
                    logger.info(
                        "Anti-impatience: blocking duplicate send to '%s' "
                        "(previous send %.0fs ago, still %.0fs remaining)",
                        target_display, elapsed_since_prev, remaining,
                    )
                    return ToolImplOutput(
                        tool_output=json.dumps({
                            "status": "duplicate_blocked",
                            "target_session_id": target_id,
                            "agent_name": target_display,
                            "message": (
                                f"You already sent a message to '{target_display}' "
                                f"{int(elapsed_since_prev)}s ago and it is STILL PROCESSING. "
                                f"Do NOT send another message — the target agent is working on your "
                                f"previous request. Wait for the reply. Sending duplicates wastes "
                                f"tokens and confuses the target agent. "
                                f"Estimated remaining wait: ~{int(remaining)}s."
                            ),
                        }),
                        tool_result_message=f"Duplicate blocked — '{target_display}' still processing",
                    )
                else:
                    # Previous send has expired, clean it up
                    del self._pending_sends[target_id]

        # ── Anti-impatience: enforce minimum timeout for auto-woken targets ──
        # OpenClaw uses 600s default. Pi adaptive thinking is unpredictable
        # (120s to 300s+) regardless of thinking level setting.
        # Match OpenClaw's 600s timeout to guarantee reply delivery.
        MIN_TIMEOUT_AUTO_WAKE = 600
        if timeout_seconds > 0 and timeout_seconds < MIN_TIMEOUT_AUTO_WAKE:
            if getattr(target_agent, '_was_auto_woken', False) is True:
                logger.info(
                    "Anti-impatience: raised timeout from %ds to %ds (minimum for auto-woken targets)",
                    timeout_seconds, MIN_TIMEOUT_AUTO_WAKE,
                )
                timeout_seconds = MIN_TIMEOUT_AUTO_WAKE

        # Feature #10: Sanitize message before sending
        sanitized_message = _sanitize_message(message)

        logger.info(
            "Inter-agent message sent: %s -> %s (%d chars, timeout=%s)",
            self._session_id[:8] if len(self._session_id) > 8 else self._session_id,
            target_id[:8] if len(target_id) > 8 else target_id,
            len(message),
            timeout_seconds,
        )

        # ── OpenClaw direct-call pattern ──────────────────────────
        # Instead of injecting into a queue and waiting for a reply,
        # call run_agent_step() directly — matches runAgentStep() in
        # openclaw/src/agents/tools/agent-step.ts
        from src.ii_agent.agents.headless_factory import run_agent_step

        # Build bootstrap prompt (OpenClaw extraSystemPrompt pattern)
        bootstrap_prompt = self._resolve_bootstrap_prompt(target_agent, sender_label)

        # Resolve display name early — used in instruction, error handlers, and return value
        target_display = self._get_agent_display_name(target_agent)

        # Build the instruction (first user turn)
        max_reply_turns = 5
        _sender_short = self._session_id[:8] if len(self._session_id) > 8 else self._session_id
        _target_short = target_id[:8] if len(target_id) > 8 else target_id
        instruction = (
            f"[Inter-Agent Message — Turn 1 of {max_reply_turns} from {sender_label}]\n"
            f"Agent-to-agent message context:\n"
            f"Requester: {sender_label} (session {_sender_short}).\n"
            f"Target: {target_display} (session {_target_short}).\n"
            f"Turn 1 of {max_reply_turns}.\n"
            f"EXECUTE the task using your tools. Read the relevant skill first, "
            f"then call the API. Your text response is automatically routed back.\n"
            f'If you want to end early, reply exactly "REPLY_SKIP".\n\n'
            f"Message: {sanitized_message}"
        )

        # Propagate routing depth
        target_agent._current_routing_depth = self._current_routing_depth + 1

        # Direct synchronous call — blocks until the agent finishes
        # (equivalent to OpenClaw's callGateway("agent") + agent.wait)
        try:
            reply_text = run_agent_step(
                target_agent,
                instruction,
                timeout_seconds=timeout_seconds,
                extra_system_prompt=bootstrap_prompt,
            )
        except Exception as e:
            logger.error("run_agent_step failed for '%s': %s", target_display, e)
            return ToolImplOutput(
                tool_output=json.dumps({"status": "error", "error": f"Agent step failed: {e}"}),
                tool_result_message=f"Agent step failed",
            )

        # Record activity for warm-session reuse
        try:
            from src.ii_agent.agents.session_registry import record_last_reply
            record_last_reply(uuid.UUID(target_id))
        except Exception:
            pass

        # Schedule cleanup timer (replaces idle loop + grace period)
        self._schedule_session_cleanup(target_agent, target_id, seconds=600)

        logger.info(
            "Pushed reply (%d chars) to sender %s",
            len(reply_text), _sender_short,
        )

        # Check for early-exit tokens
        ended_early = False
        if reply_text and (REPLY_SKIP_TOKEN in reply_text or ANNOUNCE_SKIP_TOKEN in reply_text):
            for skip_token in (REPLY_SKIP_TOKEN, ANNOUNCE_SKIP_TOKEN):
                reply_text = reply_text.replace(skip_token, "").strip()
            ended_early = True

        # Gap #7: Redact potential credentials before returning reply
        reply_text = _redact_sensitive(reply_text)
        # Feature #10: Sanitize reply before returning to caller
        reply_text = _sanitize_message(reply_text)

        # ── P6.d Option B — surface sub-agent reply on operator console ──
        # Emit a synthetic INTER_AGENT_MESSAGE event on the parent's bus.
        # office_chat.py's P6.c handler catches this and renders an
        # `agent_response_start`/`agent_response_end` bubble tagged
        # `_sub_agent: true`. Customer flow is unaffected (BFF filters
        # those frames). Failures must NEVER break the reply path.
        if self._event_bus is not None and reply_text:
            try:
                from src.ii_agent.core.event import EventType
                self._event_bus.emit_raw(
                    EventType.INTER_AGENT_MESSAGE,
                    {
                        "inter_agent_message": True,
                        "sender_label": target_display,
                        "sender_session_id": target_id,
                        "message": reply_text,
                        "expects_reply": False,
                    },
                )
            except Exception as _emit_err:
                logger.debug(
                    "P6.d: failed to emit synthetic IAM for %s: %s",
                    target_display, _emit_err,
                )

        # Build post-conversation announce context (OpenClaw parity)
        announce_text = _build_announce_context(
            original_message=message,
            target_agent_name=target_display,
            sender_label=sender_label,
            replies=[reply_text] if reply_text else [],
            ended_early=ended_early,
            sender_session_id=self._session_id,
            target_session_id=target_id,
        )

        # ── OpenClaw Async A2A Ping-Pong ──────────────────────────
        # Matches: openclaw/src/agents/tools/sessions-send-tool.a2a.ts
        # void runSessionsSendA2AFlow() — fire-and-forget pattern.
        #
        # The tool returns the target's FIRST reply immediately.
        # Multi-turn ping-pong runs asynchronously in the background
        # via _run_ping_pong_background().

        # Find the SENDER agent for the ping-pong loop
        _sender_agent = None
        _sender_sid = getattr(self, '_session_id', None) or str(self.session_id or '')
        if self._session_registry:
            for _sid, _ag in self._session_registry.items():
                if str(_sid) == _sender_sid:
                    _sender_agent = _ag
                    break

        # Guard: _supports_step_sessions is explicitly set to True on PiNativeAgent.
        # Using `is True` prevents MagicMock (which returns MagicMock for any attr) from triggering.
        # Also guard against nested ping-pong: step sessions share the parent's session_id,
        # so a step session calling sessions_send would trigger another ping-pong loop.
        _sender_in_pp = False
        with _active_ping_pong_lock:
            _sender_in_pp = _sender_sid in _active_ping_pong_sessions

        # Save initial reply for tool result (OpenClaw pattern)
        _initial_reply = reply_text

        # ── OpenClaw Async Ping-Pong ──────────────────────────────────
        # Fire-and-forget: ping-pong runs in background.
        # The tool result returns the TARGET's FIRST reply immediately.
        # The requester can route based on FORM_NEEDED/VALIDATED without waiting.

        if (
            reply_text
            and not ended_early
            and REPLY_SKIP_TOKEN not in reply_text
            and _sender_agent
            and getattr(_sender_agent, '_supports_step_sessions', False) is True
            and not _sender_in_pp  # Skip if already inside a ping-pong loop
        ):
            # Get websocket send function for announce step
            _ws_send = None
            if hasattr(self, '_websocket') and self._websocket:
                _ws_send = getattr(self._websocket, 'send_json', None)

            # Fire-and-forget: schedule async ping-pong
            try:
                _loop = asyncio.get_event_loop()
                _loop.create_task(_run_ping_pong_background(
                    sender_agent=_sender_agent,
                    target_agent=target_agent,
                    sender_label=self._sender_name or "Requester",
                    target_label=target_display,
                    initial_reply=reply_text,
                    message=message,
                    max_turns=5,
                    sender_sid=_sender_sid,
                    target_sid=target_id,
                    sender_name=self._sender_name or "",
                    websocket_send_fn=_ws_send,
                ))
                logger.info(
                    "A2A ping-pong scheduled in background (fire-and-forget) "
                    "for '%s' <-> '%s'",
                    self._sender_name, target_display,
                )
            except Exception as e:
                logger.warning("Failed to schedule async ping-pong: %s", e)

        reply_text = _initial_reply  # Always return the initial reply

        # Return plain text — NOT JSON.
        # The bridge wraps in {"output": value} and jsonResult() does JSON.stringify,
        # so if we return JSON here the model sees triple-encoded garbage.
        # OpenClaw returns plain text that the LLM can read directly.
        _output = f"[From: {target_display}]\n{reply_text}"

        return ToolImplOutput(
            tool_output=_output,
            tool_result_message=f"Reply received from {target_display}",
        )
