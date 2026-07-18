"""ARIA accessibility-tree snapshot tool.

Returns a flattened view of the current page's accessibility tree so the
agent can address elements semantically (by role + name) instead of by
pixel coordinates. Refs (``a1``, ``a2``, ...) are sequential within a
single snapshot and are NOT persisted between calls.

Playwright's Python ``Page`` no longer exposes an ``accessibility``
namespace (removed in the 1.5x series), so we pull the tree from
Chromium directly via a CDP session calling
``Accessibility.getFullAXTree``. That returns a flat list of nodes keyed
by ``nodeId`` / ``parentId``, which we then walk into a depth-ordered
sequence.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from src.ii_agent.browser.browser import Browser
from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import ToolImplOutput
from src.ii_agent.tools.browser_tools import BrowserTool


_DEFAULT_MAX_NODES = 500

# Roles we consider "interactive" / actionable when ``interactive_only=True``.
# Text containers and generic groupings are filtered out.
_INTERACTIVE_ROLES = {
    "button",
    "link",
    "textbox",
    "searchbox",
    "checkbox",
    "radio",
    "combobox",
    "listbox",
    "option",
    "menuitem",
    "menuitemcheckbox",
    "menuitemradio",
    "tab",
    "switch",
    "slider",
    "spinbutton",
    "treeitem",
}


def _value_from_ax(entry: Optional[dict[str, Any]]) -> Any:
    """CDP AX nodes wrap primitives in ``{'type': ..., 'value': ...}``."""
    if not entry:
        return None
    return entry.get("value")


class BrowserAriaSnapshotTool(BrowserTool):
    name = "browser_aria_snapshot"
    description = (
        "Return the ARIA accessibility tree of the current page as a flat list "
        "of nodes (role, name, value, depth, ref). Use this to address elements "
        "semantically instead of by pixel coordinates. Refs are only valid "
        "within the returned snapshot."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "interactive_only": {
                "type": "boolean",
                "description": (
                    "If true (default), only interactive/actionable roles "
                    "(button, link, textbox, checkbox, combobox, menuitem, "
                    "tab, ...) are returned. If false, all roles are returned."
                ),
                "default": True,
            },
            "max_nodes": {
                "type": "integer",
                "description": "Cap on returned nodes. Default 500.",
                "default": _DEFAULT_MAX_NODES,
                "minimum": 1,
            },
        },
        "required": [],
    }

    def __init__(self, browser: Browser):
        super().__init__(browser)

    async def _fetch_tree(self, page) -> Optional[list[dict[str, Any]]]:
        """Return the CDP Accessibility.getFullAXTree node list, or None."""
        # Prefer a Page-scoped accessibility snapshot if Playwright ever
        # re-exposes one; fall back to CDP otherwise.
        accessibility = getattr(page, "accessibility", None)
        if accessibility is not None and hasattr(accessibility, "snapshot"):
            return accessibility  # marker: caller handles legacy path

        # CDP fallback — works on all current Playwright versions.
        context = self.browser.context
        if context is None:
            return None
        cdp = await context.new_cdp_session(page)
        try:
            await cdp.send("Accessibility.enable")
            result = await cdp.send("Accessibility.getFullAXTree")
        finally:
            try:
                await cdp.detach()
            except Exception:
                pass
        return result.get("nodes") or []

    async def _run(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        interactive_only = tool_input.get("interactive_only", True)
        max_nodes = tool_input.get("max_nodes", _DEFAULT_MAX_NODES)

        page = await self.browser.get_current_page()
        url = page.url
        try:
            title = await page.title()
        except Exception:
            title = ""

        # Legacy Playwright path (kept for forward-compat + test mocking).
        accessibility = getattr(page, "accessibility", None)
        legacy_tree = None
        cdp_nodes = None
        if accessibility is not None and hasattr(accessibility, "snapshot"):
            legacy_tree = await accessibility.snapshot(
                interesting_only=interactive_only
            )
        else:
            cdp_nodes = await self._fetch_tree(page)

        if legacy_tree is None and not cdp_nodes:
            # legacy returned None, or CDP returned empty list
            if legacy_tree is None and cdp_nodes is None:
                err = "no accessibility tree"
            elif cdp_nodes == []:
                err = "empty accessibility tree"
            else:
                err = "no accessibility tree"
            payload = {
                "url": url,
                "title": title,
                "nodes": [],
                "truncated": False,
                "error": err,
            }
            return ToolImplOutput(json.dumps(payload), f"ARIA snapshot: {err}")

        nodes: list[dict[str, Any]] = []
        counter = [0]
        truncated = [False]

        if legacy_tree is not None:
            # Walk Playwright's nested dict shape.
            def walk(node: dict[str, Any], depth: int) -> None:
                if truncated[0]:
                    return
                if len(nodes) >= max_nodes:
                    truncated[0] = True
                    return
                counter[0] += 1
                nodes.append(
                    {
                        "ref": f"a{counter[0]}",
                        "role": node.get("role"),
                        "name": node.get("name"),
                        "value": node.get("value"),
                        "depth": depth,
                    }
                )
                for child in node.get("children", []) or []:
                    walk(child, depth + 1)

            walk(legacy_tree, 0)
        else:
            # CDP returns a flat array of AX nodes. Earlier versions of this
            # tool tried to walk childIds from a computed root, but Chrome's
            # root-detection heuristics (missing parentId, populated-but-empty,
            # cross-frame splits) are unreliable in the wild. On real BaNCS
            # pages the walk silently returned zero nodes while the flat array
            # had 73. We now iterate flatly in array order and compute depth
            # by walking the parentId chain — robust across Chrome versions
            # and frame boundaries.
            by_id: dict[str, dict[str, Any]] = {n["nodeId"]: n for n in cdp_nodes}

            def compute_depth(node: dict[str, Any]) -> int:
                depth = 0
                seen: set[str] = set()
                current = node
                while True:
                    pid = current.get("parentId")
                    if not pid or pid in seen:
                        break
                    seen.add(pid)
                    parent = by_id.get(pid)
                    if parent is None:
                        break
                    depth += 1
                    current = parent
                return depth

            for node in cdp_nodes:
                if truncated[0]:
                    break
                if node.get("ignored"):
                    continue
                role = _value_from_ax(node.get("role"))
                if interactive_only and role not in _INTERACTIVE_ROLES:
                    continue
                if len(nodes) >= max_nodes:
                    truncated[0] = True
                    break
                name = _value_from_ax(node.get("name"))
                value = _value_from_ax(node.get("value"))
                counter[0] += 1
                nodes.append(
                    {
                        "ref": f"a{counter[0]}",
                        "role": role,
                        "name": name,
                        "value": value,
                        "depth": compute_depth(node),
                    }
                )

        payload = {
            "url": url,
            "title": title,
            "nodes": nodes,
            "truncated": truncated[0],
        }
        return ToolImplOutput(
            json.dumps(payload),
            f"ARIA snapshot: {len(nodes)} nodes (truncated={truncated[0]})",
        )
