"""Phase 1 integration probe for persistent browser profiles.

Launches real Chromium twice against the same named profile and verifies
a cookie set in the first session is visible in the second.

Run:
    .venv/Scripts/python.exe tests/probe_browser_persistent.py
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from src.ii_agent.browser import profiles as profile_registry  # noqa: E402
from src.ii_agent.browser.browser import Browser, BrowserConfig  # noqa: E402
from src.ii_agent.browser.profiles import ProfileNotFoundError  # noqa: E402


PROFILE_NAME = "probe-test"
MARKER_NAME = "probe_marker"
MARKER_VALUE = "phase1"


async def _set_cookie() -> None:
    cfg = BrowserConfig(profile_name=PROFILE_NAME)
    async with Browser(config=cfg) as browser:
        await browser.goto("https://example.com")
        # An explicit `expires` (unix seconds) is required for Chromium to
        # treat the cookie as persistent; session cookies are dropped on close.
        expires = int(time.time()) + 60 * 60 * 24 * 30  # +30 days
        await browser.context.add_cookies(
            [
                {
                    "name": MARKER_NAME,
                    "value": MARKER_VALUE,
                    "domain": "example.com",
                    "path": "/",
                    "expires": expires,
                }
            ]
        )
        print(f"[session 1] set cookie {MARKER_NAME}={MARKER_VALUE} on example.com")


async def _read_cookie() -> bool:
    cfg = BrowserConfig(profile_name=PROFILE_NAME)
    async with Browser(config=cfg) as browser:
        # No navigation strictly required to read persisted cookies, but doing
        # so mirrors real agent usage.
        await browser.goto("https://example.com")
        cookies = await browser.context.cookies("https://example.com")
        names = {c["name"]: c["value"] for c in cookies}
        print(f"[session 2] cookies seen: {names}")
        return names.get(MARKER_NAME) == MARKER_VALUE


async def probe() -> int:
    # Idempotent start: if a previous run left the profile behind, trash it.
    try:
        profile_registry.get(PROFILE_NAME)
        trash = profile_registry.delete(PROFILE_NAME)
        print(f"pre-clean: moved stale profile to {trash}")
    except ProfileNotFoundError:
        pass

    info = profile_registry.create(PROFILE_NAME)
    print(f"created profile {info.name!r} at {info.user_data_dir}")

    ok = False
    try:
        await _set_cookie()
        ok = await _read_cookie()
        if ok:
            print("PASS: cookie persisted across browser restart")
        else:
            print("FAIL: cookie was NOT present in second session")
    finally:
        trash = profile_registry.delete(PROFILE_NAME)
        print(f"cleanup: moved profile to {trash}")

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(probe()))
