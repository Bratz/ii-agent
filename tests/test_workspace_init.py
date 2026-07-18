"""Tests for WorkspaceManager — init_workspace, MEMORY.md I/O, bootstrap file loading.

Uses ``tmp_path`` pytest fixture for isolated filesystem tests (no DB needed).
Uses spec-loader to avoid triggering heavy dependency imports via __init__.py.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

# Load workspace_manager.py via spec loader (avoids src.ii_agent.__init__.py chain)
_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "src.ii_agent.utils.workspace_manager",
    _ROOT / "src" / "ii_agent" / "utils" / "workspace_manager.py",
)
_mod = importlib.util.module_from_spec(_spec)
sys.modules["src.ii_agent.utils.workspace_manager"] = _mod
_spec.loader.exec_module(_mod)

WorkspaceManager = _mod.WorkspaceManager
_MEMORY_MD_TEMPLATE = _mod._MEMORY_MD_TEMPLATE
_MAX_MEMORY_CHARS = _mod._MAX_MEMORY_CHARS
_MAX_BOOTSTRAP_FILE_CHARS = _mod._MAX_BOOTSTRAP_FILE_CHARS
_BOOTSTRAP_FILE_MAP = _mod._BOOTSTRAP_FILE_MAP


# ── init_workspace tests ─────────────────────────────────────────


class TestInitWorkspace:
    def test_creates_root_dir(self, tmp_path: Path):
        root = tmp_path / "workspace"
        wm = WorkspaceManager(root=root)
        wm.init_workspace()
        assert root.exists()
        assert root.is_dir()

    def test_creates_memory_subdir(self, tmp_path: Path):
        wm = WorkspaceManager(root=tmp_path)
        wm.init_workspace()
        assert (tmp_path / "memory").exists()
        assert (tmp_path / "memory").is_dir()

    def test_creates_memory_md(self, tmp_path: Path):
        wm = WorkspaceManager(root=tmp_path)
        wm.init_workspace()
        memory_md = tmp_path / "MEMORY.md"
        assert memory_md.exists()
        assert memory_md.read_text(encoding="utf-8") == _MEMORY_MD_TEMPLATE

    def test_idempotent(self, tmp_path: Path):
        """Calling init_workspace twice should not overwrite MEMORY.md."""
        wm = WorkspaceManager(root=tmp_path)
        wm.init_workspace()
        # Write custom content
        memory_md = tmp_path / "MEMORY.md"
        memory_md.write_text("Custom content", encoding="utf-8")
        # Call again — should NOT overwrite
        wm.init_workspace()
        assert memory_md.read_text(encoding="utf-8") == "Custom content"

    def test_preserves_existing_memory(self, tmp_path: Path):
        """If MEMORY.md already exists with content, it should not be touched."""
        memory_md = tmp_path / "MEMORY.md"
        memory_md.write_text("Important memories here", encoding="utf-8")
        wm = WorkspaceManager(root=tmp_path)
        wm.init_workspace()
        assert memory_md.read_text(encoding="utf-8") == "Important memories here"

    def test_preserves_existing_memory_dir(self, tmp_path: Path):
        """If memory/ dir already has files, they should not be touched."""
        (tmp_path / "memory").mkdir()
        (tmp_path / "memory" / "2026-03-09.md").write_text("daily note")
        wm = WorkspaceManager(root=tmp_path)
        wm.init_workspace()
        assert (tmp_path / "memory" / "2026-03-09.md").read_text() == "daily note"


# ── load_memory_md / save_memory_md tests ────────────────────────


class TestMemoryMdIO:
    def test_load_existing(self, tmp_path: Path):
        (tmp_path / "MEMORY.md").write_text("hello world", encoding="utf-8")
        wm = WorkspaceManager(root=tmp_path)
        assert wm.load_memory_md() == "hello world"

    def test_load_missing(self, tmp_path: Path):
        wm = WorkspaceManager(root=tmp_path)
        assert wm.load_memory_md() == ""

    def test_load_truncates(self, tmp_path: Path):
        """Files larger than _MAX_MEMORY_CHARS should be truncated."""
        big_content = "X" * (_MAX_MEMORY_CHARS + 5000)
        (tmp_path / "MEMORY.md").write_text(big_content, encoding="utf-8")
        wm = WorkspaceManager(root=tmp_path)
        result = wm.load_memory_md()
        assert len(result) <= _MAX_MEMORY_CHARS

    def test_save_writes_file(self, tmp_path: Path):
        wm = WorkspaceManager(root=tmp_path)
        wm.save_memory_md("new content")
        assert (tmp_path / "MEMORY.md").read_text(encoding="utf-8") == "new content"

    def test_save_overwrites(self, tmp_path: Path):
        (tmp_path / "MEMORY.md").write_text("old", encoding="utf-8")
        wm = WorkspaceManager(root=tmp_path)
        wm.save_memory_md("new")
        assert (tmp_path / "MEMORY.md").read_text(encoding="utf-8") == "new"

    def test_save_creates_file(self, tmp_path: Path):
        """save_memory_md should create MEMORY.md even if it doesn't exist."""
        wm = WorkspaceManager(root=tmp_path)
        wm.save_memory_md("created")
        assert (tmp_path / "MEMORY.md").exists()
        assert (tmp_path / "MEMORY.md").read_text(encoding="utf-8") == "created"


# ── load_bootstrap_files tests ───────────────────────────────────


class TestBootstrapFiles:
    def test_empty_workspace(self, tmp_path: Path):
        """No bootstrap files on disk → empty dict."""
        wm = WorkspaceManager(root=tmp_path)
        assert wm.load_bootstrap_files() == {}

    def test_partial_files(self, tmp_path: Path):
        """Only some bootstrap files exist."""
        (tmp_path / "USER.md").write_text("User info here", encoding="utf-8")
        (tmp_path / "HEARTBEAT.md").write_text("Check inbox", encoding="utf-8")
        wm = WorkspaceManager(root=tmp_path)
        result = wm.load_bootstrap_files()
        assert "user_md" in result
        assert result["user_md"] == "User info here"
        assert "heartbeat_md" in result
        assert result["heartbeat_md"] == "Check inbox"
        assert "bootstrap_md" not in result
        assert "agents_md" not in result
        assert "tools_md" not in result

    def test_all_files(self, tmp_path: Path):
        """All 5 bootstrap files exist."""
        for key, filename in _BOOTSTRAP_FILE_MAP.items():
            (tmp_path / filename).write_text(
                f"Content of {filename}", encoding="utf-8"
            )
        wm = WorkspaceManager(root=tmp_path)
        result = wm.load_bootstrap_files()
        assert len(result) == 5
        for key, filename in _BOOTSTRAP_FILE_MAP.items():
            assert key in result
            assert result[key] == f"Content of {filename}"

    def test_truncates_large_files(self, tmp_path: Path):
        """Bootstrap files larger than cap should be truncated."""
        big = "Y" * (_MAX_BOOTSTRAP_FILE_CHARS + 1000)
        (tmp_path / "USER.md").write_text(big, encoding="utf-8")
        wm = WorkspaceManager(root=tmp_path)
        result = wm.load_bootstrap_files()
        assert len(result["user_md"]) <= _MAX_BOOTSTRAP_FILE_CHARS

    def test_ignores_unrelated_files(self, tmp_path: Path):
        """Files not in the bootstrap mapping should be ignored."""
        (tmp_path / "README.md").write_text("readme", encoding="utf-8")
        (tmp_path / "NOTES.md").write_text("notes", encoding="utf-8")
        wm = WorkspaceManager(root=tmp_path)
        result = wm.load_bootstrap_files()
        assert result == {}

    def test_key_names_match_agent_builder(self, tmp_path: Path):
        """Result keys should match the keys used in agent_builder.py."""
        expected_keys = {"user_md", "bootstrap_md", "heartbeat_md", "agents_md", "tools_md"}
        assert set(_BOOTSTRAP_FILE_MAP.keys()) == expected_keys
