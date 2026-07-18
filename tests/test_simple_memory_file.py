"""Tests for SimpleMemoryTool's file-backed persistence (MEMORY.md dual-write).

Uses ``tmp_path`` pytest fixture for isolated filesystem tests.
Uses spec-loader to avoid triggering heavy dependency imports.
"""

from __future__ import annotations

import importlib.util
import sys
import types
import uuid
from pathlib import Path

import pytest

# ── Stub heavy transitive deps that simple_memory.py's import chain pulls ──
# simple_memory.py → src.ii_agent.llm.message_history → ...
# simple_memory.py → src.ii_agent.tools.base → ...
# We need minimal stubs so the spec-loader can resolve these.

_ROOT = Path(__file__).resolve().parents[1]

# Stub src.ii_agent.llm.message_history
_llm_pkg = types.ModuleType("src.ii_agent.llm")
_llm_pkg.__path__ = [str(_ROOT / "src" / "ii_agent" / "llm")]
sys.modules.setdefault("src.ii_agent.llm", _llm_pkg)

_mh_mod = types.ModuleType("src.ii_agent.llm.message_history")


class _StubMessageHistory:
    pass


_mh_mod.MessageHistory = _StubMessageHistory
sys.modules.setdefault("src.ii_agent.llm.message_history", _mh_mod)

# Stub src.ii_agent.tools.base
_tools_pkg = types.ModuleType("src.ii_agent.tools")
_tools_pkg.__path__ = [str(_ROOT / "src" / "ii_agent" / "tools")]
sys.modules.setdefault("src.ii_agent.tools", _tools_pkg)

_tools_base = types.ModuleType("src.ii_agent.tools.base")


class _StubLLMTool:
    name = ""
    description = ""
    input_schema = {}


class _StubToolImplOutput:
    def __init__(self, tool_output="", tool_result_message="", auxiliary_data=None):
        self.tool_output = tool_output
        self.tool_result_message = tool_result_message
        self.auxiliary_data = auxiliary_data or {}


_tools_base.LLMTool = _StubLLMTool
_tools_base.ToolImplOutput = _StubToolImplOutput
sys.modules.setdefault("src.ii_agent.tools.base", _tools_base)

# Now load simple_memory via spec-loader
_spec = importlib.util.spec_from_file_location(
    "src.ii_agent.tools.memory.simple_memory",
    _ROOT / "src" / "ii_agent" / "tools" / "memory" / "simple_memory.py",
)
_mod = importlib.util.module_from_spec(_spec)
sys.modules["src.ii_agent.tools.memory.simple_memory"] = _mod
_spec.loader.exec_module(_mod)

SimpleMemoryTool = _mod.SimpleMemoryTool


# ── Fake MemoryManager for testing DB dual-write ─────────────────


class FakeMemoryManager:
    """Minimal mock that tracks set_scratchpad / get_scratchpad calls."""

    def __init__(self, initial: str = ""):
        self._scratchpad: dict[uuid.UUID, str] = {}
        self._initial = initial

    def get_scratchpad(self, session_id: uuid.UUID) -> str:
        return self._scratchpad.get(session_id, self._initial)

    def set_scratchpad(self, session_id: uuid.UUID, text: str) -> None:
        self._scratchpad[session_id] = text


# ── File-backed persistence tests ────────────────────────────────


class TestFileInit:
    def test_loads_from_file(self, tmp_path: Path):
        """Existing MEMORY.md content should be loaded on init."""
        mem_file = tmp_path / "MEMORY.md"
        mem_file.write_text("Hello from file", encoding="utf-8")
        tool = SimpleMemoryTool(memory_file=mem_file)
        assert tool.full_memory == "Hello from file"

    def test_prefers_file_over_db(self, tmp_path: Path):
        """File content takes precedence over DB scratchpad."""
        mem_file = tmp_path / "MEMORY.md"
        mem_file.write_text("File content", encoding="utf-8")
        fake_mm = FakeMemoryManager(initial="DB content")
        sid = uuid.uuid4()
        tool = SimpleMemoryTool(
            memory_manager=fake_mm, session_id=sid, memory_file=mem_file
        )
        assert tool.full_memory == "File content"

    def test_falls_back_to_db(self, tmp_path: Path):
        """If no file, should load from DB."""
        fake_mm = FakeMemoryManager(initial="DB scratchpad")
        sid = uuid.uuid4()
        tool = SimpleMemoryTool(memory_manager=fake_mm, session_id=sid)
        assert tool.full_memory == "DB scratchpad"

    def test_no_file_no_db(self):
        """With no file and no DB, starts with empty memory."""
        tool = SimpleMemoryTool()
        assert tool.full_memory == ""

    def test_file_missing_falls_back_to_db(self, tmp_path: Path):
        """If memory_file path is set but file doesn't exist, falls back to DB."""
        mem_file = tmp_path / "MEMORY.md"
        # Don't create the file
        fake_mm = FakeMemoryManager(initial="DB value")
        sid = uuid.uuid4()
        tool = SimpleMemoryTool(
            memory_manager=fake_mm, session_id=sid, memory_file=mem_file
        )
        assert tool.full_memory == "DB value"

    def test_large_file_truncated(self, tmp_path: Path):
        """Files larger than 50K chars should be truncated."""
        mem_file = tmp_path / "MEMORY.md"
        big = "X" * 60_000
        mem_file.write_text(big, encoding="utf-8")
        tool = SimpleMemoryTool(memory_file=mem_file)
        assert len(tool.full_memory) <= 50_000


class TestFilePersistence:
    def test_write_persists_to_file(self, tmp_path: Path):
        """Write action should save content to MEMORY.md."""
        mem_file = tmp_path / "MEMORY.md"
        mem_file.write_text("", encoding="utf-8")
        tool = SimpleMemoryTool(memory_file=mem_file)
        tool.run_impl({"action": "write", "content": "New content"})
        assert mem_file.read_text(encoding="utf-8") == "New content"

    def test_write_persists_to_db(self, tmp_path: Path):
        """Write action should also save to DB (dual-write)."""
        mem_file = tmp_path / "MEMORY.md"
        mem_file.write_text("", encoding="utf-8")
        fake_mm = FakeMemoryManager()
        sid = uuid.uuid4()
        tool = SimpleMemoryTool(
            memory_manager=fake_mm, session_id=sid, memory_file=mem_file
        )
        tool.run_impl({"action": "write", "content": "Dual write test"})
        # Check file
        assert mem_file.read_text(encoding="utf-8") == "Dual write test"
        # Check DB
        assert fake_mm.get_scratchpad(sid) == "Dual write test"

    def test_edit_persists_to_file(self, tmp_path: Path):
        """Edit action should save updated content to MEMORY.md."""
        mem_file = tmp_path / "MEMORY.md"
        mem_file.write_text("hello world", encoding="utf-8")
        tool = SimpleMemoryTool(memory_file=mem_file)
        tool.run_impl(
            {"action": "edit", "old_string": "world", "new_string": "planet"}
        )
        assert mem_file.read_text(encoding="utf-8") == "hello planet"

    def test_read_returns_file_content(self, tmp_path: Path):
        """Read action should return the content loaded from file."""
        mem_file = tmp_path / "MEMORY.md"
        mem_file.write_text("file memories", encoding="utf-8")
        tool = SimpleMemoryTool(memory_file=mem_file)
        result = tool.run_impl({"action": "read"})
        assert result.tool_output == "file memories"


class TestCrossSession:
    def test_file_survives_session_reset(self, tmp_path: Path):
        """Creating a new tool instance should read from the file written by previous instance."""
        mem_file = tmp_path / "MEMORY.md"
        mem_file.write_text("", encoding="utf-8")

        # Session 1: write content
        tool1 = SimpleMemoryTool(memory_file=mem_file)
        tool1.run_impl({"action": "write", "content": "Remember: React 19"})

        # Session 2: new instance should see the content
        tool2 = SimpleMemoryTool(memory_file=mem_file)
        assert tool2.full_memory == "Remember: React 19"

    def test_cross_session_with_different_session_ids(self, tmp_path: Path):
        """Different session IDs share the same file, so content persists."""
        mem_file = tmp_path / "MEMORY.md"
        mem_file.write_text("", encoding="utf-8")

        sid1 = uuid.uuid4()
        sid2 = uuid.uuid4()
        fake_mm = FakeMemoryManager()

        # Session 1
        tool1 = SimpleMemoryTool(
            memory_manager=fake_mm, session_id=sid1, memory_file=mem_file
        )
        tool1.run_impl(
            {"action": "write", "content": "Cross-session data"}
        )

        # Session 2 — different session_id, same file
        tool2 = SimpleMemoryTool(
            memory_manager=fake_mm, session_id=sid2, memory_file=mem_file
        )
        assert tool2.full_memory == "Cross-session data"


class TestFileErrorHandling:
    def test_file_write_error_doesnt_crash(self, tmp_path: Path):
        """If file write fails, tool should still work (DB fallback)."""
        mem_file = tmp_path / "nonexistent_dir" / "MEMORY.md"
        # Don't create parent dir → write will fail
        fake_mm = FakeMemoryManager()
        sid = uuid.uuid4()
        tool = SimpleMemoryTool(
            memory_manager=fake_mm, session_id=sid, memory_file=mem_file
        )
        # Write should not raise, even though file write fails
        result = tool.run_impl({"action": "write", "content": "test"})
        assert "successfully" in result.tool_output.lower() or "updated" in result.tool_output.lower()
        # DB should still have the content
        assert fake_mm.get_scratchpad(sid) == "test"

    def test_no_memory_file_is_backward_compatible(self):
        """Without memory_file param, tool should work as before (DB-only)."""
        fake_mm = FakeMemoryManager(initial="DB content")
        sid = uuid.uuid4()
        tool = SimpleMemoryTool(memory_manager=fake_mm, session_id=sid)
        assert tool.full_memory == "DB content"
        tool.run_impl({"action": "write", "content": "Updated"})
        assert fake_mm.get_scratchpad(sid) == "Updated"
