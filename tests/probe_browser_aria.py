"""Phase 2 smoke probe: BrowserAriaSnapshotTool against a live page.

Launches real Chromium under a temp profile, navigates to
https://example.com, invokes the ARIA snapshot tool via ``run_impl``,
and asserts the flattened node list contains at least one link node
(example.com has a "More information..." link).

Run:
    .venv/Scripts/python.exe tests/probe_browser_aria.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from src.ii_agent.browser import profiles as profile_registry  # noqa: E402
from src.ii_agent.browser.browser import Browser, BrowserConfig  # noqa: E402
from src.ii_agent.browser.profiles import ProfileNotFoundError  # noqa: E402
from src.ii_agent.tools.browser_tools.aria import BrowserAriaSnapshotTool  # noqa: E402


PROFILE_NAME = "probe-aria"


async def _drive() -> int:
    cfg = BrowserConfig(profile_name=PROFILE_NAME)
    async with Browser(config=cfg) as browser:
        await browser.goto("https://example.com")
        # Give the page a beat to settle.
        await asyncio.sleep(1.0)

        tool = BrowserAriaSnapshotTool(browser=browser)
        # Invoke the tool's async _run directly (avoids a nested event loop,
        # since we're already inside asyncio.run()).
        result = await tool._run({"interactive_only": True})
        data = json.loads(result.tool_output)

    print(f"url: {data['url']}")
    print(f"title: {data['title']!r}")
    print(f"nodes: {len(data['nodes'])}  truncated={data['truncated']}")
    if data["nodes"]:
        print("first 5 nodes:")
        for n in data["nodes"][:5]:
            print(f"  {n}")

    if not data["nodes"]:
        print("FAIL: no ARIA nodes")
        return 1
    if not any(n.get("role") == "link" for n in data["nodes"]):
        print("FAIL: no link role in snapshot")
        return 1
    print("PASS: ARIA snapshot contains link role")
    return 0


async def probe() -> int:
    # Idempotent start
    try:
        profile_registry.get(PROFILE_NAME)
        trash = profile_registry.delete(PROFILE_NAME)
        print(f"pre-clean: moved stale profile to {trash}")
    except ProfileNotFoundError:
        pass

    info = profile_registry.create(PROFILE_NAME)
    print(f"created profile {info.name!r} at {info.user_data_dir}")

    rc = 1
    try:
        rc = await _drive()
    finally:
        trash = profile_registry.delete(PROFILE_NAME)
        print(f"cleanup: moved profile to {trash}")

    return rc


if __name__ == "__main__":
    sys.exit(asyncio.run(probe()))
