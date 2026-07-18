"""CLI-level tests for scripts/browser_profile.py.

Imports the CLI's main() directly and exercises it with argv lists. The
underlying profiles module is redirected to a tmp_path so tests don't touch
the real ~/.ii-agent/browser tree.

We mirror the spec-loading trick used by tests/test_browser_profiles.py so
this file is independent of the broader ii_agent package import graph.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent


def _load(mod_name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(mod_name, REPO_ROOT / rel_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


# Load profiles first, then the CLI — and make the CLI bind to OUR loaded
# profiles module instead of importing a second copy via the src.* path.
profiles = _load(
    "ii_agent_browser_profiles_under_test", "src/ii_agent/browser/profiles.py"
)


@pytest.fixture
def cli(tmp_path, monkeypatch):
    """Return the CLI module with its profile_registry redirected to tmp_path."""
    target = tmp_path / "browser"
    monkeypatch.setattr(profiles, "root_dir", lambda: target)

    # Import the CLI fresh so we can inject our already-loaded profiles module.
    spec = importlib.util.spec_from_file_location(
        "browser_profile_cli_under_test", REPO_ROOT / "scripts" / "browser_profile.py"
    )
    cli_mod = importlib.util.module_from_spec(spec)
    # Pre-populate the import the CLI will resolve as `src.ii_agent.browser.profiles`
    # so it binds to our redirected instance.
    sys.modules["src.ii_agent.browser.profiles"] = profiles
    sys.modules[spec.name] = cli_mod
    spec.loader.exec_module(cli_mod)
    # Belt-and-braces: also overwrite whatever the CLI imported under the alias.
    cli_mod.profile_registry = profiles
    return cli_mod


def test_create_emits_json_and_exits_zero(cli, capsys):
    rc = cli.main(["create", "foo"])
    assert rc == 0
    out = capsys.readouterr().out.strip()
    payload = json.loads(out)
    assert payload["name"] == "foo"
    assert payload["user_data_dir"].endswith("foo" + __import__("os").sep + "user-data") \
        or payload["user_data_dir"].endswith("foo/user-data")
    assert "created_at" in payload


def test_create_with_color_includes_color(cli, capsys):
    rc = cli.main(["create", "coloured", "--color", "#00AA00"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["color"] == "#00AA00"


def test_create_duplicate_exits_two(cli, capsys):
    assert cli.main(["create", "dup"]) == 0
    capsys.readouterr()
    rc = cli.main(["create", "dup"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "already exists" in err


def test_create_invalid_name_exits_two(cli, capsys):
    rc = cli.main(["create", "bad name"])
    assert rc == 2
    assert "Error:" in capsys.readouterr().err


def test_list_empty_prints_nothing(cli, capsys):
    rc = cli.main(["list"])
    assert rc == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_list_with_profiles_shows_header_and_rows(cli, capsys):
    for name in ("alpha", "bravo", "charlie"):
        assert cli.main(["create", name]) == 0
    capsys.readouterr()  # discard create output

    rc = cli.main(["list"])
    assert rc == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0] == "NAME\tCREATED\tPATH"
    assert len(lines) == 4
    names = [ln.split("\t")[0] for ln in lines[1:]]
    assert names == ["alpha", "bravo", "charlie"]


def test_delete_yes_succeeds(cli, capsys):
    assert cli.main(["create", "todelete"]) == 0
    capsys.readouterr()
    rc = cli.main(["delete", "todelete", "--yes"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "deleted 'todelete'" in out
    # List now empty
    assert cli.main(["list"]) == 0
    assert capsys.readouterr().out == ""


def test_delete_nonexistent_exits_two(cli, capsys):
    rc = cli.main(["delete", "ghost", "--yes"])
    assert rc == 2
    assert "not found" in capsys.readouterr().err


def test_reset_preserves_color(cli, capsys):
    assert cli.main(["create", "resetme", "--color", "#123456"]) == 0
    capsys.readouterr()
    rc = cli.main(["reset", "resetme", "--yes"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["name"] == "resetme"
    assert payload["color"] == "#123456"
    assert "previous_trash_path" in payload
