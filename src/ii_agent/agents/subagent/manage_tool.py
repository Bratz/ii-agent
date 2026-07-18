"""ManageSubagentsTool — list, inspect, and cancel sub-agents.

OpenClaw equivalent: subagents-tool.ts (list/kill/steer)
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput

from .registry import SubagentRegistry
from .types import SubagentStatus

logger = logging.getLogger(__name__)


class ManageSubagentsTool(LLMTool):
    """List, inspect, or cancel sub-agents spawned by this session.

    OpenClaw equivalent: ``subagents`` tool with list/kill actions.
    """

    name = "manage_subagents"

    description = (
        "Manage sub-agents spawned by this session. Actions:\n"
        "- 'list': Show all children and their statuses\n"
        "- 'get_result': Retrieve a completed sub-agent's full output\n"
        "- 'cancel': Stop a running sub-agent by its run_id"
    )

    input_schema = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["list", "get_result", "cancel"],
                "description": "The management action to perform",
            },
            "run_id": {
                "type": "string",
                "description": "Sub-agent run ID (required for cancel and get_result)",
            },
        },
        "required": ["action"],
    }

    def __init__(
        self,
        registry: SubagentRegistry,
        parent_session_id: str,
    ) -> None:
        self.registry = registry
        self.parent_session_id = parent_session_id

    def get_tool_start_message(self, tool_input: dict) -> str:
        action = tool_input.get("action", "")
        run_id = tool_input.get("run_id", "")
        if action == "list":
            return "Listing sub-agents"
        elif action == "cancel":
            return f"Cancelling sub-agent {run_id[:8]}..."
        elif action == "get_result":
            return f"Getting result for sub-agent {run_id[:8]}..."
        return f"Managing sub-agents: {action}"

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        action = tool_input["action"]
        run_id = tool_input.get("run_id")

        if action == "list":
            return self._action_list()
        elif action == "get_result":
            if not run_id:
                return ToolImplOutput(
                    tool_output="Error: run_id is required for get_result",
                    tool_result_message="Missing run_id",
                )
            return self._action_get_result(run_id)
        elif action == "cancel":
            if not run_id:
                return ToolImplOutput(
                    tool_output="Error: run_id is required for cancel",
                    tool_result_message="Missing run_id",
                )
            return self._action_cancel(run_id)
        else:
            return ToolImplOutput(
                tool_output=f"Unknown action: {action}",
                tool_result_message="Unknown action",
            )

    def _action_list(self) -> ToolImplOutput:
        """List all children for this session."""
        children = self.registry.get_children(self.parent_session_id)
        if not children:
            return ToolImplOutput(
                tool_output="No sub-agents have been spawned in this session.",
                tool_result_message="No sub-agents",
            )

        items = [run.to_dict() for run in children]
        summary = json.dumps(items, indent=2)

        # Stats
        running = sum(1 for r in children if r.status == SubagentStatus.RUNNING)
        completed = sum(1 for r in children if r.status == SubagentStatus.COMPLETED)
        failed = sum(1 for r in children if r.status == SubagentStatus.FAILED)

        return ToolImplOutput(
            tool_output=summary,
            tool_result_message=(
                f"{len(children)} sub-agents: "
                f"{running} running, {completed} completed, {failed} failed"
            ),
        )

    def _action_get_result(self, run_id: str) -> ToolImplOutput:
        """Get the full result of a completed sub-agent."""
        run = self.registry.get_run(run_id)
        if not run:
            return ToolImplOutput(
                tool_output=f"Sub-agent {run_id} not found.",
                tool_result_message="Not found",
            )
        if run.parent_session_id != self.parent_session_id:
            return ToolImplOutput(
                tool_output="Access denied: this sub-agent belongs to a different session.",
                tool_result_message="Access denied",
            )
        if run.status not in (SubagentStatus.COMPLETED, SubagentStatus.FAILED):
            return ToolImplOutput(
                tool_output=f"Sub-agent {run_id} is still {run.status.value}.",
                tool_result_message=f"Status: {run.status.value}",
            )

        if run.error:
            return ToolImplOutput(
                tool_output=f"Sub-agent failed with error:\n{run.error}",
                tool_result_message="Sub-agent failed",
            )

        return ToolImplOutput(
            tool_output=run.result or "(no output)",
            tool_result_message=f"Result from sub-agent {run_id[:8]}",
        )

    def _action_cancel(self, run_id: str) -> ToolImplOutput:
        """Cancel a running sub-agent."""
        run = self.registry.get_run(run_id)
        if not run:
            return ToolImplOutput(
                tool_output=f"Sub-agent {run_id} not found.",
                tool_result_message="Not found",
            )
        if run.parent_session_id != self.parent_session_id:
            return ToolImplOutput(
                tool_output="Access denied: this sub-agent belongs to a different session.",
                tool_result_message="Access denied",
            )

        cancelled = self.registry.cancel(run_id)
        if cancelled:
            logger.info("Sub-agent %s cancelled by parent", run_id)
            return ToolImplOutput(
                tool_output=f"Sub-agent {run_id} has been cancelled.",
                tool_result_message="Cancelled",
            )
        else:
            return ToolImplOutput(
                tool_output=(
                    f"Sub-agent {run_id} could not be cancelled "
                    f"(status: {run.status.value})."
                ),
                tool_result_message=f"Cannot cancel — {run.status.value}",
            )
