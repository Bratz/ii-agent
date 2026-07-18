"""Phase 4 "hello BaNCS" probe.

Uses the `bancs-demo` persistent profile to navigate to the TCS BaNCS demo
branch portal, ARIA-snapshot the page, capture a screenshot, and print a
short report of what the agent would see.

Works both BEFORE you've logged in (shows the login page) and AFTER (shows
the authenticated landing). Run after each manual-login attempt to confirm
the session is intact.

Usage:
    .venv/Scripts/python.exe tests/probe_bancs_hello.py
    .venv/Scripts/python.exe tests/probe_bancs_hello.py --url https://demoapps.tcsbancs.com/branchportal

Exit codes:
    0 — navigated successfully, ARIA snapshot captured (whether logged in or not)
    1 — profile missing, navigation failed, or other hard error
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from src.ii_agent.browser import profiles as profile_registry  # noqa: E402
from src.ii_agent.browser.browser import Browser, BrowserConfig  # noqa: E402
from src.ii_agent.tools.browser_tools.aria import BrowserAriaSnapshotTool  # noqa: E402


DEFAULT_URL = "https://demoapps.tcsbancs.com/branchportal"
PROFILE_NAME = "bancs-demo"


def _short(s: object, n: int = 60) -> str:
    t = str(s) if s is not None else ""
    return t if len(t) <= n else t[: n - 1] + "..."


async def probe(url: str) -> int:
    # Profile must exist — don't create it silently, that's Phase 3's job.
    try:
        profile_registry.get(PROFILE_NAME)
    except profile_registry.ProfileNotFoundError:
        print(f"ERROR: profile '{PROFILE_NAME}' does not exist.")
        print("  Create it first:")
        print(f"  .venv\\Scripts\\python.exe scripts\\browser_profile.py create {PROFILE_NAME}")
        return 1

    cfg = BrowserConfig(profile_name=PROFILE_NAME)  # headless by default
    screenshot_path = REPO_ROOT / "tests" / "probe_bancs_hello.png"

    async with Browser(config=cfg) as browser:
        # Navigate
        try:
            await browser.goto(url)
        except Exception as e:  # noqa: BLE001 — want the real error string
            print(f"ERROR: navigate to {url} failed: {e}")
            return 1

        page = browser.current_page
        if page is None:
            print("ERROR: no current page after goto")
            return 1

        # Wait for any late-loading SPA content to settle
        try:
            await page.wait_for_load_state("networkidle", timeout=10_000)
        except Exception:
            # Networkidle can time out on chatty enterprise apps; carry on.
            pass
        # Extra grace for SPAs that render deferred content after networkidle
        await asyncio.sleep(2)

        title = await page.title()
        current_url = page.url

        # Screenshot (evidence, even if ARIA is empty)
        await page.screenshot(path=str(screenshot_path), full_page=False)

        # ARIA snapshot via the Phase 2 tool. The tool's public run_impl is sync
        # (wraps _run in loop.run_until_complete), which collides with our outer
        # asyncio.run(). Call the async _run directly since we're in the same loop.
        aria_tool = BrowserAriaSnapshotTool(browser=browser)
        aria_result = await aria_tool._run(
            {"interactive_only": True, "max_nodes": 200},
            message_history=None,
        )
        # _run returns a ToolImplOutput dataclass with a JSON string in .tool_output.
        import json
        raw = getattr(aria_result, "tool_output", aria_result)
        if isinstance(raw, str):
            try:
                aria_payload = json.loads(raw)
            except json.JSONDecodeError:
                aria_payload = {"nodes": [], "error": f"could not parse: {raw[:120]}"}
        elif isinstance(raw, dict):
            aria_payload = raw
        else:
            aria_payload = {"nodes": [], "error": f"unexpected output type: {type(raw).__name__}"}

        nodes = aria_payload.get("nodes", [])

        # Report
        print("=" * 60)
        print(f"Profile      : {PROFILE_NAME}")
        print(f"Target URL   : {url}")
        print(f"Landed URL   : {current_url}")
        print(f"Page title   : {title!r}")
        print(f"Screenshot   : {screenshot_path}  size={screenshot_path.stat().st_size}b")
        print(f"ARIA nodes   : {len(nodes)}  truncated={aria_payload.get('truncated') if isinstance(aria_payload, dict) else '?'}")
        print("-" * 60)
        print("First 10 interactive elements:")
        for n in nodes[:10]:
            role = n.get("role", "?")
            name = _short(n.get("name"))
            value = _short(n.get("value"), 30)
            print(f"  [{n.get('ref','?')}] {role:14s}  name={name!r}  value={value!r}")
        if len(nodes) > 10:
            print(f"  ... and {len(nodes) - 10} more")
        print("=" * 60)

        # Heuristic: look at ARIA node names, not just URL/title.
        hint = ""
        node_names_lower = " ".join(str(n.get("name") or "").lower() for n in nodes)
        has_username_field = any(
            n.get("role") == "textbox" and "user" in str(n.get("name") or "").lower()
            for n in nodes
        )
        has_password_field = any(
            n.get("role") == "textbox" and "password" in str(n.get("name") or "").lower()
            for n in nodes
        )
        if has_username_field and has_password_field:
            hint = "Looks like you're on a LOGIN page. Run `.\\scripts\\browser-login.ps1 bancs-demo https://demoapps.tcsbancs.com/branchportal/` to authenticate."
        elif "branchportal" in current_url.lower() and nodes and not has_password_field:
            hint = "No login form detected -- session looks authenticated."
        if hint:
            print(hint)

        return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default=DEFAULT_URL, help=f"URL to navigate to (default: {DEFAULT_URL})")
    args = p.parse_args()
    return asyncio.run(probe(args.url))


if __name__ == "__main__":
    sys.exit(main())
