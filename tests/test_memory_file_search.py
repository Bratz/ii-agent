"""Tests for MemoryFileSearch — filesystem-based keyword search over memory/*.md.

Uses ``tmp_path`` pytest fixture for isolated filesystem tests (no DB needed).
Uses spec-loader to avoid triggering heavy dependency imports.
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import datetime
from pathlib import Path

import pytest

# Load file_search.py via spec loader (avoids src.ii_agent.__init__.py chain)
_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "src.ii_agent.memory.file_search",
    _ROOT / "src" / "ii_agent" / "memory" / "file_search.py",
)
_mod = importlib.util.module_from_spec(_spec)
sys.modules["src.ii_agent.memory.file_search"] = _mod
_spec.loader.exec_module(_mod)

MemoryFileSearch = _mod.MemoryFileSearch
MAX_FILE_BYTES = _mod.MAX_FILE_BYTES


# ── Helpers ────────────────────────────────────────────────────────


def _populate(memory_dir: Path) -> None:
    """Create a set of test memory files."""
    (memory_dir / "2026-03-09.md").write_text(
        "# 2026-03-09\n\n"
        "- [10:00] Started working on project alpha\n"
        "- [11:30] Met with team about database migration\n"
        "- [14:00] Reviewed pull request for authentication\n",
        encoding="utf-8",
    )
    (memory_dir / "2026-03-09-standup.md").write_text(
        "# 2026-03-09 — standup\n\n"
        "- Sprint review completed\n"
        "- Deployment scheduled for Friday\n",
        encoding="utf-8",
    )
    (memory_dir / "2026-03-08.md").write_text(
        "# 2026-03-08\n\n"
        "- [09:00] Fixed bug in payment processing\n"
        "- [15:00] Wrote unit tests for email module\n",
        encoding="utf-8",
    )


# ── Search tests ──────────────────────────────────────────────────


class TestSearch:
    def test_finds_keyword(self, tmp_path: Path):
        _populate(tmp_path)
        searcher = MemoryFileSearch(tmp_path)

        results = searcher.search("database migration")
        assert len(results) >= 1
        # Should find the file mentioning database migration
        paths = [r["path"] for r in results]
        assert any("2026-03-09.md" in p for p in paths)

    def test_multiple_keywords_score(self, tmp_path: Path):
        _populate(tmp_path)
        searcher = MemoryFileSearch(tmp_path)

        results = searcher.search("project alpha database")
        # 2026-03-09.md has both "project alpha" and "database" → higher score
        assert len(results) >= 1
        top = results[0]
        assert top["text_score"] > 0

    def test_no_match(self, tmp_path: Path):
        _populate(tmp_path)
        searcher = MemoryFileSearch(tmp_path)

        results = searcher.search("quantum computing")
        assert len(results) == 0

    def test_empty_directory(self, tmp_path: Path):
        searcher = MemoryFileSearch(tmp_path)
        results = searcher.search("anything")
        assert results == []

    def test_nonexistent_directory(self, tmp_path: Path):
        searcher = MemoryFileSearch(tmp_path / "does-not-exist")
        results = searcher.search("anything")
        assert results == []

    def test_max_results(self, tmp_path: Path):
        _populate(tmp_path)
        searcher = MemoryFileSearch(tmp_path)

        # "sprint" and "review" appear in multiple files
        results = searcher.search("review", max_results=1)
        assert len(results) <= 1

    def test_short_keywords_ignored(self, tmp_path: Path):
        """Keywords <= 2 chars should be ignored (too noisy)."""
        _populate(tmp_path)
        searcher = MemoryFileSearch(tmp_path)

        # All keywords are 2 chars or less → no results
        results = searcher.search("a b c")
        assert results == []

    def test_result_structure(self, tmp_path: Path):
        _populate(tmp_path)
        searcher = MemoryFileSearch(tmp_path)

        results = searcher.search("payment processing")
        assert len(results) >= 1

        r = results[0]
        assert "id" in r
        assert r["id"].startswith("daily:")
        assert "path" in r
        assert r["path"].startswith("memory/")
        assert "snippet" in r
        assert "text_score" in r
        assert isinstance(r["text_score"], float)
        assert "source" in r
        assert r["source"] == "daily_memory"
        assert "timestamp" in r

    def test_snippet_contains_matching_lines(self, tmp_path: Path):
        _populate(tmp_path)
        searcher = MemoryFileSearch(tmp_path)

        results = searcher.search("email module")
        assert len(results) >= 1
        snippet = results[0]["snippet"]
        assert "email" in snippet.lower()

    def test_sorted_by_score(self, tmp_path: Path):
        _populate(tmp_path)
        searcher = MemoryFileSearch(tmp_path)

        results = searcher.search("project alpha")
        if len(results) > 1:
            scores = [r["text_score"] for r in results]
            assert scores == sorted(scores, reverse=True)


# ── read_file tests ───────────────────────────────────────────────


class TestReadFile:
    def test_reads_existing(self, tmp_path: Path):
        (tmp_path / "test.md").write_text("Hello world\n", encoding="utf-8")
        searcher = MemoryFileSearch(tmp_path)

        content = searcher.read_file("test.md")
        assert content is not None
        assert "Hello world" in content

    def test_returns_none_for_missing(self, tmp_path: Path):
        searcher = MemoryFileSearch(tmp_path)
        assert searcher.read_file("nonexistent.md") is None

    def test_path_traversal_safe(self, tmp_path: Path):
        """Should strip directory components from filename."""
        (tmp_path / "safe.md").write_text("safe content\n", encoding="utf-8")
        searcher = MemoryFileSearch(tmp_path)

        # Trying to traverse should just use the filename
        result = searcher.read_file("../../safe.md")
        assert result is not None
        assert "safe content" in result

    def test_traversal_outside_dir(self, tmp_path: Path):
        """Should not read files outside memory dir."""
        searcher = MemoryFileSearch(tmp_path)
        # This should look for "passwd" in tmp_path, not /etc/passwd
        result = searcher.read_file("../../etc/passwd")
        assert result is None

    def test_truncation_at_max_bytes(self, tmp_path: Path):
        """Files larger than MAX_FILE_BYTES should be truncated."""
        big = "X" * (MAX_FILE_BYTES + 1000)
        (tmp_path / "big.md").write_text(big, encoding="utf-8")

        searcher = MemoryFileSearch(tmp_path)
        content = searcher.read_file("big.md")
        assert content is not None
        assert len(content) <= MAX_FILE_BYTES


# ── Integration with MemorySearchManager ──────────────────────────


class TestSearchManagerIntegration:
    """Test that MemoryFileSearch results have the right format
    for MemorySearchManager's hybrid merge."""

    def test_result_has_required_keys(self, tmp_path: Path):
        _populate(tmp_path)
        searcher = MemoryFileSearch(tmp_path)

        results = searcher.search("database")
        assert len(results) >= 1

        required_keys = {"id", "path", "start_line", "end_line", "source",
                         "snippet", "text_score", "timestamp"}
        for r in results:
            assert required_keys.issubset(r.keys()), f"Missing keys: {required_keys - r.keys()}"

    def test_score_is_normalized(self, tmp_path: Path):
        _populate(tmp_path)
        searcher = MemoryFileSearch(tmp_path)

        results = searcher.search("project alpha database migration")
        for r in results:
            assert 0.0 <= r["text_score"] <= 1.0
