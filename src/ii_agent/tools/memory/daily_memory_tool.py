"""Daily memory tool — Markdown-file-based daily notes (OpenClaw memory/*.md).

Provides a ``daily_memory`` LLM tool that reads and writes date-keyed Markdown
files in a configurable ``memory/`` directory.  Entries persist across sessions
and are human-readable, git-versionable, and browsable in any text editor.

File naming:
  - ``{YYYY-MM-DD}.md``           — default daily file
  - ``{YYYY-MM-DD}-{slug}.md``    — topic-specific file

Actions:
  - ``append``   — add a timestamped entry to today's file
  - ``read``     — read today's file (or today-slug)
  - ``read_file``— read any file by name
  - ``create``   — create a new named file with initial content
  - ``list``     — list all memory files
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Optional

from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput

logger = logging.getLogger(__name__)

# Cap file reads at 20 KB to keep LLM context manageable
_MAX_READ_CHARS = 20_000


class DailyMemoryTool(LLMTool):
    """Read/write date-keyed Markdown files in a memory/ directory.

    Ported from OpenClaw's ``memory/*.md`` pattern.  Files are stored on the
    filesystem (not in a database) so they're human-readable, git-versionable,
    and browsable in VS Code or any file explorer.
    """

    name = "daily_memory"

    description = (
        "Record and retrieve date-keyed daily notes as Markdown files. "
        "Entries persist across sessions in the memory/ directory. "
        "Actions: 'append' (add to today's file), 'read' (read today), "
        "'read_file' (read specific file), 'create' (new named file), "
        "'list' (list all memory files)."
    )

    input_schema = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["append", "read", "read_file", "create", "list"],
                "description": (
                    "append: add timestamped entry to today's file; "
                    "read: read today's file; "
                    "read_file: read any file by name; "
                    "create: create new named file; "
                    "list: list all memory files"
                ),
            },
            "content": {
                "type": "string",
                "description": "Text to append or write (required for append/create)",
            },
            "slug": {
                "type": "string",
                "description": (
                    "Topic slug for named files (e.g. 'standup', 'research'). "
                    "Creates YYYY-MM-DD-{slug}.md instead of YYYY-MM-DD.md"
                ),
            },
            "file": {
                "type": "string",
                "description": (
                    "Filename to read (for read_file action, "
                    "e.g. '2026-03-08.md' or '2026-03-08-standup.md')"
                ),
            },
        },
        "required": ["action"],
    }

    def __init__(self, memory_dir: Path):
        self._dir = Path(memory_dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        logger.info("DailyMemoryTool initialised → %s", self._dir)

    # ------------------------------------------------------------------
    # Public LLMTool interface
    # ------------------------------------------------------------------

    def run_impl(
        self,
        tool_input: Dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        action = tool_input.get("action", "")
        content = tool_input.get("content", "")
        slug = tool_input.get("slug", "")
        filename = tool_input.get("file", "")

        try:
            if action == "append":
                return self._do_append(content, slug)
            elif action == "read":
                return self._do_read(slug)
            elif action == "read_file":
                return self._do_read_file(filename)
            elif action == "create":
                return self._do_create(content, slug)
            elif action == "list":
                return self._do_list()
            else:
                return ToolImplOutput(
                    f"Error: Unknown action '{action}'. "
                    "Valid actions: append, read, read_file, create, list.",
                    f"daily_memory: unknown action '{action}'",
                    {"success": False},
                )
        except Exception as e:
            logger.error("daily_memory %s failed: %s", action, e)
            return ToolImplOutput(
                f"daily_memory error: {e}",
                f"daily_memory {action} failed",
                {"success": False, "error": str(e)},
            )

    # ------------------------------------------------------------------
    # Action implementations
    # ------------------------------------------------------------------

    def _do_append(self, content: str, slug: str) -> ToolImplOutput:
        if not content.strip():
            return ToolImplOutput(
                "Error: 'content' is required for the append action.",
                "daily_memory append: missing content",
                {"success": False},
            )

        today = date.today().isoformat()
        filename = f"{today}-{slug}.md" if slug else f"{today}.md"
        filepath = self._dir / filename
        timestamp = datetime.now().strftime("%H:%M")
        entry = f"- [{timestamp}] {content}\n"

        if not filepath.exists():
            header = f"# {today}" + (f" \u2014 {slug}" if slug else "") + "\n\n"
            filepath.write_text(header + entry, encoding="utf-8")
        else:
            with filepath.open("a", encoding="utf-8") as f:
                f.write(entry)

        return ToolImplOutput(
            f"Recorded in {filename}: {entry.strip()}",
            f"daily_memory: appended to {filename}",
            {"success": True, "file": filename},
        )

    def _do_read(self, slug: str) -> ToolImplOutput:
        today = date.today().isoformat()
        filename = f"{today}-{slug}.md" if slug else f"{today}.md"
        filepath = self._dir / filename

        if filepath.exists():
            text = filepath.read_text(encoding="utf-8")[:_MAX_READ_CHARS]
            return ToolImplOutput(
                text,
                f"daily_memory: read {filename}",
                {"success": True, "file": filename},
            )

        return ToolImplOutput(
            f"No entries yet for {filename}.",
            f"daily_memory: {filename} not found",
            {"success": True, "file": filename, "empty": True},
        )

    def _do_read_file(self, filename: str) -> ToolImplOutput:
        if not filename.strip():
            return ToolImplOutput(
                "Error: 'file' is required for the read_file action.",
                "daily_memory read_file: missing filename",
                {"success": False},
            )

        # Safety: strip directory components to prevent path traversal
        safe = Path(filename).name
        filepath = self._dir / safe

        if filepath.exists():
            text = filepath.read_text(encoding="utf-8")[:_MAX_READ_CHARS]
            return ToolImplOutput(
                text,
                f"daily_memory: read {safe}",
                {"success": True, "file": safe},
            )

        return ToolImplOutput(
            f"File not found: {safe}",
            f"daily_memory: {safe} not found",
            {"success": False},
        )

    def _do_create(self, content: str, slug: str) -> ToolImplOutput:
        if not slug.strip():
            return ToolImplOutput(
                "Error: 'slug' is required for the create action "
                "(e.g. 'standup', 'research').",
                "daily_memory create: missing slug",
                {"success": False},
            )

        today = date.today().isoformat()
        filename = f"{today}-{slug}.md"
        filepath = self._dir / filename
        header = f"# {today} \u2014 {slug}\n\n"
        body = (content + "\n") if content else ""
        filepath.write_text(header + body, encoding="utf-8")

        return ToolImplOutput(
            f"Created {filename}",
            f"daily_memory: created {filename}",
            {"success": True, "file": filename},
        )

    def _do_list(self) -> ToolImplOutput:
        files = sorted(self._dir.glob("*.md"), reverse=True)
        if not files:
            return ToolImplOutput(
                "No memory files yet.",
                "daily_memory: no files",
                {"success": True, "count": 0},
            )

        names = [f.name for f in files[:50]]
        return ToolImplOutput(
            json.dumps(names),
            f"daily_memory: listed {len(names)} files",
            {"success": True, "count": len(names)},
        )
