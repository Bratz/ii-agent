"""Tests for DailyMemoryTool — filesystem-based daily notes.

Uses ``tmp_path`` pytest fixture for isolated filesystem tests (no DB needed).
Uses stub/spec-loader pattern to avoid heavy transitive dependencies
(same approach as test_email_tools.py).
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import types
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Optional

import pytest

# ── Bootstrap: stub heavy transitive deps ─────────────────────────
_ROOT = Path(__file__).resolve().parents[1]
_SRC = str(_ROOT / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

# Stub modules that daily_memory_tool.py imports transitively through
# src.ii_agent.tools.base → src.ii_agent.llm → anthropic/google/etc.
for _mod in (
    "src",
    "src.ii_agent",
    "src.ii_agent.tools",
    "src.ii_agent.tools.base",
    "src.ii_agent.llm",
    "src.ii_agent.llm.message_history",
):
    if _mod not in sys.modules:
        m = types.ModuleType(_mod)
        m.__path__ = []
        sys.modules[_mod] = m


# ── Minimal stubs for LLMTool and ToolImplOutput ──────────────────

@dataclass
class ToolImplOutput:
    tool_output: str = ""
    tool_display: str = ""
    aux_data: Dict[str, Any] = field(default_factory=dict)


class LLMTool(ABC):
    name: str = ""
    description: str = ""
    input_schema: dict = {}

    def __init__(self):
        pass

    @abstractmethod
    def run_impl(self, tool_input, message_history=None) -> ToolImplOutput:
        raise NotImplementedError


class MessageHistory:
    pass


# Inject stubs into the module system
sys.modules["src.ii_agent.tools.base"].LLMTool = LLMTool
sys.modules["src.ii_agent.tools.base"].ToolImplOutput = ToolImplOutput
sys.modules["src.ii_agent.llm.message_history"].MessageHistory = MessageHistory

# Load daily_memory_tool.py via spec loader (bypasses __init__.py chain)
spec = importlib.util.spec_from_file_location(
    "src.ii_agent.tools.memory.daily_memory_tool",
    _ROOT / "src" / "ii_agent" / "tools" / "memory" / "daily_memory_tool.py",
)
_daily_mod = importlib.util.module_from_spec(spec)
sys.modules["src.ii_agent.tools.memory.daily_memory_tool"] = _daily_mod
spec.loader.exec_module(_daily_mod)

DailyMemoryTool = _daily_mod.DailyMemoryTool


# ── Helpers ────────────────────────────────────────────────────────


def _run(tool, **kwargs) -> str:
    """Convenience: call run_impl and return the tool_output string."""
    result = tool.run_impl(kwargs)
    return result.tool_output


# ── Tool metadata ─────────────────────────────────────────────────


class TestToolMetadata:
    def test_name(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        assert tool.name == "daily_memory"

    def test_has_all_actions(self):
        schema = DailyMemoryTool.input_schema
        actions = schema["properties"]["action"]["enum"]
        assert set(actions) == {"append", "read", "read_file", "create", "list"}

    def test_action_is_required(self):
        assert "action" in DailyMemoryTool.input_schema["required"]


# ── Append action ─────────────────────────────────────────────────


class TestAppend:
    def test_creates_file(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="append", content="Started project work")

        today = date.today().isoformat()
        filepath = tmp_path / f"{today}.md"
        assert filepath.exists()
        text = filepath.read_text(encoding="utf-8")
        assert f"# {today}" in text
        assert "Started project work" in text
        assert "Recorded in" in result

    def test_with_slug(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="append", content="Team sync", slug="standup")

        today = date.today().isoformat()
        filepath = tmp_path / f"{today}-standup.md"
        assert filepath.exists()
        text = filepath.read_text(encoding="utf-8")
        assert "standup" in text
        assert "Team sync" in text

    def test_multiple_appends(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        _run(tool, action="append", content="Entry one")
        _run(tool, action="append", content="Entry two")

        today = date.today().isoformat()
        text = (tmp_path / f"{today}.md").read_text(encoding="utf-8")
        assert "Entry one" in text
        assert "Entry two" in text
        # Should have two list items
        assert text.count("- [") >= 2

    def test_timestamp_format(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        _run(tool, action="append", content="Test entry")

        today = date.today().isoformat()
        text = (tmp_path / f"{today}.md").read_text(encoding="utf-8")
        # Should contain HH:MM format
        assert re.search(r"\[\d{2}:\d{2}\]", text)

    def test_missing_content(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="append", content="")
        assert "Error" in result
        assert "'content' is required" in result

    def test_missing_content_key(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="append")
        assert "Error" in result


# ── Read action ───────────────────────────────────────────────────


class TestRead:
    def test_read_today(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        _run(tool, action="append", content="Hello world")
        result = _run(tool, action="read")
        assert "Hello world" in result

    def test_read_with_slug(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        _run(tool, action="append", content="Research notes", slug="research")
        result = _run(tool, action="read", slug="research")
        assert "Research notes" in result

    def test_read_empty(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="read")
        assert "No entries yet" in result


# ── Read_file action ──────────────────────────────────────────────


class TestReadFile:
    def test_read_specific(self, tmp_path: Path):
        (tmp_path / "2026-01-15.md").write_text(
            "# 2026-01-15\n\nOld notes\n", encoding="utf-8"
        )

        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="read_file", file="2026-01-15.md")
        assert "Old notes" in result

    def test_missing_file(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="read_file", file="nonexistent.md")
        assert "File not found" in result

    def test_path_traversal_blocked(self, tmp_path: Path):
        """Path traversal should be stripped — only filename used."""
        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="read_file", file="../../etc/passwd")
        # Should look for "passwd" in the memory dir, not traverse
        assert "File not found: passwd" in result

    def test_missing_filename(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="read_file", file="")
        assert "Error" in result

    def test_truncation(self, tmp_path: Path):
        """Files larger than 20KB should be truncated."""
        big_content = "A" * 25_000
        (tmp_path / "big.md").write_text(big_content, encoding="utf-8")

        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="read_file", file="big.md")
        assert len(result) <= 20_000


# ── Create action ─────────────────────────────────────────────────


class TestCreate:
    def test_creates_named_file(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="create", slug="meeting", content="Meeting notes here")

        today = date.today().isoformat()
        filepath = tmp_path / f"{today}-meeting.md"
        assert filepath.exists()
        text = filepath.read_text(encoding="utf-8")
        assert f"# {today}" in text
        assert "meeting" in text
        assert "Meeting notes here" in text
        assert "Created" in result

    def test_creates_without_content(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="create", slug="empty-note", content="")

        today = date.today().isoformat()
        filepath = tmp_path / f"{today}-empty-note.md"
        assert filepath.exists()
        assert "Created" in result

    def test_missing_slug(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="create", content="Some content")
        assert "Error" in result
        assert "'slug' is required" in result


# ── List action ───────────────────────────────────────────────────


class TestList:
    def test_list_empty(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="list")
        assert "No memory files yet" in result

    def test_list_files(self, tmp_path: Path):
        (tmp_path / "2026-03-09.md").write_text("# notes\n", encoding="utf-8")
        (tmp_path / "2026-03-08.md").write_text("# older\n", encoding="utf-8")
        (tmp_path / "2026-03-09-standup.md").write_text("# standup\n", encoding="utf-8")

        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="list")
        names = json.loads(result)
        assert len(names) == 3
        # Should be sorted descending (most recent first)
        assert names[0] >= names[1]

    def test_list_ignores_non_md(self, tmp_path: Path):
        (tmp_path / "2026-03-09.md").write_text("notes\n", encoding="utf-8")
        (tmp_path / "readme.txt").write_text("not markdown\n", encoding="utf-8")

        tool = DailyMemoryTool(memory_dir=tmp_path)
        names = json.loads(_run(tool, action="list"))
        assert len(names) == 1
        assert names[0] == "2026-03-09.md"


# ── Invalid action ────────────────────────────────────────────────


class TestInvalidAction:
    def test_unknown_action(self, tmp_path: Path):
        tool = DailyMemoryTool(memory_dir=tmp_path)
        result = _run(tool, action="delete")
        assert "Error" in result
        assert "Unknown action" in result


# ── Directory creation ────────────────────────────────────────────


class TestDirectoryCreation:
    def test_creates_dir_if_missing(self, tmp_path: Path):
        new_dir = tmp_path / "subdir" / "memory"
        assert not new_dir.exists()

        tool = DailyMemoryTool(memory_dir=new_dir)
        assert new_dir.exists()

    def test_works_with_existing_dir(self, tmp_path: Path):
        """Should not fail if directory already exists."""
        tool = DailyMemoryTool(memory_dir=tmp_path)
        assert tmp_path.exists()
