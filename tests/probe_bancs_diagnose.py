"""Diagnostic probe: why is ARIA empty on the BaNCS login page?

Prints:
- Main frame URL + all child frames + their URLs
- Count of visible input/button/a elements in the MAIN frame
- Count of visible input/button/a elements in EACH child frame
- ARIA snapshot with interactive_only=True and =False, node counts
- First 5 input elements' outer HTML (truncated)
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from src.ii_agent.browser import profiles as profile_registry  # noqa: E402
from src.ii_agent.browser.browser import Browser, BrowserConfig  # noqa: E402

URL = "https://demoapps.tcsbancs.com/branchportal/"
PROFILE_NAME = "bancs-demo"


async def main() -> int:
    profile_registry.get(PROFILE_NAME)  # assume exists

    async with Browser(config=BrowserConfig(profile_name=PROFILE_NAME)) as browser:
        await browser.goto(URL)
        page = browser.current_page

        # Let the SPA settle
        try:
            await page.wait_for_load_state("networkidle", timeout=15_000)
        except Exception:
            pass
        await asyncio.sleep(2)  # extra grace period for lazy content

        print(f"URL (after nav): {page.url}")
        print(f"Main frame URL : {page.main_frame.url}")

        frames = page.frames
        print(f"\nFrames found: {len(frames)}")
        for i, fr in enumerate(frames):
            same = " [main]" if fr is page.main_frame else ""
            print(f"  [{i}] {fr.url}{same}")

        # Element counts per frame
        print("\nElement counts per frame:")
        for i, fr in enumerate(frames):
            try:
                inputs = await fr.locator("input").count()
                buttons = await fr.locator("button").count()
                anchors = await fr.locator("a").count()
                selects = await fr.locator("select").count()
                print(f"  [{i}] input={inputs} button={buttons} a={anchors} select={selects}")
            except Exception as e:
                print(f"  [{i}] count failed: {e}")

        # Raw ARIA via CDP — the shape Browser already uses
        print("\nARIA via CDP (main frame):")
        cdp = await browser.context.new_cdp_session(page)
        try:
            full_tree = await cdp.send("Accessibility.getFullAXTree", {})
            nodes = full_tree.get("nodes", [])
            print(f"  total nodes : {len(nodes)}")
            with_role = [n for n in nodes if n.get("role", {}).get("value")]
            print(f"  with role   : {len(with_role)}")
            interactive_roles = {"button", "link", "textbox", "checkbox", "combobox", "menuitem", "tab"}
            interactive = [
                n for n in nodes if n.get("role", {}).get("value") in interactive_roles
            ]
            print(f"  interactive : {len(interactive)}")

            # Show first 5 non-ignored, named nodes
            print("\n  First 8 named nodes (any role):")
            shown = 0
            for n in nodes:
                if shown >= 8:
                    break
                if n.get("ignored"):
                    continue
                name = n.get("name", {}).get("value", "")
                role = n.get("role", {}).get("value", "")
                if name and role:
                    print(f"    role={role:12s}  name={name[:60]!r}")
                    shown += 1
        finally:
            await cdp.detach()

        # Sample the first 3 inputs' outerHTML from whichever frame has them
        for i, fr in enumerate(frames):
            try:
                if await fr.locator("input").count() > 0:
                    print(f"\nFirst 3 <input> elements in frame [{i}]:")
                    for j in range(min(3, await fr.locator("input").count())):
                        html = await fr.locator("input").nth(j).evaluate("el => el.outerHTML")
                        print(f"  [{j}] {html[:200]}")
                    break
            except Exception as e:
                print(f"  frame[{i}] input sample failed: {e}")

    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
