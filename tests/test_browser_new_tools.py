"""Unit tests for Phase 2 browser tools (mocked Playwright).

Covered tools:
    - BrowserAriaSnapshotTool
    - BrowserGetCookiesTool
    - BrowserSetCookiesTool
    - BrowserArmDialogTool
    - BrowserArmFileChooserTool

These tests mock the ``Browser`` / ``Page`` / ``BrowserContext`` surface
so they don't need a real Chromium. They exercise ``run_impl()`` (the
sync entry-point that wraps the async ``_run``).
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

# Make repo root importable (mirrors other tests in this repo).
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

# Load the tool classes. Use a normal import; they only depend on the
# base LLMTool and a Browser *instance* (which we mock).
from src.ii_agent.tools.browser_tools.aria import BrowserAriaSnapshotTool  # noqa: E402
from src.ii_agent.tools.browser_tools.cookies import (  # noqa: E402
    BrowserGetCookiesTool,
    BrowserSetCookiesTool,
)
from src.ii_agent.tools.browser_tools.dialogs import (  # noqa: E402
    BrowserArmDialogTool,
    BrowserArmFileChooserTool,
)


def _mock_browser_with_page():
    """Build a mock Browser exposing ``get_current_page()`` and ``.context``."""
    page = MagicMock()
    page.url = "https://example.com/"
    page.title = AsyncMock(return_value="Example")
    page.accessibility = MagicMock()
    page.accessibility.snapshot = AsyncMock()
    # .once is sync in Playwright
    page.once = MagicMock()

    context = MagicMock()
    context.cookies = AsyncMock(return_value=[])
    context.add_cookies = AsyncMock()

    browser = MagicMock()
    browser.get_current_page = AsyncMock(return_value=page)
    browser.context = context
    return browser, page, context


# ---------- BrowserAriaSnapshotTool ----------------------------------------


def test_aria_snapshot_flattens_nested_tree():
    browser, page, _ = _mock_browser_with_page()
    page.accessibility.snapshot.return_value = {
        "role": "WebArea",
        "name": "root",
        "children": [
            {
                "role": "button",
                "name": "Log in",
                "children": [],
            },
            {
                "role": "textbox",
                "name": "Username",
                "value": "",
                "children": [
                    {"role": "text", "name": "hint", "children": []},
                ],
            },
        ],
    }
    tool = BrowserAriaSnapshotTool(browser=browser)
    out = tool.run({})
    data = json.loads(out)

    assert data["url"] == "https://example.com/"
    assert data["title"] == "Example"
    assert data["truncated"] is False
    roles = [n["role"] for n in data["nodes"]]
    assert roles == ["WebArea", "button", "textbox", "text"]
    # Refs are sequential a1..aN
    refs = [n["ref"] for n in data["nodes"]]
    assert refs == ["a1", "a2", "a3", "a4"]
    # Depths follow nesting
    depths = [n["depth"] for n in data["nodes"]]
    assert depths == [0, 1, 1, 2]


def test_aria_snapshot_empty_tree_returns_error_field():
    browser, page, _ = _mock_browser_with_page()
    page.accessibility.snapshot.return_value = None

    tool = BrowserAriaSnapshotTool(browser=browser)
    out = tool.run({})
    data = json.loads(out)

    assert data["nodes"] == []
    assert data["truncated"] is False
    assert data["error"] == "no accessibility tree"


def test_aria_snapshot_passes_interactive_only_flag():
    browser, page, _ = _mock_browser_with_page()
    page.accessibility.snapshot.return_value = {"role": "WebArea", "children": []}

    tool = BrowserAriaSnapshotTool(browser=browser)
    tool.run({"interactive_only": False})
    page.accessibility.snapshot.assert_awaited_once_with(interesting_only=False)

    page.accessibility.snapshot.reset_mock()
    tool.run({"interactive_only": True})
    page.accessibility.snapshot.assert_awaited_once_with(interesting_only=True)


def test_aria_snapshot_max_nodes_caps_and_flags_truncated():
    browser, page, _ = _mock_browser_with_page()
    # 10 siblings under root
    page.accessibility.snapshot.return_value = {
        "role": "WebArea",
        "children": [{"role": "button", "name": f"b{i}"} for i in range(10)],
    }
    tool = BrowserAriaSnapshotTool(browser=browser)
    out = tool.run({"max_nodes": 3})
    data = json.loads(out)
    assert len(data["nodes"]) == 3
    assert data["truncated"] is True


# ---------- BrowserGetCookiesTool ------------------------------------------


def test_get_cookies_returns_all():
    browser, _, context = _mock_browser_with_page()
    context.cookies.return_value = [
        {"name": "a", "value": "1", "domain": "example.com", "path": "/"},
        {"name": "b", "value": "2", "domain": "other.com", "path": "/"},
    ]
    tool = BrowserGetCookiesTool(browser=browser)
    out = tool.run({})
    data = json.loads(out)
    assert data["count"] == 2
    assert {c["name"] for c in data["cookies"]} == {"a", "b"}


def test_get_cookies_origin_filter():
    browser, _, context = _mock_browser_with_page()
    context.cookies.return_value = [
        {"name": "a", "value": "1", "domain": "example.com", "path": "/"},
        {"name": "b", "value": "2", "domain": "other.com", "path": "/"},
    ]
    tool = BrowserGetCookiesTool(browser=browser)
    out = tool.run({"origin": "example.com"})
    data = json.loads(out)
    assert data["count"] == 1
    assert data["cookies"][0]["name"] == "a"


def test_get_cookies_urls_passed_through():
    browser, _, context = _mock_browser_with_page()
    context.cookies.return_value = []
    tool = BrowserGetCookiesTool(browser=browser)
    out = tool.run({"urls": ["https://x.test/"]})
    data = json.loads(out)
    assert data == {"cookies": [], "count": 0}
    context.cookies.assert_awaited_once_with(urls=["https://x.test/"])


# ---------- BrowserSetCookiesTool ------------------------------------------


def test_set_cookies_success():
    browser, _, context = _mock_browser_with_page()
    tool = BrowserSetCookiesTool(browser=browser)
    cookies = [{"name": "a", "value": "1", "url": "https://example.com/"}]
    out = tool.run({"cookies": cookies})
    data = json.loads(out)
    assert data == {"ok": True, "added": 1}
    context.add_cookies.assert_awaited_once_with(cookies)


def test_set_cookies_playwright_error_returns_not_ok():
    browser, _, context = _mock_browser_with_page()
    context.add_cookies.side_effect = ValueError("bad cookie shape")
    tool = BrowserSetCookiesTool(browser=browser)
    out = tool.run({"cookies": [{"name": "x"}]})
    data = json.loads(out)
    assert data["ok"] is False
    assert "bad cookie shape" in data["error"]


# ---------- BrowserArmDialogTool -------------------------------------------


def test_arm_dialog_accept_registers_handler_that_accepts():
    browser, page, _ = _mock_browser_with_page()
    tool = BrowserArmDialogTool(browser=browser)
    out = tool.run({"action": "accept"})
    data = json.loads(out)
    assert data == {"armed": True, "action": "accept"}

    # page.once called with ("dialog", handler)
    assert page.once.call_count == 1
    event_name, handler = page.once.call_args.args
    assert event_name == "dialog"

    # Invoke the handler with a fake Dialog
    dialog = MagicMock()
    dialog.accept = AsyncMock()
    dialog.dismiss = AsyncMock()
    import asyncio

    asyncio.run(handler(dialog))
    dialog.accept.assert_awaited_once_with()
    dialog.dismiss.assert_not_called()


def test_arm_dialog_dismiss_path():
    browser, page, _ = _mock_browser_with_page()
    tool = BrowserArmDialogTool(browser=browser)
    tool.run({"action": "dismiss"})

    _, handler = page.once.call_args.args
    dialog = MagicMock()
    dialog.accept = AsyncMock()
    dialog.dismiss = AsyncMock()
    import asyncio

    asyncio.run(handler(dialog))
    dialog.dismiss.assert_awaited_once()
    dialog.accept.assert_not_called()


def test_arm_dialog_prompt_text_threaded():
    browser, page, _ = _mock_browser_with_page()
    tool = BrowserArmDialogTool(browser=browser)
    tool.run({"action": "accept", "prompt_text": "hello"})
    _, handler = page.once.call_args.args

    dialog = MagicMock()
    dialog.accept = AsyncMock()
    import asyncio

    asyncio.run(handler(dialog))
    dialog.accept.assert_awaited_once_with("hello")


# ---------- BrowserArmFileChooserTool --------------------------------------


def test_arm_file_chooser_success(tmp_path):
    browser, page, _ = _mock_browser_with_page()
    f = tmp_path / "upload.txt"
    f.write_text("payload")

    tool = BrowserArmFileChooserTool(browser=browser)
    out = tool.run({"paths": [str(f)]})
    data = json.loads(out)
    assert data["armed"] is True
    assert data["paths"] == [str(f)]
    assert page.once.call_count == 1
    event_name, handler = page.once.call_args.args
    assert event_name == "filechooser"

    chooser = MagicMock()
    chooser.set_files = AsyncMock()
    import asyncio

    asyncio.run(handler(chooser))
    chooser.set_files.assert_awaited_once_with([str(f)])


def test_arm_file_chooser_missing_path_not_armed():
    browser, page, _ = _mock_browser_with_page()
    tool = BrowserArmFileChooserTool(browser=browser)
    missing = os.path.join(tempfile.gettempdir(), "this-file-should-not-exist-xyz")
    # sanity
    assert not os.path.exists(missing)

    out = tool.run({"paths": [missing]})
    data = json.loads(out)
    assert data["armed"] is False
    assert missing in data["error"]
    page.once.assert_not_called()
