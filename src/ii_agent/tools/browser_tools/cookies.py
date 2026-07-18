"""Cookie read / write tools.

Lets an agent export a live session's cookies and import a previously
captured session back into the browser context. Useful for session
preservation (e.g. TCS BaNCS) and for seeding a persistent profile with
an auth payload obtained out of band.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from src.ii_agent.browser.browser import Browser
from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import ToolImplOutput
from src.ii_agent.tools.browser_tools import BrowserTool


class BrowserGetCookiesTool(BrowserTool):
    name = "browser_get_cookies"
    description = (
        "Read cookies from the browser context. Without args, returns cookies "
        "for every URL the context knows about. Optionally filter by a list of "
        "URLs or by an origin/domain substring."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "urls": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional list of URLs to scope the cookie query to.",
            },
            "origin": {
                "type": "string",
                "description": (
                    "Optional domain filter. Only cookies whose `domain` contains "
                    "this substring are returned."
                ),
            },
        },
        "required": [],
    }

    def __init__(self, browser: Browser):
        super().__init__(browser)

    async def _run(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        urls = tool_input.get("urls")
        origin = tool_input.get("origin")

        if urls:
            cookies = await self.browser.context.cookies(urls=urls)
        else:
            cookies = await self.browser.context.cookies()

        if origin:
            cookies = [c for c in cookies if origin in (c.get("domain") or "")]

        payload = {"cookies": cookies, "count": len(cookies)}
        out = json.dumps(payload)
        return ToolImplOutput(out, f"Read {len(cookies)} cookies")


class BrowserSetCookiesTool(BrowserTool):
    name = "browser_set_cookies"
    description = (
        "Write cookies into the browser context. Each cookie must have `name`, "
        "`value`, and either `url` OR (`domain` + `path`). Use this to inject a "
        "pre-captured session."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "cookies": {
                "type": "array",
                "items": {"type": "object"},
                "description": "Playwright-shaped cookie dicts to add.",
            },
        },
        "required": ["cookies"],
    }

    def __init__(self, browser: Browser):
        super().__init__(browser)

    async def _run(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        cookies = tool_input["cookies"]
        try:
            await self.browser.context.add_cookies(cookies)
        except Exception as exc:
            payload = {"ok": False, "error": str(exc)}
            return ToolImplOutput(json.dumps(payload), f"set_cookies failed: {exc}")

        payload = {"ok": True, "added": len(cookies)}
        return ToolImplOutput(json.dumps(payload), f"Added {len(cookies)} cookies")
