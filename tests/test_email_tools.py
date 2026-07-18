"""Tests for first-class LLM email tools (wrapping ii_mail.py).

Verifies:
  1. All 5 tool classes have correct name, description, input_schema
  2. EmailSendTool approval flow — approved → sends, denied → blocks
  3. EmailDraftTool approval flow — approved → drafts, denied → blocks
  4. Read-only tools (search, read, folders) skip approval entirely
  5. Factory: email_tools_available() + get_email_tools()
  6. Proper error handling on missing env vars (SystemExit from cmd_*)
  7. Tool names are unique
  8. _capture_cmd_output correctly captures stdout
  9. CLI approval fallback works
"""

import argparse
import asyncio
import io
import json
import os
import sys
import threading
import time
import types
from pathlib import Path
from typing import Any, Dict, List, Optional
from dataclasses import dataclass, field
from abc import ABC, abstractmethod
from unittest.mock import MagicMock, patch

import pytest

# ── Bootstrap: stub heavy transitive deps ─────────────────────────
_ROOT = Path(__file__).resolve().parents[1]
_SRC = str(_ROOT / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

# Stub all modules that email_tools.py imports transitively
for _mod in (
    "src",
    "src.ii_agent",
    "src.ii_agent.core",
    "src.ii_agent.core.event",
    "src.ii_agent.tools",
    "src.ii_agent.tools.base",
    "src.ii_agent.cli",
    "src.ii_agent.cli.ii_mail",
):
    if _mod not in sys.modules:
        m = types.ModuleType(_mod)
        m.__path__ = []
        sys.modules[_mod] = m


# ── Minimal stubs ─────────────────────────────────────────────────

@dataclass
class ToolImplOutput:
    tool_output: str = ""
    tool_display: str = ""
    aux_data: Dict[str, Any] = field(default_factory=dict)


class LLMTool(ABC):
    name: str = ""
    description: str = ""
    input_schema: dict = {}

    def __init__(self):
        pass

    def run(self, tool_input, message_history=None):
        return self.run_impl(tool_input, message_history).tool_output

    @abstractmethod
    def run_impl(self, tool_input, message_history=None) -> ToolImplOutput:
        raise NotImplementedError


# Inject stubs
_base_mod = sys.modules["src.ii_agent.tools.base"]
_base_mod.LLMTool = LLMTool
_base_mod.ToolImplOutput = ToolImplOutput


class _FakeEventType:
    APPROVAL_REQUIRED = "approval_required"


class _FakeRealtimeEvent:
    def __init__(self, type=None, content=None):
        self.type = type
        self.content = content


_evt_mod = sys.modules["src.ii_agent.core.event"]
_evt_mod.EventType = _FakeEventType
_evt_mod.RealtimeEvent = _FakeRealtimeEvent


# Stub ii_mail CLI functions — these will be patched per-test
def _stub_cmd_send(ns):
    print(json.dumps({"status": "sent", "to": ns.to, "subject": ns.subject}))

def _stub_cmd_draft(ns):
    print(json.dumps({"status": "drafted", "to": ns.to, "subject": ns.subject}))

def _stub_cmd_search(ns):
    print(json.dumps({"results": [{"uid": "123", "from": "a@b.com", "subject": "Test"}], "count": 1}))

def _stub_cmd_read(ns):
    print(json.dumps({"uid": ns.uid, "from": "a@b.com", "subject": "Test", "body": "Hello"}))

def _stub_cmd_folders(ns):
    print(json.dumps({"folders": ["INBOX", "[Gmail]/Sent Mail", "[Gmail]/Drafts"]}))


_cli_mod = sys.modules["src.ii_agent.cli.ii_mail"]
_cli_mod.cmd_send = _stub_cmd_send
_cli_mod.cmd_draft = _stub_cmd_draft
_cli_mod.cmd_search = _stub_cmd_search
_cli_mod.cmd_read = _stub_cmd_read
_cli_mod.cmd_folders = _stub_cmd_folders

# NOW import email_tools via spec loader
import importlib.util

spec = importlib.util.spec_from_file_location(
    "src.ii_agent.tools.email_tools",
    _ROOT / "src" / "ii_agent" / "tools" / "email_tools.py",
)
email_mod = importlib.util.module_from_spec(spec)
sys.modules["src.ii_agent.tools.email_tools"] = email_mod
spec.loader.exec_module(email_mod)

EmailSendTool = email_mod.EmailSendTool
EmailDraftTool = email_mod.EmailDraftTool
EmailSearchTool = email_mod.EmailSearchTool
EmailReadTool = email_mod.EmailReadTool
EmailFoldersTool = email_mod.EmailFoldersTool
email_tools_available = email_mod.email_tools_available
get_email_tools = email_mod.get_email_tools
_capture_cmd_output = email_mod._capture_cmd_output


# ── Tests: Tool metadata ─────────────────────────────────────────


class TestToolMetadata:
    """Verify tool names, descriptions, and schemas are correct."""

    def test_send_tool_name(self):
        tool = EmailSendTool()
        assert tool.name == "email_send"

    def test_draft_tool_name(self):
        tool = EmailDraftTool()
        assert tool.name == "email_draft"

    def test_search_tool_name(self):
        tool = EmailSearchTool()
        assert tool.name == "email_search"

    def test_read_tool_name(self):
        tool = EmailReadTool()
        assert tool.name == "email_read"

    def test_folders_tool_name(self):
        tool = EmailFoldersTool()
        assert tool.name == "email_folders"

    def test_all_names_unique(self):
        tools = [EmailSendTool(), EmailDraftTool(), EmailSearchTool(),
                 EmailReadTool(), EmailFoldersTool()]
        names = [t.name for t in tools]
        assert len(names) == len(set(names)), "Tool names must be unique"

    def test_send_required_fields(self):
        tool = EmailSendTool()
        assert "to" in tool.input_schema["required"]
        assert "subject" in tool.input_schema["required"]
        assert "body" in tool.input_schema["required"]

    def test_draft_required_fields(self):
        tool = EmailDraftTool()
        assert "to" in tool.input_schema["required"]
        assert "subject" in tool.input_schema["required"]

    def test_search_required_fields(self):
        tool = EmailSearchTool()
        assert "query" in tool.input_schema["required"]

    def test_read_required_fields(self):
        tool = EmailReadTool()
        assert "uid" in tool.input_schema["required"]

    def test_folders_no_required_fields(self):
        tool = EmailFoldersTool()
        assert tool.input_schema.get("required", []) == []

    def test_all_tools_have_descriptions(self):
        tools = [EmailSendTool(), EmailDraftTool(), EmailSearchTool(),
                 EmailReadTool(), EmailFoldersTool()]
        for t in tools:
            assert t.description, f"Tool {t.name} has no description"
            assert len(t.description) > 10, f"Tool {t.name} description too short"

    def test_send_schema_has_optional_cc_bcc(self):
        tool = EmailSendTool()
        props = tool.input_schema["properties"]
        assert "cc" in props
        assert "bcc" in props
        assert "html" in props

    def test_search_schema_has_folder_and_max(self):
        tool = EmailSearchTool()
        props = tool.input_schema["properties"]
        assert "folder" in props
        assert "max_results" in props


# ── Tests: Approval flow (send/draft) ────────────────────────────


class TestApprovalFlow:
    """Verify send/draft tools require approval and honour the result."""

    def test_send_has_pending_dict(self):
        """ws_server.py uses hasattr(tool, '_pending') to discover approvable tools."""
        tool = EmailSendTool()
        assert hasattr(tool, "_pending")
        assert isinstance(tool._pending, dict)

    def test_draft_has_pending_dict(self):
        tool = EmailDraftTool()
        assert hasattr(tool, "_pending")
        assert isinstance(tool._pending, dict)

    def test_search_has_no_pending(self):
        """Read-only tools should NOT have _pending."""
        tool = EmailSearchTool()
        assert not hasattr(tool, "_pending")

    def test_read_has_no_pending(self):
        tool = EmailReadTool()
        assert not hasattr(tool, "_pending")

    def test_folders_has_no_pending(self):
        tool = EmailFoldersTool()
        assert not hasattr(tool, "_pending")

    def test_send_approved_executes(self):
        """When approval is granted, the email should be sent."""
        queue = asyncio.Queue()
        tool = EmailSendTool(message_queue=queue)

        # Simulate approval: a background thread approves after the event is emitted
        def approve_after_delay():
            time.sleep(0.3)
            # The tool puts an event into the queue; find the approval_id from _pending
            for approval_id in list(tool._pending.keys()):
                tool._pending[approval_id] = True

        thread = threading.Thread(target=approve_after_delay, daemon=True)
        thread.start()

        result = tool.run_impl({
            "to": "test@example.com",
            "subject": "Test Subject",
            "body": "Hello World",
        })
        thread.join(timeout=5)

        assert result.aux_data.get("success") is True
        assert "sent" in result.tool_output.lower() or "test@example.com" in result.tool_output

    def test_send_denied_blocks(self):
        """When approval is denied, the email should NOT be sent."""
        queue = asyncio.Queue()
        tool = EmailSendTool(message_queue=queue)

        def deny_after_delay():
            time.sleep(0.3)
            for approval_id in list(tool._pending.keys()):
                tool._pending[approval_id] = False

        thread = threading.Thread(target=deny_after_delay, daemon=True)
        thread.start()

        result = tool.run_impl({
            "to": "test@example.com",
            "subject": "Test Subject",
            "body": "Hello World",
        })
        thread.join(timeout=5)

        assert result.aux_data.get("success") is False
        assert result.aux_data.get("reason") == "denied"
        assert "NOT sent" in result.tool_output

    def test_draft_approved_executes(self):
        """When approval is granted, the draft should be saved."""
        queue = asyncio.Queue()
        tool = EmailDraftTool(message_queue=queue)

        def approve_after_delay():
            time.sleep(0.3)
            for approval_id in list(tool._pending.keys()):
                tool._pending[approval_id] = True

        thread = threading.Thread(target=approve_after_delay, daemon=True)
        thread.start()

        result = tool.run_impl({
            "to": "test@example.com",
            "subject": "Draft Subject",
        })
        thread.join(timeout=5)

        assert result.aux_data.get("success") is True
        assert "drafted" in result.tool_output.lower() or "test@example.com" in result.tool_output

    def test_draft_denied_blocks(self):
        """When draft approval is denied, draft should NOT be saved."""
        queue = asyncio.Queue()
        tool = EmailDraftTool(message_queue=queue)

        def deny_after_delay():
            time.sleep(0.3)
            for approval_id in list(tool._pending.keys()):
                tool._pending[approval_id] = False

        thread = threading.Thread(target=deny_after_delay, daemon=True)
        thread.start()

        result = tool.run_impl({
            "to": "test@example.com",
            "subject": "Draft Subject",
        })
        thread.join(timeout=5)

        assert result.aux_data.get("success") is False
        assert result.aux_data.get("reason") == "denied"
        assert "NOT saved" in result.tool_output

    def test_send_emits_approval_event(self):
        """Verify that an APPROVAL_REQUIRED event is placed on the queue."""
        queue = asyncio.Queue()
        tool = EmailSendTool(message_queue=queue)

        # Auto-approve immediately so run_impl doesn't block
        def auto_approve():
            time.sleep(0.2)
            for aid in list(tool._pending.keys()):
                tool._pending[aid] = True

        thread = threading.Thread(target=auto_approve, daemon=True)
        thread.start()

        tool.run_impl({
            "to": "test@example.com",
            "subject": "Test",
            "body": "Body",
        })
        thread.join(timeout=5)

        # Check the event was queued
        assert not queue.empty()
        event = queue.get_nowait()
        assert event.type == "approval_required"
        assert "test@example.com" in event.content["action_description"]
        assert event.content["risk_level"] == "high"

    def test_draft_risk_level_is_medium(self):
        """Draft approval should have risk_level='medium'."""
        queue = asyncio.Queue()
        tool = EmailDraftTool(message_queue=queue)

        def auto_approve():
            time.sleep(0.2)
            for aid in list(tool._pending.keys()):
                tool._pending[aid] = True

        thread = threading.Thread(target=auto_approve, daemon=True)
        thread.start()

        tool.run_impl({
            "to": "test@example.com",
            "subject": "Draft Test",
        })
        thread.join(timeout=5)

        event = queue.get_nowait()
        assert event.content["risk_level"] == "medium"


# ── Tests: CLI approval fallback ─────────────────────────────────


class TestCLIApproval:
    """Verify console-based approval fallback when no message_queue."""

    def test_cli_approve_yes(self):
        tool = EmailSendTool(message_queue=None)
        with patch("builtins.input", return_value="y"):
            result = tool.run_impl({
                "to": "test@example.com",
                "subject": "CLI Test",
                "body": "Body",
            })
        assert result.aux_data.get("success") is True

    def test_cli_approve_no(self):
        tool = EmailSendTool(message_queue=None)
        with patch("builtins.input", return_value="n"):
            result = tool.run_impl({
                "to": "test@example.com",
                "subject": "CLI Test",
                "body": "Body",
            })
        assert result.aux_data.get("success") is False
        assert result.aux_data.get("reason") == "denied"

    def test_cli_eof_denies(self):
        """If console is unavailable (EOFError), default to deny."""
        tool = EmailSendTool(message_queue=None)
        with patch("builtins.input", side_effect=EOFError):
            result = tool.run_impl({
                "to": "test@example.com",
                "subject": "CLI Test",
                "body": "Body",
            })
        assert result.aux_data.get("success") is False


# ── Tests: Read-only tools (no approval) ─────────────────────────


class TestReadOnlyTools:
    """Verify search, read, folders work without approval."""

    def test_search_returns_results(self):
        tool = EmailSearchTool()
        result = tool.run_impl({"query": "UNSEEN"})
        data = json.loads(result.tool_output)
        assert data["count"] == 1
        assert data["results"][0]["uid"] == "123"

    def test_search_with_folder(self):
        tool = EmailSearchTool()
        result = tool.run_impl({"query": "ALL", "folder": "[Gmail]/Sent Mail"})
        assert result.aux_data.get("success") is True

    def test_search_with_max_results(self):
        tool = EmailSearchTool()
        result = tool.run_impl({"query": "ALL", "max_results": 5})
        assert result.aux_data.get("success") is True

    def test_read_returns_email(self):
        tool = EmailReadTool()
        result = tool.run_impl({"uid": "123"})
        data = json.loads(result.tool_output)
        assert data["uid"] == "123"
        assert data["body"] == "Hello"

    def test_read_with_folder(self):
        tool = EmailReadTool()
        result = tool.run_impl({"uid": "456", "folder": "[Gmail]/Sent Mail"})
        assert result.aux_data.get("success") is True

    def test_folders_returns_list(self):
        tool = EmailFoldersTool()
        result = tool.run_impl({})
        data = json.loads(result.tool_output)
        assert "INBOX" in data["folders"]
        assert "[Gmail]/Drafts" in data["folders"]


# ── Tests: Error handling ────────────────────────────────────────


class TestErrorHandling:
    """Verify graceful error handling."""

    def test_send_handles_sysexit(self):
        """cmd_send raises SystemExit when env vars missing."""
        tool = EmailSendTool(message_queue=None)

        def _raise_exit(ns):
            raise SystemExit(1)

        with patch("builtins.input", return_value="y"):
            with patch.object(email_mod, "cmd_send", _raise_exit):
                result = tool.run_impl({
                    "to": "test@example.com",
                    "subject": "Test",
                    "body": "Body",
                })
        assert result.aux_data.get("success") is False
        assert result.aux_data.get("reason") == "missing_credentials"

    def test_search_handles_sysexit(self):
        def _raise_exit(ns):
            raise SystemExit(1)

        with patch.object(email_mod, "cmd_search", _raise_exit):
            result = EmailSearchTool().run_impl({"query": "ALL"})
        assert result.aux_data.get("success") is False
        assert result.aux_data.get("reason") == "missing_credentials"

    def test_read_handles_sysexit(self):
        def _raise_exit(ns):
            raise SystemExit(1)

        with patch.object(email_mod, "cmd_read", _raise_exit):
            result = EmailReadTool().run_impl({"uid": "123"})
        assert result.aux_data.get("success") is False
        assert result.aux_data.get("reason") == "missing_credentials"

    def test_folders_handles_sysexit(self):
        def _raise_exit(ns):
            raise SystemExit(1)

        with patch.object(email_mod, "cmd_folders", _raise_exit):
            result = EmailFoldersTool().run_impl({})
        assert result.aux_data.get("success") is False
        assert result.aux_data.get("reason") == "missing_credentials"

    def test_draft_handles_sysexit(self):
        tool = EmailDraftTool(message_queue=None)

        def _raise_exit(ns):
            raise SystemExit(1)

        with patch("builtins.input", return_value="y"):
            with patch.object(email_mod, "cmd_draft", _raise_exit):
                result = tool.run_impl({
                    "to": "test@example.com",
                    "subject": "Test",
                })
        assert result.aux_data.get("success") is False
        assert result.aux_data.get("reason") == "missing_credentials"

    def test_send_handles_generic_exception(self):
        tool = EmailSendTool(message_queue=None)

        def _raise_error(ns):
            raise ConnectionRefusedError("SMTP server unreachable")

        with patch("builtins.input", return_value="y"):
            with patch.object(email_mod, "cmd_send", _raise_error):
                result = tool.run_impl({
                    "to": "test@example.com",
                    "subject": "Test",
                    "body": "Body",
                })
        assert result.aux_data.get("success") is False
        assert "SMTP server unreachable" in result.aux_data.get("error", "")

    def test_search_handles_generic_exception(self):
        def _raise_error(ns):
            raise ConnectionRefusedError("IMAP server unreachable")

        with patch.object(email_mod, "cmd_search", _raise_error):
            result = EmailSearchTool().run_impl({"query": "ALL"})
        assert result.aux_data.get("success") is False
        assert "IMAP server unreachable" in result.aux_data.get("error", "")


# ── Tests: Factory functions ─────────────────────────────────────


class TestFactory:
    """Verify email_tools_available() and get_email_tools()."""

    def test_available_when_env_set(self):
        with patch.dict(os.environ, {
            "II_MAIL_USER": "user@example.com",
            "II_MAIL_PASSWORD": "secret",
        }):
            assert email_tools_available() is True

    def test_unavailable_when_user_missing_and_no_gog(self):
        with patch.dict(os.environ, {"II_MAIL_PASSWORD": "secret"}, clear=False):
            env = os.environ.copy()
            env.pop("II_MAIL_USER", None)
            with patch.dict(os.environ, env, clear=True):
                with patch("shutil.which", return_value=None):
                    assert email_tools_available() is False

    def test_unavailable_when_password_missing_and_no_gog(self):
        with patch.dict(os.environ, {"II_MAIL_USER": "user@example.com"}, clear=False):
            env = os.environ.copy()
            env.pop("II_MAIL_PASSWORD", None)
            with patch.dict(os.environ, env, clear=True):
                with patch("shutil.which", return_value=None):
                    assert email_tools_available() is False

    def test_available_when_gog_on_path(self):
        """gog binary on PATH makes email tools available even without SMTP creds."""
        env = os.environ.copy()
        env.pop("II_MAIL_USER", None)
        env.pop("II_MAIL_PASSWORD", None)
        with patch.dict(os.environ, env, clear=True):
            with patch("shutil.which", return_value="/usr/local/bin/gog"):
                assert email_tools_available() is True

    def test_unavailable_when_nothing_configured(self):
        """No SMTP creds AND no gog → unavailable."""
        env = os.environ.copy()
        env.pop("II_MAIL_USER", None)
        env.pop("II_MAIL_PASSWORD", None)
        with patch.dict(os.environ, env, clear=True):
            with patch("shutil.which", return_value=None):
                assert email_tools_available() is False

    def test_get_email_tools_returns_5_when_available(self):
        with patch.dict(os.environ, {
            "II_MAIL_USER": "user@example.com",
            "II_MAIL_PASSWORD": "secret",
        }):
            tools = get_email_tools()
            assert len(tools) == 5
            names = {t.name for t in tools}
            assert names == {
                "email_send", "email_draft", "email_search",
                "email_read", "email_folders",
            }

    def test_get_email_tools_returns_empty_when_unavailable(self):
        env = os.environ.copy()
        env.pop("II_MAIL_USER", None)
        env.pop("II_MAIL_PASSWORD", None)
        with patch.dict(os.environ, env, clear=True):
            with patch("shutil.which", return_value=None):
                tools = get_email_tools()
                assert tools == []

    def test_get_email_tools_passes_message_queue(self):
        queue = asyncio.Queue()
        with patch.dict(os.environ, {
            "II_MAIL_USER": "user@example.com",
            "II_MAIL_PASSWORD": "secret",
        }):
            tools = get_email_tools(message_queue=queue)
            # Send and draft tools should have the queue
            send_tool = next(t for t in tools if t.name == "email_send")
            draft_tool = next(t for t in tools if t.name == "email_draft")
            assert send_tool._message_queue is queue
            assert draft_tool._message_queue is queue


# ── Tests: _capture_cmd_output ───────────────────────────────────


class TestCaptureOutput:
    """Verify the stdout-capture helper works correctly."""

    def test_captures_stdout(self):
        def my_cmd(ns):
            print(json.dumps({"status": "ok"}))

        ns = argparse.Namespace()
        output = _capture_cmd_output(my_cmd, ns)
        data = json.loads(output)
        assert data["status"] == "ok"

    def test_captures_multiline(self):
        def my_cmd(ns):
            print("line1")
            print("line2")

        ns = argparse.Namespace()
        output = _capture_cmd_output(my_cmd, ns)
        assert "line1" in output
        assert "line2" in output

    def test_strips_whitespace(self):
        def my_cmd(ns):
            print("  hello  ")

        ns = argparse.Namespace()
        output = _capture_cmd_output(my_cmd, ns)
        assert output == "hello"

    def test_empty_output(self):
        def my_cmd(ns):
            pass  # No stdout

        ns = argparse.Namespace()
        output = _capture_cmd_output(my_cmd, ns)
        assert output == ""
