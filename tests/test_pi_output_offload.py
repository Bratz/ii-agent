"""Tests for PiPromptResult.summary() filesystem offload behaviour.

Construct PiPromptResult directly with synthetic data — no live Pi subprocess
required. workspace_dir is attached to the dataclass (see design note in
pi_session.py) so summary() is self-contained and testable.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from src.ii_agent.tools.pi.pi_session import (
    PiPromptResult,
    PiToolCall,
    _DEFAULT_OFFLOAD_THRESHOLD_BYTES,
    _MAX_OUTPUT_BYTES,
    _OFFLOAD_PREVIEW_BYTES,
    _resolve_offload_threshold,
)


@pytest.fixture(autouse=True)
def _clear_env(monkeypatch):
    """Ensure PI_OUTPUT_OFFLOAD_BYTES is unset per test unless explicitly set."""
    monkeypatch.delenv("PI_OUTPUT_OFFLOAD_BYTES", raising=False)


def _make_large_result(workspace: Path, size: int) -> PiPromptResult:
    """Build a PiPromptResult whose summary() output exceeds `size` bytes."""
    # One big output_text chunk is the simplest way to push past the threshold.
    return PiPromptResult(
        output_text="A" * size,
        workspace_dir=workspace,
    )


def test_small_output_returns_unchanged(tmp_path):
    """Output below threshold → plain summary, no file written."""
    result = PiPromptResult(output_text="hello world", workspace_dir=tmp_path)
    out = result.summary()
    assert "hello world" in out
    assert "offloaded" not in out
    # No _outputs dir should be created.
    assert not (tmp_path / "_outputs").exists()


def test_large_output_is_offloaded(tmp_path):
    """Output above threshold → file written, short preview+tail returned."""
    big = _make_large_result(tmp_path, _DEFAULT_OFFLOAD_THRESHOLD_BYTES + 10_000)
    out = big.summary()

    assert "Pi Output (offloaded)" in out
    assert "Full output saved to:" in out
    assert "Preview" in out
    # Returned string should be much smaller than the full output.
    assert len(out) < _DEFAULT_OFFLOAD_THRESHOLD_BYTES

    # A single file under _outputs should have been created.
    outputs_dir = tmp_path / "_outputs"
    assert outputs_dir.is_dir()
    files = list(outputs_dir.glob("*.md"))
    assert len(files) == 1
    # Filename format: <ts>-<uuid8>.md
    assert files[0].name.endswith(".md")
    assert "-" in files[0].stem
    # The file contains the original full summary.
    content = files[0].read_text(encoding="utf-8")
    assert "A" * 1000 in content


def test_offload_includes_tail_when_output_is_much_larger(tmp_path):
    """When len > preview+tail, tail section should be present."""
    # Need to exceed both the default threshold (32 KB) AND preview+tail
    # so the tail slice is not a subset of the preview.
    size = max(_DEFAULT_OFFLOAD_THRESHOLD_BYTES, _OFFLOAD_PREVIEW_BYTES) + 10_000
    big = _make_large_result(tmp_path, size)
    out = big.summary()
    assert "Tail" in out


def test_workspace_dir_missing_falls_back_to_truncation(tmp_path):
    """If workspace_dir is None, fall back to legacy hard truncation."""
    huge = "B" * (_MAX_OUTPUT_BYTES + 10_000)
    result = PiPromptResult(output_text=huge, workspace_dir=None)
    out = result.summary()
    # Legacy truncation marker should appear.
    assert "output truncated at 50KB" in out
    # No offload header.
    assert "offloaded" not in out


def test_offload_write_failure_falls_back_to_truncation(tmp_path, monkeypatch):
    """A filesystem error during offload should not crash — fall back."""
    # Point workspace_dir at a path that can't be created: use an existing
    # file as the "directory" so mkdir() fails.
    blocker = tmp_path / "blocker"
    blocker.write_text("not a dir")
    # workspace_dir exists but workspace_dir / "_outputs" can't be created
    # because blocker is a file at that location.
    (tmp_path / "ws").mkdir()
    ws = tmp_path / "ws"
    # Create a file named _outputs to block mkdir.
    (ws / "_outputs").write_text("blocked")

    huge = "C" * (_MAX_OUTPUT_BYTES + 10_000)
    result = PiPromptResult(output_text=huge, workspace_dir=ws)
    out = result.summary()
    # Should fall back cleanly.
    assert "offloaded" not in out
    assert "output truncated at 50KB" in out


def test_env_var_override_honored(tmp_path, monkeypatch):
    """PI_OUTPUT_OFFLOAD_BYTES should lower the offload threshold."""
    monkeypatch.setenv("PI_OUTPUT_OFFLOAD_BYTES", "500")
    # 1 KB output — below default 32 KB threshold but above our 500 override.
    result = PiPromptResult(output_text="D" * 1024, workspace_dir=tmp_path)
    out = result.summary()
    assert "Pi Output (offloaded)" in out
    assert (tmp_path / "_outputs").is_dir()


def test_env_var_override_raises_threshold(tmp_path, monkeypatch):
    """A high threshold should prevent offload of otherwise-large outputs."""
    monkeypatch.setenv("PI_OUTPUT_OFFLOAD_BYTES", str(10 * 1024 * 1024))
    # 40 KB — above default threshold but well below the override.
    result = PiPromptResult(output_text="E" * 40_000, workspace_dir=tmp_path)
    out = result.summary()
    assert "offloaded" not in out
    assert not (tmp_path / "_outputs").exists()


def test_invalid_env_var_uses_default_and_warns(tmp_path, monkeypatch, caplog):
    """Non-integer env var should warn and use the default threshold."""
    monkeypatch.setenv("PI_OUTPUT_OFFLOAD_BYTES", "not-a-number")
    import logging
    caplog.set_level(logging.WARNING, logger="src.ii_agent.tools.pi.pi_session")
    threshold = _resolve_offload_threshold()
    assert threshold == _DEFAULT_OFFLOAD_THRESHOLD_BYTES
    assert any("PI_OUTPUT_OFFLOAD_BYTES" in rec.message for rec in caplog.records)


def test_invalid_negative_env_var_uses_default(tmp_path, monkeypatch, caplog):
    """Non-positive env var should warn and use the default threshold."""
    monkeypatch.setenv("PI_OUTPUT_OFFLOAD_BYTES", "0")
    import logging
    caplog.set_level(logging.WARNING, logger="src.ii_agent.tools.pi.pi_session")
    threshold = _resolve_offload_threshold()
    assert threshold == _DEFAULT_OFFLOAD_THRESHOLD_BYTES
    assert any("PI_OUTPUT_OFFLOAD_BYTES" in rec.message for rec in caplog.records)


def test_offloaded_file_contains_full_summary_with_structure(tmp_path):
    """Offloaded file should contain the full formatted summary, not raw text."""
    result = PiPromptResult(
        output_text="F" * 40_000,
        files_modified=["a.py", "b.py"],
        tool_calls=[PiToolCall(tool_name="Read", tool_input={"path": "a.py"})],
        workspace_dir=tmp_path,
    )
    out = result.summary()
    assert "offloaded" in out

    files = list((tmp_path / "_outputs").glob("*.md"))
    assert len(files) == 1
    content = files[0].read_text(encoding="utf-8")
    assert "## Files Modified" in content
    assert "## Tool Calls" in content
    assert "## Pi's Response" in content
    assert "a.py" in content
