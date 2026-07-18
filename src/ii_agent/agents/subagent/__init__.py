"""Sub-agent spawning system — OpenClaw-style agent-within-agent.

Ports OpenClaw's ``sessions_spawn`` + ``subagents`` tools to ii-agent.
Sub-agents are in-process AnthropicFC instances with isolated context
but shared workspace and LLM client.
"""

from .types import SubagentRun, SubagentStatus, MAX_SPAWN_DEPTH, MAX_CHILDREN_PER_PARENT
from .registry import SubagentRegistry
from .spawn_tool import SpawnSubagentTool
from .manage_tool import ManageSubagentsTool

__all__ = [
    "SubagentRun",
    "SubagentStatus",
    "SubagentRegistry",
    "SpawnSubagentTool",
    "ManageSubagentsTool",
    "MAX_SPAWN_DEPTH",
    "MAX_CHILDREN_PER_PARENT",
]
