"""Phase 0 baseline probe.

Confirms the existing ii-agent Browser class works end-to-end against
a live page. Intentionally uses the CURRENT (ephemeral-context) code
path so we know what we're starting from before Phase 1 changes.

Run:
    .venv/Scripts/python.exe tests/probe_browser_baseline.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# Ensure project src is importable when run from repo root
REPO_ROOT = Path(__file__).resolve().parent.parent
# The project's browser.py uses `from src.ii_agent.browser...` imports,
# so the REPO_ROOT (not src/) needs to be on sys.path.
sys.path.insert(0, str(REPO_ROOT))

from src.ii_agent.browser.browser import Browser, BrowserConfig  # noqa: E402


async def probe() -> int:
    cfg = BrowserConfig()  # defaults: headless=True, ephemeral context
    screenshot_path = REPO_ROOT / "tests" / "probe_baseline.png"

    async with Browser(config=cfg) as browser:
        await browser.goto("https://example.com")
        state = await browser.update_state()

        # Title (from browser state or page directly)
        page = browser.current_page
        title = await page.title() if page else "<no page>"
        url = state.url if state else "<no state>"

        # Save a screenshot via Playwright directly (side-steps any view tool)
        if page:
            await page.screenshot(path=str(screenshot_path), full_page=False)

        print(f"title  = {title!r}")
        print(f"url    = {url!r}")
        print(f"screenshot = {screenshot_path}  exists={screenshot_path.exists()}")

        ok = (
            title.lower().startswith("example")
            and "example.com" in url
            and screenshot_path.exists()
            and screenshot_path.stat().st_size > 1000
        )
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(probe()))
