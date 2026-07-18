"""Sessions History — retrieve another session's transcript.

OpenClaw equivalent: sessions_history tool — lets one agent review
what another agent session has been discussing.

Parameters:
    target_session_id (required): Session UUID or use agent_name
    agent_name (optional): Target agent name (fuzzy match)
    limit (optional): Max messages to return (default 20, max 100)
    include_tools (optional): Include tool call/result messages (default false)
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, Optional

from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput

logger = logging.getLogger(__name__)


class SessionsHistoryTool(LLMTool):
    """Retrieve the conversation transcript of another active agent session.

    Use this to review what another agent has been working on before
    sending it a message or coordinating with it.
    """

    name = "sessions_history"

    description = (
        "Retrieve the conversation transcript of another active agent session. "
        "Use this to review what another agent has been working on before "
        "sending it a message or coordinating with it. "
        "Supports targeting by session_id or agent_name."
    )

    input_schema = {
        "type": "object",
        "properties": {
            "target_session_id": {
                "type": "string",
                "description": "UUID of the target session (use this OR agent_name)",
            },
            "agent_name": {
                "type": "string",
                "description": "Target agent name for fuzzy matching (e.g., 'Health Monitor')",
            },
            "limit": {
                "type": "integer",
                "description": "Maximum number of messages to return (default 20, max 100)",
            },
            "include_tools": {
                "type": "boolean",
                "description": "Include tool call/result messages (default false)",
            },
        },
        "required": [],
    }

    def __init__(
        self,
        session_id: str,
        session_registry: Dict[Any, Any],
        sender_name: str = "Agent",
    ) -> None:
        self._session_id = session_id
        self._session_registry = session_registry
        self._sender_name = sender_name

    def _get_agent_display_name(self, agent: Any) -> str:
        """Extract best display name for an agent (same logic as SessionsSendTool)."""
        # Priority 1: agent_name attribute (set from DB agent definition)
        name = getattr(agent, "agent_name", None)
        if name:
            return name
        # Priority 2: generic name attribute
        name = getattr(agent, "name", None)
        if name and name != "unknown":
            return name
        # Priority 3: identity from system prompt
        sp = getattr(agent, "system_prompt", "") or ""
        for line in sp.split("\n")[:10]:
            if "name" in line.lower() or "you are" in line.lower():
                return line.strip()[:80]
        return type(agent).__name__

    def _resolve_target(
        self, tool_input: dict
    ) -> tuple[Optional[Any], Optional[str], Optional[str]]:
        """Resolve target agent from session_id or agent_name.

        Returns: (agent, session_id_str, error_message)
        """
        target_id = tool_input.get("target_session_id")
        agent_name = (tool_input.get("agent_name") or "").strip()

        # Resolve by name if no session ID given
        if not target_id and agent_name:
            name_lower = agent_name.lower()
            for sid, agent in self._session_registry.items():
                sid_str = str(sid)
                if sid_str == self._session_id:
                    continue
                display = self._get_agent_display_name(agent).lower()
                if name_lower in display or display in name_lower:
                    return agent, sid_str, None
            return None, None, f"No active session found for agent '{agent_name}'."

        if not target_id:
            return None, None, "Either 'target_session_id' or 'agent_name' is required."

        # Resolve by session ID
        for sid, agent in self._session_registry.items():
            if str(sid) == target_id:
                return agent, target_id, None

        return None, None, f"Session '{target_id}' not found or no longer active."

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        target_agent, target_id, error = self._resolve_target(tool_input)
        if error:
            return ToolImplOutput(
                tool_output=f"Error: {error}",
                tool_result_message=error[:60],
            )

        limit = min(tool_input.get("limit", 20), 100)
        include_tools = tool_input.get("include_tools", False)

        # Get the target agent's message history
        history = getattr(target_agent, "history", None)
        if history is None:
            return ToolImplOutput(
                tool_output=f"Target session '{target_id}' has no accessible message history.",
                tool_result_message="No history available",
            )

        try:
            messages = history.get_messages_for_llm()
        except Exception as e:
            return ToolImplOutput(
                tool_output=f"Error reading history: {e}",
                tool_result_message="History read error",
            )

        # Format messages for output
        formatted = []
        agent_name = self._get_agent_display_name(target_agent)

        for msg_list in messages:
            # Each msg_list is a list of GeneralContentBlock (various types)
            if not isinstance(msg_list, (list, tuple)):
                # If it's a single block rather than a list, wrap it
                msg_list = [msg_list]

            for block in msg_list:
                # Convert block to dict for uniform handling
                if isinstance(block, dict):
                    block_dict = block
                elif hasattr(block, "__dict__"):
                    block_dict = block.__dict__
                else:
                    block_dict = {"text": str(block)}

                # Skip tool messages if not requested
                if not include_tools:
                    btype = block_dict.get("type", "")
                    if btype in ("tool_use", "tool_result", "tool_call"):
                        continue

                # Extract text content
                text = ""
                if "text" in block_dict:
                    text = block_dict["text"]
                elif "content" in block_dict:
                    content = block_dict["content"]
                    if isinstance(content, str):
                        text = content
                    elif isinstance(content, list):
                        text = " ".join(
                            item.get("text", "")
                            if isinstance(item, dict)
                            else str(item)
                            for item in content
                        )

                if text:
                    role_label = block_dict.get("role", "unknown")
                    formatted.append(f"[{role_label}] {text[:2000]}")

        # Apply limit (take last N messages)
        if len(formatted) > limit:
            formatted = formatted[-limit:]

        if not formatted:
            return ToolImplOutput(
                tool_output=f"Session '{target_id}' ({agent_name}) has no messages yet.",
                tool_result_message="Empty history",
            )

        header = (
            f"Transcript for '{agent_name}' (session {target_id[:8]}...) "
            f"— last {len(formatted)} messages:\n\n"
        )
        output = header + "\n---\n".join(formatted)

        # Truncate if very long
        if len(output) > 50000:
            output = output[:50000] + "\n\n... (transcript truncated at 50KB)"

        return ToolImplOutput(
            tool_output=output,
            tool_result_message=f"{len(formatted)} messages from {agent_name}",
        )
