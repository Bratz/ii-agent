"""Unit tests for the profile registry (no Playwright, pure disk I/O)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

# Load profiles module directly by file path. The broader ii-agent test suite
# has unrelated sibling modules that fail to import at collection time and
# pollute sys.modules under the `ii_agent` package namespace. Using spec-
# loading here keeps this test self-contained (same pattern as test_daily_memory.py).
REPO_ROOT = Path(__file__).resolve().parent.parent
_PROFILES_PATH = REPO_ROOT / "src" / "ii_agent" / "browser" / "profiles.py"

_spec = importlib.util.spec_from_file_location(
    "ii_agent_browser_profiles_under_test", _PROFILES_PATH
)
profiles = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = profiles
_spec.loader.exec_module(profiles)

ProfileExistsError = profiles.ProfileExistsError
ProfileNotFoundError = profiles.ProfileNotFoundError


@pytest.fixture(autouse=True)
def _redirect_root(tmp_path, monkeypatch):
    """Redirect profile root to a per-test tmp dir."""
    target = tmp_path / "browser"
    monkeypatch.setattr(profiles, "root_dir", lambda: target)
    return target


def test_create_list_get_roundtrip():
    info = profiles.create("alpha", color="#FF0000")
    assert info.name == "alpha"
    assert info.user_data_dir.exists()
    assert info.user_data_dir.is_dir()
    assert info.color == "#FF0000"
    assert info.created_at.endswith("+00:00") or info.created_at.endswith("Z")

    got = profiles.get("alpha")
    assert got.name == "alpha"
    assert got.user_data_dir == info.user_data_dir
    assert got.color == "#FF0000"

    profiles.create("beta")
    listed = profiles.list_profiles()
    assert [p.name for p in listed] == ["alpha", "beta"]


def test_create_duplicate_raises():
    profiles.create("dup")
    with pytest.raises(ProfileExistsError):
        profiles.create("dup")


def test_get_missing_raises():
    with pytest.raises(ProfileNotFoundError):
        profiles.get("nope")


def test_delete_missing_raises():
    with pytest.raises(ProfileNotFoundError):
        profiles.delete("ghost")


def test_delete_existing_moves_to_trash(_redirect_root):
    info = profiles.create("tomove")
    # Drop a marker file inside so we can verify the directory itself moved.
    marker = info.user_data_dir / "marker.txt"
    marker.write_text("hello")

    trash_path = profiles.delete("tomove")

    assert isinstance(trash_path, Path)
    assert trash_path.exists()
    assert (trash_path / "marker.txt").exists()
    assert (trash_path / "marker.txt").read_text() == "hello"
    assert not info.user_data_dir.exists()
    # Registry no longer lists it
    with pytest.raises(ProfileNotFoundError):
        profiles.get("tomove")
    # Trash path format: <name>-<iso-ts> under .trash/
    assert trash_path.parent.name == ".trash"
    assert trash_path.name.startswith("tomove-")


@pytest.mark.parametrize(
    "bad",
    ["bad name", "", "a" * 65, "foo/../bar", "with.dot", "emoji-\U0001F600"],
)
def test_invalid_names_rejected(bad):
    with pytest.raises(ValueError):
        profiles.create(bad)


def test_atomic_write_leaves_no_tmp(_redirect_root):
    profiles.create("atomic")
    registry = _redirect_root / "profiles.json"
    tmp = _redirect_root / "profiles.json.tmp"
    assert registry.exists()
    assert not tmp.exists()
    # Contents are valid JSON with expected shape
    data = json.loads(registry.read_text())
    assert data["version"] == 1
    assert "atomic" in data["profiles"]


def test_missing_registry_treated_as_empty(_redirect_root):
    # No file written yet
    assert not (_redirect_root / "profiles.json").exists()
    assert profiles.list_profiles() == []


def test_delete_cleans_empty_parent(_redirect_root):
    info = profiles.create("cleanup")
    parent = info.user_data_dir.parent  # <root>/cleanup/
    assert parent.exists()
    profiles.delete("cleanup")
    # Parent <root>/cleanup/ should be gone since it was empty after the move.
    assert not parent.exists()
