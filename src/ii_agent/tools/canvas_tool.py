"""Canvas Tool — Extended A2UI with eval, snapshot, and rich components.

OpenClaw equivalent: canvas tool — lets agents push interactive dashboards,
run client-side JS, capture rendered state, and use rich component types
beyond basic forms (DataTable, Chart, KanbanBoard, Timeline, etc.).

This tool extends the existing A2UI v0.9 surface system with three new actions:

1. **eval** — Execute JavaScript on the client in the surface context.
   Use cases: animate elements, compute derived values, manipulate DOM,
   trigger client-side validations, integrate with browser APIs.

2. **snapshot** — Request the client to capture and return the current
   rendered surface state (component tree, data model, viewport).
   Use cases: debug surface rendering, capture form state without
   user action, verify layout.

3. **update** — Push incremental updates to an existing surface
   (add/remove components, update data model) without recreating it.
   Use cases: live dashboards, real-time data feeds, progressive
   form building, streaming results into a table.

4. **create** — Create a new surface with rich component support.
   Extends basic A2UI with: DataTable, Chart, ProgressBar, Badge,
   CodeBlock, Timeline, KanbanBoard, MetricCard, StatusIndicator.

Architecture:
    Agent calls canvas(action="eval", surface_id="...", code="...")
        → CanvasTool emits A2UI_EVAL event via message_queue
        → ws_server forwards to WebSocket
        → Frontend executes JS in sandboxed context
        → Result returned via A2UI_EVAL_RESULT event
        → Agent receives result on next turn

Works with both AnthropicFC (via message_queue) and PiNativeAgent
(via message_queue + _pending_injections for async results).
"""

from __future__ import annotations

import json
import logging
import queue as thread_queue
import time
import uuid
from typing import Any, Dict, List, Optional

from src.ii_agent.core.event import EventType, RealtimeEvent
from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput

logger = logging.getLogger(__name__)

# ── A2UI v0.8 component catalog (OpenClaw-aligned) ───────────────────
# OpenClaw uses exactly 19 native A2UI v0.8 component types, rendered via
# @a2ui/lit web components. No rich types — dashboards are composed from
# Cards, Rows, Columns, and Text. This matches OpenClaw exactly.
#
# Reference: openclaw/apps/shared/OpenClawKit/Tools/CanvasA2UI/bootstrap.js

A2UI_V08_COMPONENTS = {
    # Layout
    "Row": "Horizontal flex container (children laid out left-to-right)",
    "Column": "Vertical flex container (children laid out top-to-bottom)",
    "Card": "Bordered container with padding, used for grouped content",
    "Divider": "Horizontal line separator",
    "Tabs": "Tabbed container with switchable panels",
    "List": "Scrollable vertical list",
    "Modal": "Overlay dialog",
    # Text / media
    "Text": "Text block; supports variant='h1'|'h2'|'h3'|'h4'|'h5'|'body'|'caption'",
    "Image": "Image with variants: icon, avatar, smallFeature, mediumFeature, largeFeature, header",
    "Icon": "Icon glyph",
    "Video": "Video player",
    "AudioPlayer": "Audio playback",
    # Input
    "Button": "Clickable button (triggers action)",
    "TextField": "Single/multi-line text input",
    "CheckBox": "Boolean checkbox input",
    "MultipleChoice": "Radio/select list",
    "Slider": "Range slider",
    "DateTimeInput": "Date and/or time picker",
}


class CanvasTool(LLMTool):
    """Interactive canvas for A2UI v0.8 surfaces (OpenClaw-aligned).

    Uses the A2UI v0.8 component vocabulary exactly as OpenClaw does:
    19 native components (Text, Card, Row, Column, Button, TextField, etc.).
    Dashboards are composed from these primitives — no rich types.
    """

    name = "canvas"

    description = (
        "Interactive canvas for creating A2UI v0.8 surfaces. The tool name is "
        "ALWAYS 'canvas' — pass the operation via the `action` field. Never call "
        "'canvas_eval', 'canvas_create', etc. as separate tools; they do not exist.\n\n"
        "Call pattern: canvas(action='create'|'update'|'eval'|'snapshot'|'delete'|'list_components', ...)\n\n"
        "ONLY use A2UI v0.8 component types — no rich types (DataTable, Chart, "
        "MetricCard, StatusIndicator etc. are NOT supported). Build dashboards "
        "from Card + Row + Column + Text.\n\n"
        "Available A2UI v0.8 components:\n"
        "  Layout: Row, Column, Card, Divider, Tabs, List, Modal\n"
        "  Text/Media: Text (with variant='h1'..'h5'|'body'|'caption'), Image, Icon, Video, AudioPlayer\n"
        "  Input: Button, TextField, CheckBox, MultipleChoice, Slider, DateTimeInput\n\n"
        "Dashboard pattern: Card containing Column, Column containing Rows, "
        "Rows containing Text pairs (label + value). Use Text variant='h3' for "
        "section titles, variant='body' for content, variant='caption' for labels.\n\n"
        "Actions (pass as the `action` param, NOT as the tool name):\n"
        "  - create: Build a new A2UI v0.8 surface\n"
        "  - update: Push incremental changes to an existing surface\n"
        "  - eval: Execute JavaScript in the surface context\n"
        "  - snapshot: Capture current surface state\n"
        "  - delete: Remove a surface\n"
        "  - list_components: Show the 19 A2UI v0.8 component types"
    )

    input_schema = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["create", "update", "eval", "snapshot", "delete", "list_components"],
                "description": "Action to perform on the canvas",
            },
            "surface_id": {
                "type": "string",
                "description": (
                    "Surface identifier. Required for update/eval/snapshot/delete. "
                    "For create, auto-generated if not provided."
                ),
            },
            "a2ui_messages": {
                "type": "string",
                "description": (
                    "JSON string of A2UI v0.8 messages (for 'create' action). "
                    "Array of createSurface, updateComponents, updateDataModel messages. "
                    "ONLY use A2UI v0.8 component types: Row, Column, Card, Divider, "
                    "Tabs, List, Modal, Text, Image, Icon, Video, AudioPlayer, Button, "
                    "TextField, CheckBox, MultipleChoice, Slider, DateTimeInput. "
                    "Any other type (DataTable, Chart, MetricCard etc.) will NOT render."
                ),
            },
            "components": {
                "type": "string",
                "description": (
                    "JSON string of component updates (for 'update' action). "
                    "Array of component definitions to add or modify. "
                    "Existing components with the same ID are replaced."
                ),
            },
            "data": {
                "type": "string",
                "description": (
                    "JSON string of data model updates (for 'update' action). "
                    "Object with path and value for updateDataModel."
                ),
            },
            "code": {
                "type": "string",
                "description": (
                    "JavaScript code to execute on the client (for 'eval' action). "
                    "Runs in the surface context. Can access the DOM, surface state, "
                    "and return values. Example: 'document.querySelector(\"#total\").textContent'"
                ),
            },
            "summary": {
                "type": "string",
                "description": "Optional plain-text summary shown in the chat panel",
            },
        },
        "required": ["action"],
    }

    # Sentinel for ws_server detection
    IS_CANVAS_TOOL = True

    def __init__(
        self,
        message_queue: Any = None,
        pending_injections: Any = None,  # thread_queue.Queue for async results
    ) -> None:
        self._message_queue = message_queue
        self._pending_injections = pending_injections
        # Track active surfaces created by this tool
        self._surfaces: Dict[str, dict] = {}
        # Pending eval results (eval_id → result)
        self._eval_results: Dict[str, Any] = {}
        self._eval_lock = __import__("threading").Lock()

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        action = tool_input["action"]

        if action == "create":
            return self._action_create(tool_input)
        elif action == "update":
            return self._action_update(tool_input)
        elif action == "eval":
            return self._action_eval(tool_input)
        elif action == "snapshot":
            return self._action_snapshot(tool_input)
        elif action == "delete":
            return self._action_delete(tool_input)
        elif action == "list_components":
            return self._action_list_components()
        else:
            return ToolImplOutput(
                tool_output=f"Unknown canvas action: {action}",
                tool_result_message="Invalid action",
            )

    @staticmethod
    def _sanitize_a2ui_messages(messages: List[dict], surface_id: str) -> List[dict]:
        """Fix common LLM format errors in A2UI messages.

        LLMs frequently generate the WRONG format:
            {"type": "createSurface", "surfaceId": "...", "components": [...]}
        Instead of the CORRECT A2UI v0.9 format:
            {"createSurface": {"surfaceId": "...", ...}}

        This sanitizer auto-corrects these mistakes so the frontend
        always receives valid A2UI v0.9 messages.
        """
        sanitized = []
        for msg in messages:
            if not isinstance(msg, dict):
                continue

            # Already correct format — has a top-level A2UI key
            if any(k in msg for k in ("createSurface", "updateComponents",
                                       "updateDataModel", "deleteSurface")):
                sanitized.append(msg)
                continue

            # Wrong format: {"type": "createSurface", ...}
            msg_type = msg.get("type", "")
            if msg_type in ("createSurface", "create_surface", "beginRendering"):
                props = {k: v for k, v in msg.items() if k != "type"}
                if "surfaceId" not in props:
                    props["surfaceId"] = surface_id
                if "catalogId" not in props:
                    props["catalogId"] = "https://a2ui.org/specification/v0_9/basic_catalog.json"
                sanitized.append({"createSurface": props})
                logger.info("[Canvas Sanitizer] Fixed createSurface format")

            elif msg_type in ("updateComponents", "update_components", "surfaceUpdate"):
                props = {k: v for k, v in msg.items() if k != "type"}
                if "surfaceId" not in props:
                    props["surfaceId"] = surface_id
                sanitized.append({"updateComponents": props})
                logger.info("[Canvas Sanitizer] Fixed updateComponents format")

            elif msg_type in ("updateDataModel", "update_data_model", "dataModelUpdate"):
                props = {k: v for k, v in msg.items() if k != "type"}
                if "surfaceId" not in props:
                    props["surfaceId"] = surface_id
                sanitized.append({"updateDataModel": props})
                logger.info("[Canvas Sanitizer] Fixed updateDataModel format")

            elif msg_type in ("deleteSurface", "delete_surface"):
                props = {k: v for k, v in msg.items() if k != "type"}
                sanitized.append({"deleteSurface": props})
                logger.info("[Canvas Sanitizer] Fixed deleteSurface format")

            else:
                # Unknown message — try to infer from contents
                if "components" in msg and "surfaceId" in msg:
                    props = {k: v for k, v in msg.items() if k != "type"}
                    sanitized.append({"updateComponents": props})
                    logger.info("[Canvas Sanitizer] Inferred updateComponents from contents")
                elif "path" in msg and "value" in msg:
                    props = {k: v for k, v in msg.items() if k != "type"}
                    if "surfaceId" not in props:
                        props["surfaceId"] = surface_id
                    sanitized.append({"updateDataModel": props})
                    logger.info("[Canvas Sanitizer] Inferred updateDataModel from contents")
                else:
                    # Pass through as-is (may still fail validation)
                    sanitized.append(msg)
                    logger.warning("[Canvas Sanitizer] Unknown message format: %s",
                                   list(msg.keys())[:5])

        return sanitized

    def _action_create(self, tool_input: dict) -> ToolImplOutput:
        """Create a new surface with rich component support."""
        raw = tool_input.get("a2ui_messages", "[]")
        summary = tool_input.get("summary", "")
        surface_id = tool_input.get("surface_id", f"canvas-{uuid.uuid4().hex[:8]}")

        # Parse messages
        if isinstance(raw, list):
            messages = raw
        else:
            try:
                messages = json.loads(raw)
            except json.JSONDecodeError as e:
                return ToolImplOutput(
                    tool_output=f"Invalid JSON in a2ui_messages: {e}",
                    tool_result_message="JSON parse error",
                )

        if not isinstance(messages, list) or not messages:
            return ToolImplOutput(
                tool_output="a2ui_messages must be a non-empty JSON array.",
                tool_result_message="Empty messages",
            )

        # ── Sanitize: fix common LLM format errors ─────────────────────
        messages = self._sanitize_a2ui_messages(messages, surface_id)

        # Ensure createSurface is present
        first = messages[0] if messages else {}
        if "createSurface" not in first:
            messages.insert(0, {
                "createSurface": {
                    "surfaceId": surface_id,
                    "catalogId": "https://a2ui.org/specification/v0_9/basic_catalog.json",
                    "theme": {
                        "primaryColor": "#004C97",
                        "agentDisplayName": "Canvas",
                    },
                }
            })
        else:
            surface_id = first["createSurface"].get("surfaceId", surface_id)

        # OpenClaw alignment: A2UI v0.8 only. No runtime transform — if the LLM
        # emits a non-v0.8 component type, the frontend silently skips it.
        # The tool description + system prompt enforce the 18 valid types.

        # Validate and repair
        try:
            from src.ii_agent.prompts.a2ui_validator import validate_and_repair
            repaired, errors, log = validate_and_repair(messages)
            messages = repaired
        except Exception:
            pass  # Non-fatal

        # Track the surface
        self._surfaces[surface_id] = {
            "messages": messages,
            "created_at": time.time(),
        }

        # Emit A2UI_SURFACE event
        self._emit_event(EventType.A2UI_SURFACE, {
            "messages": messages,
            "surface_id": surface_id,
            "summary": summary or f"Canvas surface '{surface_id}' created.",
        })

        return ToolImplOutput(
            tool_output=(
                f"Canvas surface '{surface_id}' created with {len(messages)} messages. "
                f"Displaying in FORM tab. Use canvas(action='update') to modify, "
                f"canvas(action='eval') to run client-side JS, or "
                f"canvas(action='snapshot') to capture state."
            ),
            tool_result_message=f"Canvas '{surface_id}' created",
            auxiliary_data={"surface_id": surface_id, "canvas": True},
        )

    def _action_update(self, tool_input: dict) -> ToolImplOutput:
        """Push incremental updates to an existing surface."""
        surface_id = tool_input.get("surface_id")
        if not surface_id:
            return ToolImplOutput(
                tool_output="Error: 'surface_id' required for update action.",
                tool_result_message="Missing surface_id",
            )

        update_messages = []

        # Component updates
        raw_components = tool_input.get("components")
        if raw_components:
            if isinstance(raw_components, str):
                try:
                    components = json.loads(raw_components)
                except json.JSONDecodeError as e:
                    return ToolImplOutput(
                        tool_output=f"Invalid JSON in components: {e}",
                        tool_result_message="JSON parse error",
                    )
            else:
                components = raw_components

            if isinstance(components, list) and components:
                # OpenClaw alignment: pass components through as-is. Frontend
                # silently skips any non-A2UI-v0.8 component type.
                update_messages.append({
                    "updateComponents": {
                        "surfaceId": surface_id,
                        "components": components,
                    }
                })

        # Data model updates
        raw_data = tool_input.get("data")
        if raw_data:
            if isinstance(raw_data, str):
                try:
                    data = json.loads(raw_data)
                except json.JSONDecodeError as e:
                    return ToolImplOutput(
                        tool_output=f"Invalid JSON in data: {e}",
                        tool_result_message="JSON parse error",
                    )
            else:
                data = raw_data

            if isinstance(data, dict):
                path = data.get("path", "/data")
                value = data.get("value", data)
                update_messages.append({
                    "updateDataModel": {
                        "surfaceId": surface_id,
                        "path": path,
                        "value": value,
                    }
                })

        if not update_messages:
            return ToolImplOutput(
                tool_output="No updates provided. Specify 'components' and/or 'data'.",
                tool_result_message="No updates",
            )

        # Emit update event (reuse A2UI_SURFACE with update flag)
        self._emit_event(EventType.A2UI_SURFACE, {
            "messages": update_messages,
            "surface_id": surface_id,
            "is_update": True,
            "summary": tool_input.get("summary", ""),
        })

        return ToolImplOutput(
            tool_output=(
                f"Surface '{surface_id}' updated with {len(update_messages)} message(s). "
                f"Changes applied to FORM tab."
            ),
            tool_result_message=f"Canvas '{surface_id}' updated",
        )

    def _action_eval(self, tool_input: dict) -> ToolImplOutput:
        """Execute JavaScript on the client in the surface context."""
        surface_id = tool_input.get("surface_id")
        code = tool_input.get("code")

        if not surface_id:
            return ToolImplOutput(
                tool_output="Error: 'surface_id' required for eval action.",
                tool_result_message="Missing surface_id",
            )
        if not code:
            return ToolImplOutput(
                tool_output="Error: 'code' required for eval action.",
                tool_result_message="Missing code",
            )

        eval_id = str(uuid.uuid4())

        # Emit eval request event
        self._emit_event(EventType.A2UI_EVAL, {
            "eval_id": eval_id,
            "surface_id": surface_id,
            "code": code,
        })

        # For now, eval is fire-and-forget from the tool's perspective.
        # The result comes back asynchronously via A2UI_EVAL_RESULT event
        # and gets injected into the agent's _pending_injections queue.
        return ToolImplOutput(
            tool_output=(
                f"JavaScript eval dispatched to surface '{surface_id}'.\n"
                f"  eval_id: {eval_id}\n"
                f"  code: {code[:200]}{'...' if len(code) > 200 else ''}\n\n"
                f"The result will be delivered asynchronously. "
                f"If you need the result, wait for it to appear as a notification."
            ),
            tool_result_message=f"Eval dispatched to '{surface_id}'",
            auxiliary_data={"eval_id": eval_id, "surface_id": surface_id},
        )

    def _action_snapshot(self, tool_input: dict) -> ToolImplOutput:
        """Request the client to capture current surface state."""
        surface_id = tool_input.get("surface_id")
        if not surface_id:
            return ToolImplOutput(
                tool_output="Error: 'surface_id' required for snapshot action.",
                tool_result_message="Missing surface_id",
            )

        snapshot_id = str(uuid.uuid4())

        # Emit snapshot request event
        self._emit_event(EventType.A2UI_SNAPSHOT_REQUEST, {
            "snapshot_id": snapshot_id,
            "surface_id": surface_id,
        })

        # Snapshot result comes back asynchronously
        return ToolImplOutput(
            tool_output=(
                f"Snapshot requested for surface '{surface_id}'.\n"
                f"  snapshot_id: {snapshot_id}\n\n"
                f"The captured state will be delivered asynchronously as a notification."
            ),
            tool_result_message=f"Snapshot requested for '{surface_id}'",
            auxiliary_data={"snapshot_id": snapshot_id, "surface_id": surface_id},
        )

    def _action_delete(self, tool_input: dict) -> ToolImplOutput:
        """Delete a surface."""
        surface_id = tool_input.get("surface_id")
        if not surface_id:
            return ToolImplOutput(
                tool_output="Error: 'surface_id' required for delete action.",
                tool_result_message="Missing surface_id",
            )

        # Remove from tracking
        self._surfaces.pop(surface_id, None)

        # Emit deleteSurface message
        self._emit_event(EventType.A2UI_SURFACE, {
            "messages": [{"deleteSurface": {"surfaceId": surface_id}}],
            "surface_id": surface_id,
            "summary": f"Surface '{surface_id}' deleted.",
        })

        return ToolImplOutput(
            tool_output=f"Surface '{surface_id}' deleted.",
            tool_result_message=f"Canvas '{surface_id}' deleted",
        )

    def _action_list_components(self) -> ToolImplOutput:
        """List A2UI v0.8 native component types (OpenClaw-aligned)."""
        lines = ["A2UI v0.8 Component Types (OpenClaw-aligned):\n"]
        lines.append("These are the 19 native A2UI types. Compose dashboards "
                     "from these primitives — no rich types.\n")

        for comp_type, desc in A2UI_V08_COMPONENTS.items():
            lines.append(f"  {comp_type}: {desc}")

        lines.append("\nDashboard pattern:")
        lines.append("  Card → Column → Row(s) → Text pairs (label + value)")
        lines.append("  Use variant='h3' for titles, 'body' for content, 'caption' for labels.")

        return ToolImplOutput(
            tool_output="\n".join(lines),
            tool_result_message="Listed A2UI v0.8 components",
        )

    # ── A2UI v0.8 enforcement (OpenClaw alignment) ───────────────────
    # No runtime transform / rejection. The tool description tells the LLM to
    # use only the 18 valid A2UI v0.8 types; the frontend silently skips any
    # non-v0.8 type (matching OpenClaw's @a2ui/lit behaviour).

    # ── Event emission ────────────────────────────────────────────────

    def _emit_event(self, event_type: EventType, content: dict) -> None:
        """Emit a RealtimeEvent via the message queue."""
        if self._message_queue is None:
            logger.warning("Canvas tool has no message_queue — cannot emit events")
            return

        event = RealtimeEvent(type=event_type, content=content)
        try:
            self._message_queue.put_nowait(event)
        except Exception as e:
            logger.error("Canvas event emission failed: %s", e)

    def get_tool_start_message(self, tool_input: dict[str, Any]) -> str:
        action = tool_input.get("action", "")
        surface_id = tool_input.get("surface_id", "")
        if action == "create":
            return f"Creating canvas surface..."
        elif action == "update":
            return f"Updating surface '{surface_id}'..."
        elif action == "eval":
            return f"Running JS on surface '{surface_id}'..."
        elif action == "snapshot":
            return f"Capturing snapshot of '{surface_id}'..."
        return f"Canvas action: {action}"
