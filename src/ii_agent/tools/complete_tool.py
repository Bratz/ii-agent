"""Tool for indicating task completion and returning A2UI surfaces."""

import json
from typing import Any, List, Optional
from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput


class CompleteTool(LLMTool):
    name = "complete"
    """The model should call this tool when it is done with the task."""

    description = "Call this tool when you are done with the task, and supply your answer or summary."
    input_schema = {
        "type": "object",
        "properties": {
            "answer": {
                "type": "string",
                "description": "The answer to the question, or final summary of actions taken to accomplish the task.",
            },
        },
        "required": ["answer"],
    }

    def __init__(self):
        super().__init__()
        self.answer: str = ""

    @property
    def should_stop(self):
        return self.answer != ""

    def reset(self):
        self.answer = ""

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        assert tool_input["answer"], "Model returned empty answer"
        self.answer = tool_input["answer"]
        return ToolImplOutput("Task completed", "Task completed")

    def get_tool_start_message(self, tool_input: dict[str, Any]) -> str:
        return ""


class ReturnControlToUserTool(LLMTool):
    name = "return_control_to_user"
    
    description = """\
Return control back to the user with a formatted response. You MUST provide a clear, \
well-formatted message summarizing your findings or actions. Do NOT call this tool with \
an empty message — always include a human-readable summary of the data you retrieved or \
the task you completed. Format the response with clear sections, tables where appropriate, \
and highlight key information.

Use this tool when:
* You have completed your task — include a formatted summary of results in the message
* You have asked a question or provided options — include the question/options in the message
* You are waiting for the user's response — explain what you need in the message
This tool signals a handoff point. The message you provide will be displayed directly to the user."""

    input_schema = {
        "type": "object",
        "properties": {
            "message": {
                "type": "string",
                "description": "A clear, well-formatted response to show the user. Must contain a human-readable summary of findings, data, or actions taken. Use markdown formatting with headers, tables, and bullet points for clarity. NEVER leave this empty.",
            },
        },
        "required": ["message"],
    }

    def __init__(self):
        super().__init__()
        self.answer: str = ""

    @property
    def should_stop(self):
        return self.answer != ""

    def reset(self):
        self.answer = ""

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        message = tool_input.get("message", "").strip()
        if not message:
            # If model still sends empty message, set a fallback
            self.answer = "Task completed"
        else:
            self.answer = message
        return ToolImplOutput(self.answer, "Task completed")

    def get_tool_start_message(self, tool_input: dict[str, Any]) -> str:
        return ""


# ── A2UI v0.9 ────────────────────────────────────────────────────────────────

class ReturnA2UIToUserTool(LLMTool):
    """
    Returns an A2UI v0.9 surface to the user's FORM tab.

    The agent provides:
      - a2ui_messages: a JSON array of A2UI v0.9 server→client messages
        (createSurface, updateComponents, updateDataModel) as a JSON string.
      - summary: optional plain-text summary shown in the chat panel.

    Wire-protocol: ws_server.py detects this tool result and emits an
    EventType.A2UI_SURFACE event carrying the messages list.  The frontend
    receives {"type": "a2ui_surface", "content": {"messages": [...],
    "summary": "..."}} and feeds it into @xpert-ai/a2ui-react via
    processMessages().
    """

    name = "return_a2ui_to_user"

    description = """\
Present a rich interactive form or display surface to the user using the A2UI v0.9 protocol.
Use this when you need to:
  - Collect structured input (forms, filters, date pickers, dropdowns)
  - Display tabular or card-based banking data that benefits from native UI widgets
  - Show multi-step workflows that need validation

HOW TO USE
1. Build a JSON array of A2UI v0.9 server→client messages (see format below).
2. Pass them as the `a2ui_messages` string parameter.
3. Optionally pass a plain-text `summary` for the chat panel.

─── A2UI v0.9 MESSAGE FORMAT ────────────────────────────────────────────────
The catalogId is: https://a2ui.org/specification/v0_9/basic_catalog.json

Every surface needs exactly THREE messages, in order:

  1. createSurface   – initialise the surface
  2. updateComponents – flat adjacency list of all component definitions
  3. updateDataModel  – initial data (paths use RFC 6901 JSON Pointer syntax)

─── COMPONENT RULES ─────────────────────────────────────────────────────────
• Every component: {"id": "<unique>", "component": "<Type>", ...properties}
• Exactly ONE component with id == "root" — it is the tree root
• Container children reference IDs: {"id": "root", "component": "Column", "children": ["hdr", "form"]}
• Data binding: {"path": "/field/name"} for absolute, {"path": "field"} for relative
• Available components: Text, Image, Icon, Row, Column, List, Card, Tabs, Modal,
  Divider, Button, TextField, CheckBox, ChoicePicker, Slider, DateTimeInput
• Button action: {"action": {"call": "submit"}} sends action to server

─── MINIMAL EXAMPLE ─────────────────────────────────────────────────────────
[
  {"createSurface": {"surfaceId": "bancs-form",
                     "catalogId": "https://a2ui.org/specification/v0_9/basic_catalog.json",
                     "theme": {"primaryColor": "#004C97", "agentDisplayName": "TCS BaNCS"}}},

  {"updateComponents": {"surfaceId": "bancs-form", "components": [
    {"id": "root",   "component": "Column", "children": ["title", "acctField", "submitBtn"]},
    {"id": "title",  "component": "Text",   "text": "Account Lookup", "variant": "h2"},
    {"id": "acctField", "component": "TextField",
     "label": "Account Number", "value": {"path": "/form/accountNumber"}, "variant": "shortText"},
    {"id": "submitBtn", "component": "Button",
     "child": "submitLabel", "variant": "primary",
     "action": {"call": "submit"}},
    {"id": "submitLabel", "component": "Text", "text": "Search"}
  ]}},

  {"updateDataModel": {"surfaceId": "bancs-form",
                       "path": "/form",
                       "value": {"accountNumber": ""}}}
]

─── BANKING-SPECIFIC TIPS ───────────────────────────────────────────────────
• Use ChoicePicker for account type dropdowns
• Use DateTimeInput with enableDate:true for transaction date ranges
• For account lists, use a List component with a Card template
• Always bind input values to /form/* paths so they come back in the action context
"""

    input_schema = {
        "type": "object",
        "properties": {
            "a2ui_messages": {
                "type": "string",
                "description": (
                    "JSON string of a list of A2UI v0.9 server→client messages "
                    "(createSurface, updateComponents, updateDataModel). "
                    "Must be valid JSON. The array must start with a createSurface message."
                ),
            },
            "summary": {
                "type": "string",
                "description": (
                    "Optional plain-text or markdown summary shown in the chat panel "
                    "alongside the form surface. Use this to explain what the form does."
                ),
            },
        },
        "required": ["a2ui_messages"],
    }

    # ── sentinel so ws_server can detect this is an A2UI tool stop ──────────
    IS_A2UI_TOOL = True

    def __init__(self):
        super().__init__()
        self.answer: str = ""
        self.a2ui_messages: List[dict] = []
        self.surface_id: str = ""

    @property
    def should_stop(self):
        return self.answer != ""

    def reset(self):
        self.answer = ""
        self.a2ui_messages = []
        self.surface_id = ""

    # ── exposed so ws_server can retrieve parsed payload ───────────────────
    def get_a2ui_payload(self) -> dict:
        """Return the structured payload to embed in EventType.A2UI_SURFACE."""
        return {
            "messages": self.a2ui_messages,
            "surface_id": self.surface_id,
            "summary": self.answer,
        }

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        raw = tool_input.get("a2ui_messages", "[]")
        # Handle case where LLM passes a list directly (already parsed by framework)
        if isinstance(raw, list):
            parsed: List[dict] = raw
        else:
            raw = raw.strip()
            summary_input = tool_input.get("summary", "")
            summary = summary_input.strip() if isinstance(summary_input, str) else str(summary_input)

            # ── Parse and validate ─────────────────────────────────────────────
            # LLMs sometimes produce trailing text or multiple JSON blocks.
            # Extract the first top-level JSON array from the string.
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                # Try to extract a JSON array: find first [ and its matching ]
                start = raw.find("[")
                if start != -1:
                    depth = 0
                    end = start
                    for i in range(start, len(raw)):
                        if raw[i] == "[":
                            depth += 1
                        elif raw[i] == "]":
                            depth -= 1
                            if depth == 0:
                                end = i + 1
                                break
                    try:
                        parsed = json.loads(raw[start:end])
                    except json.JSONDecodeError as exc2:
                        error_msg = f"[A2UI] Invalid JSON in a2ui_messages: {exc2}"
                        self.answer = summary or "A2UI surface ready."
                        self.a2ui_messages = []
                        return ToolImplOutput(error_msg, error_msg)
                else:
                    error_msg = "[A2UI] No JSON array found in a2ui_messages"
                    self.answer = summary or "A2UI surface ready."
                    self.a2ui_messages = []
                    return ToolImplOutput(error_msg, error_msg)

        summary = tool_input.get("summary", "")
        if isinstance(summary, str):
            summary = summary.strip()
        else:
            summary = str(summary)

        if not isinstance(parsed, list) or len(parsed) == 0:
            error_msg = "[A2UI] a2ui_messages must be a non-empty JSON array."
            self.answer = summary or "A2UI surface ready."
            self.a2ui_messages = []
            return ToolImplOutput(error_msg, error_msg)

                # ── Validate and auto-repair A2UI messages ─────────────────────────
        try:
            from src.ii_agent.prompts.a2ui_validator import validate_and_repair
            repaired_msgs, remaining_errors, repair_log = validate_and_repair(parsed)
            
            if repair_log:
                import logging
                logger = logging.getLogger("a2ui_validator")
                for entry in repair_log:
                    logger.info(f"[A2UI Repair] {entry}")
            
            hard_errors = [e for e in remaining_errors if e.severity == "error"]
            if hard_errors:
                error_summary = "; ".join(e.message for e in hard_errors[:3])
                import logging
                logging.getLogger("a2ui_validator").error(
                    f"[A2UI] {len(hard_errors)} unrecoverable error(s): {error_summary}"
                )
                # Still proceed with best-effort output
            
            parsed = repaired_msgs
        except Exception as val_err:
            import logging
            logging.getLogger("a2ui_validator").warning(
                f"[A2UI] Validator failed (non-fatal): {val_err}"
            )
        # ── Extract surface ID from the first createSurface message ────────
        first = parsed[0]
        if "createSurface" in first:
            self.surface_id = first["createSurface"].get("surfaceId", "bancs-surface")
        else:
            # Agent omitted createSurface — inject a default one
            self.surface_id = "bancs-surface"
            parsed.insert(0, {
                "createSurface": {
                    "surfaceId": self.surface_id,
                    "catalogId": "https://a2ui.org/specification/v0_9/basic_catalog.json",
                    "theme": {
                        "primaryColor": "#004C97",
                        "agentDisplayName": "TCS BaNCS Agent",
                    },
                }
            })

        self.a2ui_messages = parsed
        self.answer = summary if summary else f"A2UI surface '{self.surface_id}' is ready."

        success_msg = (
            f"[A2UI] Surface '{self.surface_id}' created with "
            f"{len(self.a2ui_messages)} message(s). Displaying in FORM tab."
        )
        return ToolImplOutput(success_msg, success_msg)

    def get_tool_start_message(self, tool_input: dict[str, Any]) -> str:
        return ""