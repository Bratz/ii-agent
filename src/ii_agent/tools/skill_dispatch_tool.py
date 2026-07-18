"""Skill Dispatch Tool — direct tool invocation for skills with command-dispatch.

Ported from OpenClaw's command-dispatch pattern where a skill can declare:
  command-dispatch: tool
  command-tool: <tool_name>

When this is set, the skill can be invoked as a slash command (``/skill-name args``)
which bypasses LLM reasoning and dispatches directly to the named tool.

This creates a thin wrapper tool per dispatchable skill.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from src.ii_agent.tools.base import LLMTool, ToolImplOutput

logger = logging.getLogger(__name__)


class SkillDispatchTool(LLMTool):
    """A wrapper tool that dispatches a slash command directly to a target tool.

    Created dynamically for each skill that has ``command-dispatch: tool``.
    When invoked, it forwards the user's raw input to the target tool without
    LLM intermediation.

    Example SKILL.md frontmatter:
        ---
        name: quick-search
        description: Search the web instantly
        command-dispatch: tool
        command-tool: web_search
        command-arg-mode: raw
        ---

    This generates a tool named ``/quick-search`` that calls ``web_search``
    with the user's raw text as the query.
    """

    IS_SKILL_DISPATCH = True

    def __init__(
        self,
        skill_name: str,
        skill_description: str,
        target_tool_name: str,
        arg_mode: str = "raw",
        available_tools: Optional[List[LLMTool]] = None,
    ):
        self.skill_name = skill_name
        self.target_tool_name = target_tool_name
        self.arg_mode = arg_mode
        self._available_tools = available_tools or []

    @property
    def name(self) -> str:
        return f"skill_{self.skill_name.replace('-', '_')}"

    @property
    def description(self) -> str:
        return (
            f"Skill dispatch: directly invokes '{self.target_tool_name}' "
            f"with the provided input. Use this for /{self.skill_name} commands."
        )

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The raw command arguments to pass to the target tool.",
                },
            },
            "required": ["command"],
        }

    def _find_target_tool(self) -> Optional[LLMTool]:
        """Find the target tool by name in the available tools list."""
        for tool in self._available_tools:
            if getattr(tool, "name", "") == self.target_tool_name:
                return tool
        return None

    def run_impl(self, tool_input: Dict[str, Any]) -> ToolImplOutput:
        command = tool_input.get("command", "")

        target = self._find_target_tool()
        if not target:
            return ToolImplOutput(
                tool_output=f"Error: target tool '{self.target_tool_name}' not found. "
                f"Available tools: {[getattr(t, 'name', '?') for t in self._available_tools]}",
                tool_result_message=f"Tool '{self.target_tool_name}' not found",
            )

        # Build input for the target tool based on arg_mode
        if self.arg_mode == "raw":
            # Map raw text to the first string property of the target tool's schema
            target_schema = getattr(target, "input_schema", {})
            props = target_schema.get("properties", {})
            first_string_prop = None
            for prop_name, prop_def in props.items():
                if prop_def.get("type") == "string":
                    first_string_prop = prop_name
                    break

            if first_string_prop:
                target_input = {first_string_prop: command}
            else:
                # Fallback: try to parse as JSON
                try:
                    target_input = json.loads(command)
                except (json.JSONDecodeError, TypeError):
                    target_input = {"text": command}
        else:
            # Try JSON parse for structured args
            try:
                target_input = json.loads(command)
            except (json.JSONDecodeError, TypeError):
                target_input = {"text": command}

        try:
            result = target.run_impl(target_input)
            return ToolImplOutput(
                tool_output=result.tool_output,
                tool_result_message=f"/{self.skill_name} → {result.tool_result_message or 'done'}",
            )
        except Exception as e:
            return ToolImplOutput(
                tool_output=f"Error dispatching to '{self.target_tool_name}': {e}",
                tool_result_message=f"Dispatch error: {e}",
            )


def create_dispatch_tools_from_skills(
    skills: List[Dict[str, Any]],
    available_tools: List[LLMTool],
) -> List[SkillDispatchTool]:
    """Create dispatch tools for all skills with command-dispatch: tool.

    Args:
        skills: List of eligible skill dicts (from DB).
        available_tools: All tools available to the agent (for target lookup).

    Returns:
        List of SkillDispatchTool instances to add to the agent's tool list.
    """
    dispatch_tools: List[SkillDispatchTool] = []

    for skill in skills:
        invocation = skill.get("invocation_policy") or {}
        if isinstance(invocation, dict):
            # Skip skills where user invocation is explicitly disabled
            if invocation.get("user_invocable") is False:
                continue

            command_dispatch = invocation.get("command_dispatch") or invocation.get("commandDispatch")
            command_tool = invocation.get("command_tool") or invocation.get("commandTool")
            arg_mode = invocation.get("command_arg_mode") or invocation.get("commandArgMode") or "raw"

            if command_dispatch == "tool" and command_tool:
                tool = SkillDispatchTool(
                    skill_name=skill.get("name", "unnamed"),
                    skill_description=skill.get("description", ""),
                    target_tool_name=command_tool,
                    arg_mode=arg_mode,
                    available_tools=available_tools,
                )
                dispatch_tools.append(tool)
                logger.info(
                    "Created dispatch tool: /%s → %s (arg_mode=%s)",
                    skill.get("name"), command_tool, arg_mode,
                )

    return dispatch_tools
