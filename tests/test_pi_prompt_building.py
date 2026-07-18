"""Tests for PLAN.md injection in PiNativeAgent prompt construction.

We test the extracted helper ``_read_plan_section`` directly rather than
instantiating a full PiNativeAgent (heavy deps). The helper is a pure function
over a filesystem path, trivially testable with ``tmp_path``.
"""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest

from src.ii_agent.agents.pi_native_agent import (
    _PLAN_MAX_BYTES,
    _read_plan_section,
)


def test_plan_missing_returns_none(tmp_path: Path):
    assert _read_plan_section(tmp_path) is None


def test_plan_empty_returns_none(tmp_path: Path):
    (tmp_path / "PLAN.md").write_text("", encoding="utf-8")
    assert _read_plan_section(tmp_path) is None


def test_plan_whitespace_only_returns_none(tmp_path: Path):
    (tmp_path / "PLAN.md").write_text("   \n\t\n  \n", encoding="utf-8")
    assert _read_plan_section(tmp_path) is None


def test_plan_with_content_returns_formatted_block(tmp_path: Path):
    content = "- [ ] Step one\n- [ ] Step two\n"
    # write_bytes to avoid platform line-ending translation (Windows CRLF).
    (tmp_path / "PLAN.md").write_bytes(content.encode("utf-8"))
    section = _read_plan_section(tmp_path)
    assert section is not None
    assert section.startswith("## Current Plan\n\n")
    assert "_From `PLAN.md` — update this file as you complete steps._" in section
    assert content in section
    assert "truncated" not in section


def test_plan_exceeds_cap_is_truncated(tmp_path: Path):
    big = "x" * (_PLAN_MAX_BYTES + 500)
    (tmp_path / "PLAN.md").write_text(big, encoding="utf-8")
    section = _read_plan_section(tmp_path)
    assert section is not None
    assert "_(PLAN.md truncated — full file is " in section
    assert f"{_PLAN_MAX_BYTES + 500} bytes)_" in section
    # Body should carry at most _PLAN_MAX_BYTES of 'x' characters.
    assert section.count("x") == _PLAN_MAX_BYTES


def test_plan_unreadable_returns_none(tmp_path: Path):
    (tmp_path / "PLAN.md").write_text("content that can't be read", encoding="utf-8")
    with mock.patch(
        "pathlib.Path.read_bytes", side_effect=PermissionError("denied")
    ):
        # Should swallow the exception and return None, not raise.
        assert _read_plan_section(tmp_path) is None
