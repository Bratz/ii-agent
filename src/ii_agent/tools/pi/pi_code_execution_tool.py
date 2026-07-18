"""Pi Code Execution Tool — LLMTool that delegates coding tasks to Pi.

When ii-agent's LLM decides a coding task is needed (writing, editing,
debugging, running tests), it calls this tool.  The tool delegates to
Pi via the PiSession RPC subprocess.  Pi runs autonomously with its
own LLM and built-in tools (Read, Write, Edit, Bash, Grep, Find), then
returns a structured summary to ii-agent.

This is an **agent-within-agent** pattern — similar to how OpenClaw
embeds Pi as its core coding engine.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Optional

from src.ii_agent.core.event import RealtimeEvent, EventType
from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput
from src.ii_agent.tools.pi.pi_session import PiSession

logger = logging.getLogger(__name__)


class PiCodeExecutionTool(LLMTool):
    """Delegate coding tasks to Pi, an autonomous coding agent.

    Pi has its own Read, Write, Edit, Bash, Grep, and Find tools.
    It makes its own LLM calls internally — describe the task clearly
    and it will execute autonomously, then return results.
    """

    name = "pi_code_execution"

    description = (
        "Delegate a coding task to Pi, an autonomous coding agent with "
        "Read, Write, Edit, Bash, Grep, and Find tools. Use this when you "
        "need to write new code, edit existing files, debug issues, run "
        "tests, refactor, or perform any multi-step coding task. Pi uses "
        "its own LLM internally — provide a clear task description and "
        "Pi will execute it autonomously and return the results. "
        "Note: Pi makes its own API calls which incur additional cost."
    )

    input_schema = {
        "type": "object",
        "properties": {
            "task": {
                "type": "string",
                "description": (
                    "A clear, detailed description of the coding task for Pi "
                    "to execute. Include file paths, expected behaviour, and "
                    "any constraints. The more detail you provide, the better "
                    "Pi can execute the task."
                ),
            },
            "working_directory": {
                "type": "string",
                "description": (
                    "Optional subdirectory within the workspace to use as "
                    "working directory. Defaults to workspace root."
                ),
            },
        },
        "required": ["task"],
    }

    def __init__(
        self,
        pi_session: PiSession,
        message_queue: Optional[asyncio.Queue] = None,
    ):
        self.pi_session = pi_session
        self._message_queue = message_queue

    def get_tool_start_message(self, tool_input: dict) -> str:
        task = tool_input.get("task", "")
        preview = task[:100] + "..." if len(task) > 100 else task
        return f"Delegating to Pi coding agent: {preview}"

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        """Execute a coding task via Pi RPC.

        1. Emit a TOOL_CALL event so the frontend shows activity.
        2. Send the task to Pi via ``pi_session.send_prompt()``.
        3. Collect and format Pi's results.
        4. Return a summary string to ii-agent's LLM.
        """
        task = tool_input["task"]
        working_dir = tool_input.get("working_directory")

        # Emit progress event to frontend
        self._emit_event(EventType.TOOL_CALL, {
            "tool_name": self.name,
            "status": "delegating_to_pi",
            "task_preview": task[:200],
        })

        # Optionally adjust working directory
        if working_dir:
            full_task = (
                f"Working directory: {working_dir}\n\n"
                f"Task: {task}"
            )
        else:
            full_task = task

        try:
            result = self.pi_session.send_prompt(full_task)
        except RuntimeError as e:
            error_msg = str(e)
            logger.error("Pi execution failed: %s", error_msg)
            self._emit_event(EventType.TOOL_RESULT, {
                "tool_name": self.name,
                "success": False,
                "error": error_msg,
            })
            return ToolImplOutput(
                tool_output=f"Pi code execution failed: {error_msg}",
                tool_result_message="Pi error",
            )

        # Format summary for ii-agent's LLM
        summary = result.summary()

        # Log results
        logger.info(
            "Pi completed: success=%s, files_modified=%d, tool_calls=%d",
            result.success,
            len(result.files_modified),
            len(result.tool_calls),
        )

        # Emit completion event
        self._emit_event(EventType.TOOL_RESULT, {
            "tool_name": self.name,
            "success": result.success,
            "files_modified": result.files_modified,
            "tool_calls_count": len(result.tool_calls),
        })

        return ToolImplOutput(
            tool_output=summary,
            tool_result_message=(
                f"Pi {'completed' if result.success else 'failed'}: "
                f"{len(result.files_modified)} files modified, "
                f"{len(result.tool_calls)} tool calls"
            ),
            auxiliary_data={
                "files_modified": result.files_modified,
                "tool_calls_count": len(result.tool_calls),
                "pi_success": result.success,
            },
        )

    def _emit_event(self, event_type: EventType, content: dict) -> None:
        """Emit a RealtimeEvent to the frontend via message_queue."""
        if self._message_queue is not None:
            try:
                self._message_queue.put_nowait(
                    RealtimeEvent(type=event_type, content=content)
                )
            except Exception:
                pass  # Non-critical — don't break tool execution
