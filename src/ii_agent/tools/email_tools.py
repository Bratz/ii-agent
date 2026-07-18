"""First-class LLM email tools — wrapping existing ii_mail.py CLI functions.

Provides email_send, email_draft, email_search, email_read, email_folders
as structured LLM tools that appear in the LLM's ``tools`` API parameter.
The LLM calls these by name (e.g. ``email_send(to=..., subject=..., body=...)``)
instead of guessing CLI syntax through a generic ``bash`` tool.

Each tool delegates to the proven ``ii_mail.py`` CLI functions (``cmd_send``,
``cmd_search``, ``cmd_read``, ``cmd_draft``, ``cmd_folders``), capturing their
JSON stdout output as tool results.  The transport layer (SMTP/IMAP or gog
CLI over HTTPS) is resolved automatically inside ii_mail.py — these tools
are transport-agnostic.

Approval flow:
- ``email_send`` and ``email_draft`` require user approval via the same
  ``_message_queue`` + ``_pending`` pattern used by ``BashTool`` and
  ``ApprovalTool``.  The ``ws_server.py`` approval handler auto-discovers
  any tool with a ``_pending`` dict attribute (line 1466).
- ``email_search``, ``email_read``, ``email_folders`` are read-only and
  skip approval entirely.

Transport availability (checked by ``email_tools_available()``):
- SMTP mode: II_MAIL_USER + II_MAIL_PASSWORD env vars set
- gog mode: ``gog`` binary on PATH (Gmail API over HTTPS, port 443)
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import logging
import os
import shutil
import time
import uuid
from typing import Any, Dict, List, Optional

from src.ii_agent.core.event import EventType, RealtimeEvent
from src.ii_agent.tools.base import LLMTool, ToolImplOutput

# Import the existing ii_mail CLI functions
from src.ii_agent.cli.ii_mail import (
    cmd_draft,
    cmd_folders,
    cmd_read,
    cmd_search,
    cmd_send,
)

logger = logging.getLogger(__name__)

# Approval timeout — matches BashTool / ApprovalTool (2 minutes)
_APPROVAL_TIMEOUT_SECONDS = 120


# ── Approval mixin ────────────────────────────────────────────────
# Shared approval logic for email_send and email_draft.  Uses the
# same _message_queue + _pending pattern as BashTool so that
# ws_server.py's approval_response handler auto-discovers it.


class _ApprovableEmailTool(LLMTool):
    """Base class for email tools that require user approval."""

    def __init__(self, message_queue: Optional[asyncio.Queue] = None):
        self._message_queue = message_queue
        self._pending: Dict[str, Optional[bool]] = {}

    def _request_approval(
        self,
        action_description: str,
        risk_level: str = "high",
    ) -> bool:
        """Request approval via WebSocket (web mode) or console (CLI mode).

        Returns True if approved, False if denied or timed out.
        """
        if self._message_queue is not None:
            return self._request_web_approval(action_description, risk_level)
        else:
            return self._request_cli_approval(action_description)

    def _request_web_approval(
        self, action_description: str, risk_level: str
    ) -> bool:
        """Emit APPROVAL_REQUIRED event and poll for response."""
        approval_id = str(uuid.uuid4())
        self._pending[approval_id] = None

        event = RealtimeEvent(
            type=EventType.APPROVAL_REQUIRED,
            content={
                "approval_id": approval_id,
                "action_description": action_description,
                "command": action_description,
                "risk_level": risk_level,
            },
        )
        self._message_queue.put_nowait(event)
        logger.info(
            "Email approval requested (risk=%s): %s",
            risk_level,
            action_description[:200],
        )

        # Poll for response
        start = time.time()
        while time.time() - start < _APPROVAL_TIMEOUT_SECONDS:
            result = self._pending.get(approval_id)
            if result is not None:
                del self._pending[approval_id]
                logger.info(
                    "Email %s: %s",
                    "approved" if result else "denied",
                    action_description[:100],
                )
                return result
            time.sleep(0.5)

        # Timeout → deny
        self._pending.pop(approval_id, None)
        logger.warning("Email approval timed out: %s", action_description[:100])
        return False

    def _request_cli_approval(self, action_description: str) -> bool:
        """Fallback: console input() for CLI mode."""
        try:
            confirmation = input(
                f"Approve this email action?\n{action_description}\n(y/n): "
            )
            return confirmation.strip().lower() in ("y", "yes")
        except (EOFError, OSError):
            logger.warning("Console input unavailable — denying email action")
            return False


def _capture_cmd_output(func, namespace: argparse.Namespace) -> str:
    """Call an ii_mail cmd_* function and capture its stdout JSON output."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        func(namespace)
    return buf.getvalue().strip()


# ── EmailSendTool ─────────────────────────────────────────────────


class EmailSendTool(_ApprovableEmailTool):
    """Send an email.  Requires user approval before sending."""

    name = "email_send"

    description = (
        "Send an email message. Requires recipient, subject, and body. "
        "Optionally supports CC, BCC, and HTML body. "
        "This action will ask the user for approval before actually sending."
    )

    input_schema = {
        "type": "object",
        "properties": {
            "to": {
                "type": "string",
                "description": "Recipient email address",
            },
            "subject": {
                "type": "string",
                "description": "Email subject line",
            },
            "body": {
                "type": "string",
                "description": "Email body content (plain text, or HTML if html=true)",
            },
            "cc": {
                "type": "string",
                "description": "CC recipients (comma-separated)",
            },
            "bcc": {
                "type": "string",
                "description": "BCC recipients (comma-separated)",
            },
            "html": {
                "type": "boolean",
                "description": "Whether the body is HTML",
                "default": False,
            },
        },
        "required": ["to", "subject", "body"],
    }

    def run_impl(
        self,
        tool_input: Dict[str, Any],
        message_history=None,
    ) -> ToolImplOutput:
        to_addr = tool_input["to"]
        subject = tool_input["subject"]
        body = tool_input["body"]

        # ── Approval gate ─────────────────────────────────
        body_preview = body[:300] + ("..." if len(body) > 300 else "")
        action_desc = (
            f"Send email:\n"
            f"  To: {to_addr}\n"
            f"  Subject: {subject}\n"
            f"  Body: {body_preview}"
        )
        approved = self._request_approval(action_desc, risk_level="high")
        if not approved:
            return ToolImplOutput(
                "Email NOT sent — user denied the action. "
                "Do NOT attempt to send this email again.",
                "Email send denied by user",
                {"success": False, "reason": "denied"},
            )

        # ── Execute via ii_mail.cmd_send() ────────────────
        try:
            ns = argparse.Namespace(
                to=to_addr,
                subject=subject,
                body=body,
                cc=tool_input.get("cc"),
                bcc=tool_input.get("bcc"),
                html=tool_input.get("html", False),
            )
            output = _capture_cmd_output(cmd_send, ns)
            return ToolImplOutput(
                output or f"Email sent successfully to {to_addr}",
                f"Sent email '{subject}' to {to_addr}",
                {"success": True, "to": to_addr, "subject": subject},
            )
        except SystemExit:
            # cmd_send calls sys.exit(1) on env var errors
            return ToolImplOutput(
                "Email send failed: missing environment variables "
                "(II_MAIL_USER or II_MAIL_PASSWORD). "
                "Please configure email credentials.",
                "Email send failed: missing credentials",
                {"success": False, "reason": "missing_credentials"},
            )
        except Exception as e:
            logger.error("Email send failed: %s", e)
            return ToolImplOutput(
                f"Email send failed: {e}",
                "Email send failed",
                {"success": False, "error": str(e)},
            )


# ── EmailDraftTool ────────────────────────────────────────────────


class EmailDraftTool(_ApprovableEmailTool):
    """Save an email as a draft in the Drafts folder."""

    name = "email_draft"

    description = (
        "Save an email draft to the IMAP Drafts folder. "
        "Does NOT send the email — just saves it for later review. "
        "Requires user approval."
    )

    input_schema = {
        "type": "object",
        "properties": {
            "to": {
                "type": "string",
                "description": "Recipient email address",
            },
            "subject": {
                "type": "string",
                "description": "Email subject line",
            },
            "body": {
                "type": "string",
                "description": "Draft body content (plain text)",
            },
        },
        "required": ["to", "subject"],
    }

    def run_impl(
        self,
        tool_input: Dict[str, Any],
        message_history=None,
    ) -> ToolImplOutput:
        to_addr = tool_input["to"]
        subject = tool_input["subject"]

        # ── Approval gate (medium risk — draft, not send) ─
        action_desc = (
            f"Save email draft:\n"
            f"  To: {to_addr}\n"
            f"  Subject: {subject}"
        )
        approved = self._request_approval(action_desc, risk_level="medium")
        if not approved:
            return ToolImplOutput(
                "Draft NOT saved — user denied the action.",
                "Email draft denied by user",
                {"success": False, "reason": "denied"},
            )

        try:
            ns = argparse.Namespace(
                to=to_addr,
                subject=subject,
                body=tool_input.get("body", ""),
            )
            output = _capture_cmd_output(cmd_draft, ns)
            return ToolImplOutput(
                output or f"Draft saved for {to_addr}",
                f"Saved draft '{subject}' to Drafts folder",
                {"success": True, "to": to_addr, "subject": subject},
            )
        except SystemExit:
            return ToolImplOutput(
                "Draft save failed: missing environment variables.",
                "Email draft failed: missing credentials",
                {"success": False, "reason": "missing_credentials"},
            )
        except Exception as e:
            logger.error("Email draft failed: %s", e)
            return ToolImplOutput(
                f"Draft save failed: {e}",
                "Email draft failed",
                {"success": False, "error": str(e)},
            )


# ── EmailSearchTool ───────────────────────────────────────────────


class EmailSearchTool(LLMTool):
    """Search emails via IMAP. Read-only — no approval needed."""

    name = "email_search"

    description = (
        "Search emails using IMAP search criteria. "
        "Returns a list of matching emails with UID, sender, subject, and date. "
        "Use the UID from results with email_read to get the full message."
    )

    input_schema = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": (
                    'IMAP search query. Examples: "UNSEEN", '
                    '"(FROM \\"alice@example.com\\")", '
                    '"(SUBJECT \\"invoice\\")", "ALL"'
                ),
            },
            "folder": {
                "type": "string",
                "description": "IMAP folder to search (default: INBOX)",
                "default": "INBOX",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum number of results (default: 10)",
                "default": 10,
            },
        },
        "required": ["query"],
    }

    def run_impl(
        self,
        tool_input: Dict[str, Any],
        message_history=None,
    ) -> ToolImplOutput:
        try:
            ns = argparse.Namespace(
                query=tool_input["query"],
                folder=tool_input.get("folder", "INBOX"),
                max=tool_input.get("max_results", 10),
            )
            output = _capture_cmd_output(cmd_search, ns)
            return ToolImplOutput(
                output or "No emails found matching the query.",
                f"Searched emails: {tool_input['query']}",
                {"success": True},
            )
        except SystemExit:
            return ToolImplOutput(
                "Email search failed: missing environment variables "
                "(II_MAIL_USER or II_MAIL_PASSWORD).",
                "Email search failed: missing credentials",
                {"success": False, "reason": "missing_credentials"},
            )
        except Exception as e:
            logger.error("Email search failed: %s", e)
            return ToolImplOutput(
                f"Email search failed: {e}",
                "Email search failed",
                {"success": False, "error": str(e)},
            )


# ── EmailReadTool ─────────────────────────────────────────────────


class EmailReadTool(LLMTool):
    """Read a specific email by UID. Read-only — no approval needed."""

    name = "email_read"

    description = (
        "Read the full content of a specific email by its UID. "
        "Use email_search first to find message UIDs. "
        "Returns headers, body text (capped at 5000 chars), and metadata."
    )

    input_schema = {
        "type": "object",
        "properties": {
            "uid": {
                "type": "string",
                "description": "Email UID from email_search results",
            },
            "folder": {
                "type": "string",
                "description": "IMAP folder (default: INBOX)",
                "default": "INBOX",
            },
        },
        "required": ["uid"],
    }

    def run_impl(
        self,
        tool_input: Dict[str, Any],
        message_history=None,
    ) -> ToolImplOutput:
        try:
            ns = argparse.Namespace(
                uid=tool_input["uid"],
                folder=tool_input.get("folder", "INBOX"),
            )
            output = _capture_cmd_output(cmd_read, ns)
            return ToolImplOutput(
                output or f"Could not read email UID {tool_input['uid']}",
                f"Read email UID {tool_input['uid']}",
                {"success": True},
            )
        except SystemExit:
            return ToolImplOutput(
                "Email read failed: missing environment variables.",
                "Email read failed: missing credentials",
                {"success": False, "reason": "missing_credentials"},
            )
        except Exception as e:
            logger.error("Email read failed: %s", e)
            return ToolImplOutput(
                f"Email read failed: {e}",
                "Email read failed",
                {"success": False, "error": str(e)},
            )


# ── EmailFoldersTool ──────────────────────────────────────────────


class EmailFoldersTool(LLMTool):
    """List IMAP folders. Read-only — no approval needed."""

    name = "email_folders"

    description = (
        "List all available email folders/labels in the mailbox. "
        "Use this to discover folder names before searching or reading."
    )

    input_schema = {
        "type": "object",
        "properties": {},
        "required": [],
    }

    def run_impl(
        self,
        tool_input: Dict[str, Any],
        message_history=None,
    ) -> ToolImplOutput:
        try:
            ns = argparse.Namespace()
            output = _capture_cmd_output(cmd_folders, ns)
            return ToolImplOutput(
                output or "Could not list email folders.",
                "Listed email folders",
                {"success": True},
            )
        except SystemExit:
            return ToolImplOutput(
                "Email folders failed: missing environment variables.",
                "Email folders failed: missing credentials",
                {"success": False, "reason": "missing_credentials"},
            )
        except Exception as e:
            logger.error("Email folders failed: %s", e)
            return ToolImplOutput(
                f"Email folders failed: {e}",
                "Email folders failed",
                {"success": False, "error": str(e)},
            )


# ── Factory functions ─────────────────────────────────────────────


def email_tools_available() -> bool:
    """Check if any email transport is available.

    Returns True if EITHER:
    - SMTP mode: II_MAIL_USER and II_MAIL_PASSWORD env vars are set
    - gog mode: ``gog`` binary is on PATH (Gmail API over HTTPS)
    """
    # SMTP transport
    if os.environ.get("II_MAIL_USER") and os.environ.get("II_MAIL_PASSWORD"):
        return True
    # gog transport (OpenClaw pattern — Gmail API over HTTPS)
    if shutil.which("gog") is not None:
        return True
    return False


def get_email_tools(
    message_queue: Optional[asyncio.Queue] = None,
) -> List[LLMTool]:
    """Create all 5 email tools if configuration is available.

    Returns an empty list if II_MAIL_USER / II_MAIL_PASSWORD are not set.
    """
    if not email_tools_available():
        logger.warning(
            "Email tools skipped: II_MAIL_USER or II_MAIL_PASSWORD not set"
        )
        return []

    return [
        EmailSendTool(message_queue=message_queue),
        EmailDraftTool(message_queue=message_queue),
        EmailSearchTool(),
        EmailReadTool(),
        EmailFoldersTool(),
    ]
