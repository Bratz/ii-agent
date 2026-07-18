# src/ii_agent/tools/conversation_report_tool.py
"""
Conversation Report Tool — scans message history, extracts reportable outputs,
and presents them as selectable items (like Claude Code's VS Code selection UI).

The frontend renders a ```report_selector block as interactive checkboxes.
User selections come back as a regular chat message which the agent parses
and feeds into generate_pdf_report.
"""

import json
import hashlib
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from src.ii_agent.llm.base import (
    TextPrompt,
    TextResult,
    ToolCall,
    ToolFormattedResult,
)
from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput

logger = logging.getLogger("ConversationReportTool")


# ── Constants ─────────────────────────────────────────────────────────────────

# Tool names whose outputs are reportable
REPORTABLE_TOOLS = {
    "invoke_banking_api",
    "invoke_api_endpoint",
    "list_banking_apis",
    "list_api_endpoints",
    "get_api_structure",
    "get_api_endpoint_schema",
    "return_control_to_user",
    "message_user",
    "generate_chart",
}

# Tool outputs that are just plumbing / not user-facing data
SKIP_OUTPUTS = {
    "Sent message to user",
    "Task completed",
    "Processing complete.",
}

# Minimum content length to be considered reportable
MIN_CONTENT_LENGTH = 40


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_id(content: str, index: int) -> str:
    """Deterministic short id from content hash + index."""
    h = hashlib.md5(content[:200].encode(errors="replace")).hexdigest()[:6]
    return f"{index}_{h}"


def _infer_title(tool_name: str, tool_input: Any, content: str) -> str:
    """Infer a human-readable title from the tool call context."""
    if tool_name in ("return_control_to_user", "message_user"):
        # Try to extract a heading from the content
        for line in content.split("\n")[:5]:
            line = line.strip().lstrip("#").strip()
            if 10 < len(line) < 80 and not line.startswith("{") and not line.startswith("["):
                return line
        return "Agent Summary"

    if tool_name == "generate_chart":
        if isinstance(tool_input, dict):
            return tool_input.get("title", "Chart Output")
        return "Chart Output"

    if tool_name in ("invoke_banking_api", "invoke_api_endpoint"):
        if isinstance(tool_input, dict):
            endpoint = tool_input.get("endpoint_name", tool_input.get("api_name", ""))
            if endpoint:
                # Convert camelCase to Title Case
                title = re.sub(r"([a-z])([A-Z])", r"\1 \2", endpoint)
                return title.replace("_", " ").title()
        return "Banking API Result"

    if tool_name in ("list_banking_apis", "list_api_endpoints"):
        return "Available Banking APIs"

    if tool_name in ("get_api_structure", "get_api_endpoint_schema"):
        if isinstance(tool_input, dict):
            ep = tool_input.get("endpoint_name", tool_input.get("api_name", ""))
            if ep:
                return f"API Schema: {ep}"
        return "API Schema"

    return tool_name.replace("_", " ").title()


def _infer_type(tool_name: str, content: str) -> str:
    """Infer the content type: table, chart, summary, or data."""
    if tool_name == "generate_chart":
        return "chart"
    if tool_name in ("return_control_to_user", "message_user"):
        if "|" in content and "---" in content:
            return "table"
        return "summary"
    # Banking API results are typically JSON → data/table
    if any(marker in content[:200] for marker in ['"accounts"', '"transactions"', '"loans"', '"deposits"', '"balance"']):
        return "data"
    if "|" in content and "---" in content:
        return "table"
    return "data"


def _make_preview(content: str, max_len: int = 120) -> str:
    """Create a short preview string from content."""
    # Strip markdown formatting
    preview = re.sub(r"[#*_`|]", "", content)
    preview = re.sub(r"\n+", " ", preview).strip()
    # Strip JSON noise
    preview = re.sub(r"[{}\[\]\"]", "", preview)[:max_len]
    if len(preview) == max_len:
        preview = preview[:max_len - 1] + "…"
    return preview.strip()


def _count_data_items(content: str) -> Optional[int]:
    """Try to count how many data rows/items are in the content."""
    # Count markdown table rows
    rows = [l for l in content.split("\n") if l.strip().startswith("|") and "---" not in l]
    if len(rows) > 1:
        return len(rows) - 1  # minus header

    # Try JSON array
    try:
        data = json.loads(content)
        if isinstance(data, list):
            return len(data)
        if isinstance(data, dict):
            for v in data.values():
                if isinstance(v, list):
                    return len(v)
    except (json.JSONDecodeError, TypeError):
        pass

    return None


# ── Main Scanner ──────────────────────────────────────────────────────────────

def scan_conversation_for_reportable_items(
    message_history: MessageHistory,
) -> List[Dict[str, Any]]:
    """
    Walk the conversation history and extract reportable items.

    Returns a list of dicts:
    [
        {
            "id": "3_a1b2c3",
            "title": "Account Balances",
            "type": "table",          # table | chart | summary | data
            "preview": "8 accounts...",
            "item_count": 8,           # number of data rows/items (if detectable)
            "tool_name": "invoke_banking_api",
            "turn_index": 3,           # which turn in message_history
            "content": "..."           # the full raw content (for PDF generation)
        },
        ...
    ]
    """
    items: List[Dict[str, Any]] = []
    seen_content_hashes = set()
    messages = message_history.get_messages_for_llm()

    # We need to pair tool calls with their results.
    # Walk through turns and track ToolCall → ToolFormattedResult pairs.
    pending_calls: Dict[str, Dict[str, Any]] = {}  # tool_call_id → {tool_name, tool_input}

    for turn_idx, turn in enumerate(messages):
        for block in turn:
            # Track tool calls for context
            if isinstance(block, ToolCall):
                pending_calls[block.tool_call_id] = {
                    "tool_name": block.tool_name,
                    "tool_input": block.tool_input,
                }

            # Extract reportable tool results
            elif isinstance(block, ToolFormattedResult):
                tool_name = block.tool_name
                if tool_name not in REPORTABLE_TOOLS:
                    continue

                # Get the content string
                if isinstance(block.tool_output, list):
                    content_parts = []
                    for part in block.tool_output:
                        if isinstance(part, dict) and part.get("type") == "text":
                            content_parts.append(part.get("text", ""))
                        elif isinstance(part, str):
                            content_parts.append(part)
                    content = "\n".join(content_parts)
                else:
                    content = str(block.tool_output)

                # Skip trivial outputs
                if content.strip() in SKIP_OUTPUTS:
                    continue
                if len(content.strip()) < MIN_CONTENT_LENGTH:
                    continue

                # Dedup by content hash
                content_hash = hashlib.md5(content[:500].encode(errors="replace")).hexdigest()
                if content_hash in seen_content_hashes:
                    continue
                seen_content_hashes.add(content_hash)

                # Get paired tool call info
                call_info = pending_calls.get(block.tool_call_id, {})
                tool_input = call_info.get("tool_input", {})

                title = _infer_title(tool_name, tool_input, content)
                content_type = _infer_type(tool_name, content)
                preview = _make_preview(content)
                item_count = _count_data_items(content)

                item = {
                    "id": _make_id(content, len(items) + 1),
                    "title": title,
                    "type": content_type,
                    "preview": preview,
                    "tool_name": tool_name,
                    "turn_index": turn_idx,
                    "content": content,
                }
                if item_count is not None:
                    item["item_count"] = item_count

                items.append(item)

            # Also capture substantial TextResult from assistant (formatted summaries)
            elif isinstance(block, TextResult):
                text = block.text.strip()
                if len(text) < MIN_CONTENT_LENGTH:
                    continue
                # Only capture if it looks like a data summary (has tables or bullet points)
                has_structure = (
                    "|" in text and "---" in text  # markdown table
                ) or (
                    text.count("\n- ") >= 3         # bullet list
                ) or (
                    text.count("\n* ") >= 3         # bullet list
                )
                if not has_structure:
                    continue

                content_hash = hashlib.md5(text[:500].encode(errors="replace")).hexdigest()
                if content_hash in seen_content_hashes:
                    continue
                seen_content_hashes.add(content_hash)

                title = "Agent Summary"
                for line in text.split("\n")[:5]:
                    line = line.strip().lstrip("#").strip()
                    if 10 < len(line) < 80 and not line.startswith("{"):
                        title = line
                        break

                items.append({
                    "id": _make_id(text, len(items) + 1),
                    "title": title,
                    "type": "summary",
                    "preview": _make_preview(text),
                    "tool_name": "agent_response",
                    "turn_index": turn_idx,
                    "content": text,
                })

    return items


# ── The LLM Tool ──────────────────────────────────────────────────────────────

class PrepareReportTool(LLMTool):
    """
    Scan conversation history and present reportable outputs as selectable items.

    The frontend renders the output as interactive checkboxes. The user picks
    which conversation outputs to include, then the agent calls generate_pdf_report.
    """

    name = "prepare_report"
    description = """\
Scan the conversation history and present all data outputs as selectable items
for the user to choose from. Use this when the user asks to "generate a report",
"create a PDF", "export", or "download".

This tool:
1. Scans all past conversation turns
2. Extracts reportable outputs (banking API results, summaries, charts, tables)
3. Returns them as a selectable list in the UI (checkboxes)
4. The user selects which items to include in the report

After the user makes their selection, call generate_pdf_report with the selected data.

DO NOT call this tool if the conversation has no prior data outputs — instead,
tell the user to first query some banking data, then ask for a report."""

    input_schema = {
        "type": "object",
        "properties": {
            "include_summaries": {
                "type": "boolean",
                "description": "Include agent text summaries in addition to raw data outputs. Default: true",
                "default": True,
            },
        },
        "required": [],
    }

    def run_impl(
        self,
        tool_input: Dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        """Scan history and return selectable items."""
        if message_history is None:
            return ToolImplOutput(
                tool_output="Error: No conversation history available.",
                tool_result_message="No history to scan",
            )

        include_summaries = tool_input.get("include_summaries", True)

        items = scan_conversation_for_reportable_items(message_history)

        if not include_summaries:
            items = [i for i in items if i["type"] != "summary"]

        if not items:
            return ToolImplOutput(
                tool_output=(
                    "No reportable data found in the conversation. "
                    "The user needs to query some banking data first "
                    "(e.g., account balances, transactions, loan details) "
                    "before generating a report."
                ),
                tool_result_message="No reportable items found",
                auxiliary_data={"item_count": 0},
            )

        # Build the selector block for the frontend
        # Strip the heavy 'content' field from the UI payload (frontend doesn't need it)
        ui_items = []
        for item in items:
            ui_item = {
                "id": item["id"],
                "title": item["title"],
                "type": item["type"],
                "preview": item["preview"],
            }
            if "item_count" in item:
                ui_item["item_count"] = item["item_count"]
            ui_items.append(ui_item)

        selector_json = json.dumps(ui_items, indent=2)
        selector_block = f"```report_selector\n{selector_json}\n```"

        # Also store the full items (with content) in auxiliary_data
        # so the agent can access them when generating the PDF
        logger.info(f"Found {len(items)} reportable items in conversation history")

        return ToolImplOutput(
            tool_output=selector_block,
            tool_result_message=f"Found {len(items)} reportable items",
            auxiliary_data={
                "item_count": len(items),
                "items": items,  # full items with content — for agent use
            },
        )

    def get_tool_start_message(self, tool_input: Dict[str, Any]) -> str:
        return "Scanning conversation for reportable data..."