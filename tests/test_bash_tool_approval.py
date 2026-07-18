"""Tests for BashTool — Windows subprocess support & web-based approval.

Verifies:
  1. Windows subprocess backend works (no pexpect crash)
  2. Sensitive command detection (ii-mail send, rm -rf, sudo, etc.)
  3. Web-based approval flow via message_queue
  4. Banned commands still rejected
  5. Non-sensitive commands with require_confirmation=False skip approval
"""

import asyncio
import os
import re
import sys
import threading
import time
import types
from pathlib import Path
from unittest.mock import patch

import pytest

# ── Bootstrap: stub heavy transitive deps ─────────────────────────
_ROOT = Path(__file__).resolve().parents[1]
_SRC = str(_ROOT / "src")
sys.path.insert(0, os.path.abspath(_SRC))

# Stub ALL modules that bash_tool.py or base.py might pull in
for _mod in (
    "src",
    "src.ii_agent",
    "src.ii_agent.llm",
    "src.ii_agent.llm.base",
    "src.ii_agent.llm.message_history",
    "src.ii_agent.tools",
    "src.ii_agent.tools.base",
    "src.ii_agent.core",
    "src.ii_agent.core.event",
    "anthropic",
):
    if _mod not in sys.modules:
        m = types.ModuleType(_mod)
        # Give packages a __path__ so sub-imports work
        if not _mod.endswith(("anthropic",)):
            m.__path__ = []
        sys.modules[_mod] = m

# Provide real ToolImplOutput and LLMTool for bash_tool
from dataclasses import dataclass, field
from abc import ABC, abstractmethod
from typing import Any, Optional, Dict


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


# Inject into the already-stubbed module
_base_mod = sys.modules["src.ii_agent.tools.base"]
_base_mod.LLMTool = LLMTool
_base_mod.ToolImplOutput = ToolImplOutput
_base_mod.ToolInputSchema = dict

# Stub MessageHistory
_mh_mod = sys.modules["src.ii_agent.llm.message_history"]
_mh_mod.MessageHistory = type("MessageHistory", (), {})

# Stub anthropic.BadRequestError
_anth_mod = sys.modules["anthropic"]
_anth_mod.BadRequestError = type("BadRequestError", (Exception,), {})

# Stub event types
_evt_mod = sys.modules["src.ii_agent.core.event"]


class _FakeEventType:
    APPROVAL_REQUIRED = "approval_required"


class _FakeRealtimeEvent:
    def __init__(self, type=None, content=None):
        self.type = type
        self.content = content


_evt_mod.EventType = _FakeEventType
_evt_mod.RealtimeEvent = _FakeRealtimeEvent

# NOW import bash_tool via spec loader
import importlib.util

bash_spec = importlib.util.spec_from_file_location(
    "src.ii_agent.tools.bash_tool",
    _ROOT / "src" / "ii_agent" / "tools" / "bash_tool.py",
)
bash_mod = importlib.util.module_from_spec(bash_spec)
sys.modules["src.ii_agent.tools.bash_tool"] = bash_mod
bash_spec.loader.exec_module(bash_mod)

BashTool = bash_mod.BashTool
create_bash_tool = bash_mod.create_bash_tool
SENSITIVE_COMMAND_PATTERNS = bash_mod.SENSITIVE_COMMAND_PATTERNS


# ── Helper: create a minimal BashTool without shell init ──────────

def _make_tool(
    require_confirmation=True,
    message_queue=None,
    sensitive_patterns=None,
):
    """Create a BashTool with subprocess backend (skip pexpect init)."""
    tool = object.__new__(BashTool)
    tool.workspace_root = None
    tool.require_confirmation = require_confirmation
    tool.command_filters = []
    tool.timeout = 10
    tool._message_queue = message_queue
    tool._pending = {}
    tool._sensitive_patterns = (
        sensitive_patterns
        if sensitive_patterns is not None
        else SENSITIVE_COMMAND_PATTERNS
    )
    tool.banned_command_strs = [
        "git init", "git commit", "git add",
        "sendmail", "/usr/sbin/sendmail", "/usr/lib/sendmail",
        "mailx", "mutt",
    ]
    tool._use_subprocess = True
    tool.child = None
    tool.custom_prompt = None
    return tool


# ── Tests ─────────────────────────────────────────────────────────


class TestSensitiveCommandDetection:
    """Verify sensitive patterns match the right commands."""

    def test_ii_mail_send_is_sensitive(self):
        tool = _make_tool()
        assert tool._is_sensitive('ii-mail send --to "a@b.com" --subject "Hi"')

    def test_ii_mail_draft_is_sensitive(self):
        tool = _make_tool()
        assert tool._is_sensitive('ii-mail draft --to "x@y.com" --body "hi"')

    def test_ii_mail_search_is_not_sensitive(self):
        tool = _make_tool()
        assert not tool._is_sensitive('ii-mail search --query "UNSEEN"')

    def test_ii_mail_read_is_not_sensitive(self):
        tool = _make_tool()
        assert not tool._is_sensitive("ii-mail read --uid 12345")

    def test_ii_mail_folders_is_not_sensitive(self):
        tool = _make_tool()
        assert not tool._is_sensitive("ii-mail folders")

    def test_rm_rf_is_sensitive(self):
        tool = _make_tool()
        assert tool._is_sensitive("rm -rf /tmp/data")

    def test_sudo_is_sensitive(self):
        tool = _make_tool()
        assert tool._is_sensitive("sudo apt install foo")

    def test_curl_post_is_sensitive(self):
        tool = _make_tool()
        assert tool._is_sensitive("curl -X POST https://example.com/api")

    def test_echo_is_not_sensitive(self):
        tool = _make_tool()
        assert not tool._is_sensitive("echo hello world")

    def test_ls_is_not_sensitive(self):
        tool = _make_tool()
        assert not tool._is_sensitive("ls -la")

    def test_pip_install_is_not_sensitive(self):
        tool = _make_tool()
        assert not tool._is_sensitive("pip install requests")

    def test_sendmail_is_sensitive(self):
        tool = _make_tool()
        assert tool._is_sensitive("sendmail recipient@example.com < message.txt")

    def test_mail_s_is_sensitive(self):
        tool = _make_tool()
        assert tool._is_sensitive('mail -s "Subject" recipient@example.com')

    def test_mailx_is_sensitive(self):
        tool = _make_tool()
        assert tool._is_sensitive("mailx -s 'Hi' user@example.com")

    def test_mutt_is_sensitive(self):
        tool = _make_tool()
        assert tool._is_sensitive("mutt -s 'Hello' user@example.com")

    def test_python_smtplib_is_sensitive(self):
        tool = _make_tool()
        assert tool._is_sensitive("python -c 'import smtplib; s=smtplib.SMTP(...)'")

    def test_python_email_mime_is_sensitive(self):
        tool = _make_tool()
        assert tool._is_sensitive("python3 -c 'from email.mime.text import MIMEText'")


class TestBannedCommands:
    """Banned commands are rejected even before approval."""

    def test_git_commit_banned(self):
        tool = _make_tool(require_confirmation=False)
        result = tool.run_impl({"command": "git commit -m 'test'"})
        assert "banned" in result.tool_output.lower()

    def test_git_add_banned(self):
        tool = _make_tool(require_confirmation=False)
        result = tool.run_impl({"command": "git add ."})
        assert "banned" in result.tool_output.lower()

    def test_sendmail_banned(self):
        tool = _make_tool(require_confirmation=False)
        result = tool.run_impl({"command": "sendmail user@example.com < msg.txt"})
        assert "banned" in result.tool_output.lower()

    def test_mailx_banned(self):
        tool = _make_tool(require_confirmation=False)
        result = tool.run_impl({"command": "mailx -s 'Hi' user@example.com"})
        assert "banned" in result.tool_output.lower()

    def test_mutt_banned(self):
        tool = _make_tool(require_confirmation=False)
        result = tool.run_impl({"command": "mutt -s 'Hello' user@example.com"})
        assert "banned" in result.tool_output.lower()

    def test_usr_sbin_sendmail_banned(self):
        tool = _make_tool(require_confirmation=False)
        result = tool.run_impl({"command": "/usr/sbin/sendmail user@example.com"})
        assert "banned" in result.tool_output.lower()


class TestApprovalGateWithQueue:
    """Web-based approval via message_queue."""

    def test_sensitive_command_emits_approval_event(self):
        """ii-mail send should emit APPROVAL_REQUIRED and wait for approval."""
        queue = asyncio.Queue()
        tool = _make_tool(require_confirmation=False, message_queue=queue)

        # Simulate approval in background
        def approve_later():
            time.sleep(0.3)
            for aid in list(tool._pending.keys()):
                tool._pending[aid] = True

        t = threading.Thread(target=approve_later, daemon=True)
        t.start()

        result = tool.run_impl(
            {"command": 'ii-mail send --to "a@b.com" --subject "Test" --body "Hi"'}
        )
        t.join(timeout=5)

        # Check that an event was emitted
        assert not queue.empty()
        event = queue.get_nowait()
        assert event.type == "approval_required"
        assert "ii-mail send" in event.content["command"]
        assert event.content["risk_level"] == "high"

        # Command should have been executed (approved)
        assert result.aux_data.get("success") is True

    def test_sensitive_command_denied(self):
        """ii-mail send denied -> command NOT executed."""
        queue = asyncio.Queue()
        tool = _make_tool(require_confirmation=False, message_queue=queue)

        def deny_later():
            time.sleep(0.3)
            for aid in list(tool._pending.keys()):
                tool._pending[aid] = False

        t = threading.Thread(target=deny_later, daemon=True)
        t.start()

        result = tool.run_impl(
            {"command": 'ii-mail send --to "a@b.com" --subject "Test" --body "No"'}
        )
        t.join(timeout=5)

        assert result.aux_data.get("success") is False
        assert "not executed" in result.tool_output.lower() or "denied" in result.tool_output.lower()

    def test_nonsensitive_command_skips_approval_when_confirmation_off(self):
        """echo hello with require_confirmation=False -> no approval needed."""
        queue = asyncio.Queue()
        tool = _make_tool(require_confirmation=False, message_queue=queue)

        result = tool.run_impl({"command": "echo hello"})

        # No event emitted
        assert queue.empty()
        # Command executed
        assert result.aux_data.get("success") is True

    def test_nonsensitive_command_requests_approval_when_confirmation_on(self):
        """echo hello with require_confirmation=True -> approval via queue."""
        queue = asyncio.Queue()
        tool = _make_tool(require_confirmation=True, message_queue=queue)

        def approve_later():
            time.sleep(0.3)
            for aid in list(tool._pending.keys()):
                tool._pending[aid] = True

        t = threading.Thread(target=approve_later, daemon=True)
        t.start()

        result = tool.run_impl({"command": "echo hello"})
        t.join(timeout=5)

        assert not queue.empty()
        event = queue.get_nowait()
        assert event.content["risk_level"] == "medium"  # not high
        assert result.aux_data.get("success") is True


class TestSubprocessExecution:
    """Verify subprocess backend works on this platform."""

    def test_echo_command(self):
        tool = _make_tool(require_confirmation=False)
        result = tool.run_impl({"command": "echo hello_subprocess_test"})
        assert "hello_subprocess_test" in result.tool_output
        assert result.aux_data.get("success") is True

    def test_invalid_command(self):
        tool = _make_tool(require_confirmation=False)
        result = tool.run_impl({"command": "nonexistent_command_xyz123"})
        # Should have some output (error message) and not crash
        assert result.tool_output is not None


class TestCLIFallback:
    """When no message_queue, falls back to console input()."""

    def test_console_approval_approved(self):
        tool = _make_tool(require_confirmation=True, message_queue=None)
        with patch("builtins.input", return_value="y"):
            result = tool.run_impl({"command": "echo console_test"})
        assert result.aux_data.get("success") is True

    def test_console_approval_denied(self):
        tool = _make_tool(require_confirmation=True, message_queue=None)
        with patch("builtins.input", return_value="n"):
            result = tool.run_impl({"command": "echo denied_test"})
        assert result.aux_data.get("success") is False

    def test_console_eof_error_denies(self):
        """EOFError from input() (e.g. web context) -> deny."""
        tool = _make_tool(require_confirmation=True, message_queue=None)
        with patch("builtins.input", side_effect=EOFError):
            result = tool.run_impl({"command": "echo eof_test"})
        assert result.aux_data.get("success") is False
