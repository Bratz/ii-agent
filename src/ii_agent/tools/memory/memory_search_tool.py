"""Memory search tool — ported from OpenClaw's src/agents/tools/memory-tool.ts.

Provides semantic search over MEMORY.md (scratchpad), episodic memories,
and conversation history using the hybrid search engine (pgvector + FTS).

Matches OpenClaw's ``memory_search`` tool contract:
- Mandatory recall step before answering questions about prior work
- Returns snippets with path + line numbers
- Supports maxResults and minScore parameters
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput

if TYPE_CHECKING:
    from src.ii_agent.memory.search import MemorySearchManager

logger = logging.getLogger(__name__)


class MemorySearchTool(LLMTool):
    """Semantic search over persistent memory.

    Ported from OpenClaw ``createMemorySearchTool`` (memory-tool.ts:40-99).

    Uses the hybrid search engine to search across:
    - Scratchpad (MEMORY.md equivalent)
    - Episodic memories (pgvector embeddings)
    - Conversation messages (PostgreSQL FTS)
    """

    name = "memory_search"

    description = (
        "Mandatory recall step: semantically search persistent memory "
        "(scratchpad, episodic memories, conversation history, and shared "
        "office memory if in an office) before answering questions about "
        "prior work, decisions, dates, people, preferences, or todos. "
        "Returns top snippets with path + lines. Results from shared office "
        "memory are marked with source='office_memory'. "
        "Always use this tool BEFORE answering from memory."
    )

    input_schema = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "The search query — describe what you're looking for",
            },
            "maxResults": {
                "type": "integer",
                "description": "Maximum number of results to return (default 10)",
            },
            "minScore": {
                "type": "number",
                "description": "Minimum relevance score threshold (0.0-1.0, default 0.0)",
            },
        },
        "required": ["query"],
    }

    def __init__(
        self,
        search_manager: "MemorySearchManager",
        session_id: Optional[uuid.UUID] = None,
    ):
        self._manager = search_manager
        self._session_id = session_id

    def run_impl(
        self,
        tool_input: Dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        query = tool_input.get("query", "")
        max_results = tool_input.get("maxResults", 10)
        min_score = tool_input.get("minScore", 0.0)

        if not query.strip():
            return ToolImplOutput(
                json.dumps({"results": [], "error": "Empty query"}),
                "Memory search: empty query",
                {"success": False},
            )

        try:
            results = self._manager.search(
                query,
                session_id=self._session_id,
                max_results=max_results,
                min_score=min_score,
            )

            result_dicts = [r.to_dict() for r in results]

            # Format citations — ported from memory-tool.ts:150-167
            for r in result_dicts:
                line_range = (
                    f"#L{r['start_line']}"
                    if r["start_line"] == r["end_line"]
                    else f"#L{r['start_line']}-L{r['end_line']}"
                )
                r["citation"] = f"{r['path']}{line_range}"

            response = {
                "results": result_dicts,
                "count": len(result_dicts),
                "query": query,
            }

            return ToolImplOutput(
                json.dumps(response, default=str),
                f"Memory search: {len(result_dicts)} results for '{query}'",
                {"success": True, "count": len(result_dicts)},
            )

        except Exception as e:
            logger.error("Memory search failed: %s", e)
            # Ported from memory-tool.ts:195-212
            error_msg = str(e)
            is_quota_error = any(
                kw in error_msg.lower()
                for kw in ("insufficient_quota", "quota", "429")
            )
            warning = (
                "Memory search is unavailable because the embedding provider "
                "quota is exhausted."
                if is_quota_error
                else "Memory search is unavailable due to an error."
            )

            response = {
                "results": [],
                "disabled": True,
                "unavailable": True,
                "error": error_msg,
                "warning": warning,
            }

            return ToolImplOutput(
                json.dumps(response),
                f"Memory search failed: {error_msg}",
                {"success": False},
            )


class MemoryGetTool(LLMTool):
    """Read memory content by path with optional line range.

    Ported from OpenClaw ``createMemoryGetTool`` (memory-tool.ts:101-140).

    Use after memory_search to pull only the needed lines and keep
    context small.
    """

    name = "memory_get"

    description = (
        "Safe snippet read from persistent memory with optional line range. "
        "Use after memory_search to pull only the needed lines and keep "
        "context small. Paths: 'MEMORY.md' for scratchpad, "
        "'conversation/*' for chat history, "
        "'memory/*.md' for personal daily memory files, "
        "'office_memory/*.md' for shared office memory files."
    )

    input_schema = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Path to read (e.g. 'MEMORY.md', 'conversation/user')",
            },
            "from": {
                "type": "integer",
                "description": "Starting line number (1-indexed)",
            },
            "lines": {
                "type": "integer",
                "description": "Number of lines to read",
            },
        },
        "required": ["path"],
    }

    def __init__(
        self,
        search_manager: "MemorySearchManager",
        session_id: Optional[uuid.UUID] = None,
    ):
        self._manager = search_manager
        self._session_id = session_id

    def run_impl(
        self,
        tool_input: Dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        rel_path = tool_input.get("path", "")
        from_line = tool_input.get("from")
        line_count = tool_input.get("lines")

        if not rel_path.strip():
            return ToolImplOutput(
                json.dumps({"path": "", "text": "", "error": "Empty path"}),
                "Memory get: empty path",
                {"success": False},
            )

        try:
            result = self._manager.read_file(
                rel_path,
                session_id=self._session_id,
                from_line=from_line,
                lines=line_count,
            )

            return ToolImplOutput(
                json.dumps(result, default=str),
                f"Memory get: read {rel_path}",
                {"success": True},
            )

        except Exception as e:
            logger.error("Memory get failed: %s", e)
            response = {
                "path": rel_path,
                "text": "",
                "disabled": True,
                "error": str(e),
            }
            return ToolImplOutput(
                json.dumps(response),
                f"Memory get failed: {e}",
                {"success": False},
            )
