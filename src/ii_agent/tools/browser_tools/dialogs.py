"""One-shot arming tools for JS dialogs and file-choosers.

Enterprise apps (e.g. BaNCS) fire blocking ``alert() / confirm() /
prompt()`` dialogs and native file-picker chooser events that will
otherwise stall the agent. The agent calls these tools BEFORE the
page action that triggers the dialog/chooser.

Handlers are registered with ``page.once(...)`` so they auto-detach
after a single firing.
"""

from __future__ import annotations

import json
import os
from typing import Any, Optional

from src.ii_agent.browser.browser import Browser
from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import ToolImplOutput
from src.ii_agent.tools.browser_tools import BrowserTool


class BrowserArmDialogTool(BrowserTool):
    name = "browser_arm_dialog"
    description = (
        "Arm a one-shot handler for the NEXT alert()/confirm()/prompt() dialog. "
        "Call this BEFORE the page action that triggers the dialog. Handler "
        "auto-detaches after firing once."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["accept", "dismiss"],
                "description": "Whether to accept or dismiss the dialog.",
            },
            "prompt_text": {
                "type": "string",
                "description": (
                    "Text to supply when accepting a prompt() dialog. Ignored "
                    "for alert/confirm and for dismiss."
                ),
            },
        },
        "required": ["action"],
    }

    def __init__(self, browser: Browser):
        super().__init__(browser)

    async def _run(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        action = tool_input["action"]
        prompt_text = tool_input.get("prompt_text")

        page = await self.browser.get_current_page()

        async def handler(dialog):
            try:
                if action == "accept":
                    if prompt_text is not None:
                        await dialog.accept(prompt_text)
                    else:
                        await dialog.accept()
                else:
                    await dialog.dismiss()
            except Exception:
                # Dialog may already be handled / page gone. Swallow.
                pass

        page.once("dialog", handler)
        payload = {"armed": True, "action": action}
        return ToolImplOutput(json.dumps(payload), f"Armed dialog handler: {action}")


class BrowserArmFileChooserTool(BrowserTool):
    name = "browser_arm_file_chooser"
    description = (
        "Arm a one-shot handler for the NEXT file-chooser event. Call this "
        "BEFORE clicking the element that opens a file picker. Paths must be "
        "absolute and exist on disk at arm time. Handler auto-detaches after "
        "firing once."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "paths": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Absolute paths of files to upload.",
                "minItems": 1,
            },
        },
        "required": ["paths"],
    }

    def __init__(self, browser: Browser):
        super().__init__(browser)

    async def _run(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        paths = tool_input["paths"]

        missing = [p for p in paths if not os.path.isfile(p)]
        if missing:
            payload = {"armed": False, "error": f"missing: {missing[0]}"}
            return ToolImplOutput(
                json.dumps(payload), f"arm_file_chooser failed: missing {missing[0]}"
            )

        page = await self.browser.get_current_page()

        async def handler(chooser):
            try:
                await chooser.set_files(paths)
            except Exception:
                pass

        page.once("filechooser", handler)
        payload = {"armed": True, "paths": paths}
        return ToolImplOutput(
            json.dumps(payload), f"Armed file-chooser with {len(paths)} file(s)"
        )
