"""Tests for ii_mail.py transport abstraction — GogTransport & SmtpImapTransport.

Verifies:
  1. GogTransport shells out to ``gog`` with correct args
  2. GogTransport normalizes search/read/labels output
  3. GogTransport error handling (binary not found, timeout, non-zero exit)
  4. SmtpImapTransport raises EnvironmentError without creds
  5. get_transport() auto-detection logic
  6. IMAP-to-Gmail query mapping
  7. cmd_config() shows correct transport info
"""

import json
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path
from typing import Any, Dict
from unittest.mock import MagicMock, patch, call

import pytest

# ── Bootstrap: stub heavy transitive deps (same pattern as other tests) ──
_ROOT = Path(__file__).resolve().parents[1]
_SRC = str(_ROOT / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

# ii_mail.py only uses stdlib — no heavy deps to stub.
# Just import directly via spec loader.
import importlib.util

spec = importlib.util.spec_from_file_location(
    "src.ii_agent.cli.ii_mail",
    _ROOT / "src" / "ii_agent" / "cli" / "ii_mail.py",
)
mail_mod = importlib.util.module_from_spec(spec)
sys.modules["src.ii_agent.cli.ii_mail"] = mail_mod
spec.loader.exec_module(mail_mod)

MailTransport = mail_mod.MailTransport
SmtpImapTransport = mail_mod.SmtpImapTransport
GogTransport = mail_mod.GogTransport
get_transport = mail_mod.get_transport
_gog_available = mail_mod._gog_available


# ── Helpers ──────────────────────────────────────────────────────

def _mock_subprocess_result(stdout="", stderr="", returncode=0):
    """Create a mock subprocess.CompletedProcess."""
    result = MagicMock(spec=subprocess.CompletedProcess)
    result.stdout = stdout
    result.stderr = stderr
    result.returncode = returncode
    return result


# ── Tests: GogTransport._run() ──────────────────────────────────


class TestGogRun:
    """Verify the core _run() subprocess wrapper."""

    def test_run_builds_correct_command(self):
        transport = GogTransport(gog_binary="gog", account="test@gmail.com")
        mock_result = _mock_subprocess_result(stdout='{"status": "ok"}')

        with patch("subprocess.run", return_value=mock_result) as mock_run:
            transport._run("gmail", "send", "--to", "a@b.com")

        cmd = mock_run.call_args[0][0]
        assert cmd[0] == "gog"
        assert cmd[1:3] == ["--account", "test@gmail.com"]
        assert "gmail" in cmd
        assert "send" in cmd
        assert "--json" == cmd[-1]

    def test_run_without_account(self):
        transport = GogTransport(gog_binary="gog", account="")
        mock_result = _mock_subprocess_result(stdout='{"status": "ok"}')

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GOG_ACCOUNT", None)
            with patch("subprocess.run", return_value=mock_result) as mock_run:
                transport._run("gmail", "labels", "list")

        cmd = mock_run.call_args[0][0]
        assert "--account" not in cmd

    def test_run_parses_json_output(self):
        transport = GogTransport()
        expected = {"id": "msg123", "subject": "Hello"}
        mock_result = _mock_subprocess_result(stdout=json.dumps(expected))

        with patch("subprocess.run", return_value=mock_result):
            result = transport._run("gmail", "get", "msg123")

        assert result == expected

    def test_run_handles_empty_stdout(self):
        transport = GogTransport()
        mock_result = _mock_subprocess_result(stdout="")

        with patch("subprocess.run", return_value=mock_result):
            result = transport._run("gmail", "send", "--to", "a@b.com")

        assert result == {"status": "ok"}

    def test_run_handles_nonzero_exit(self):
        transport = GogTransport()
        mock_result = _mock_subprocess_result(
            stderr="auth: token expired", returncode=1
        )

        with patch("subprocess.run", return_value=mock_result):
            result = transport._run("gmail", "send", "--to", "a@b.com")

        assert "error" in result
        assert "token expired" in result["error"]

    def test_run_handles_file_not_found(self):
        transport = GogTransport(gog_binary="/nonexistent/gog")

        with patch("subprocess.run", side_effect=FileNotFoundError):
            result = transport._run("gmail", "labels", "list")

        assert "error" in result
        assert "not found" in result["error"]

    def test_run_handles_timeout(self):
        transport = GogTransport()

        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("gog", 60)):
            result = transport._run("gmail", "search", "test")

        assert "error" in result
        assert "timed out" in result["error"]

    def test_run_handles_non_json_stdout(self):
        transport = GogTransport()
        mock_result = _mock_subprocess_result(stdout="Email sent successfully.")

        with patch("subprocess.run", return_value=mock_result):
            result = transport._run("gmail", "send", "--to", "a@b.com")

        assert result["status"] == "ok"
        assert result["output"] == "Email sent successfully."


# ── Tests: GogTransport.send_message() ──────────────────────────


class TestGogSend:
    """Verify send_message builds correct gog command."""

    def test_send_plain_text(self):
        transport = GogTransport()
        mock_result = _mock_subprocess_result(stdout='{"id": "msg123"}')

        with patch("subprocess.run", return_value=mock_result) as mock_run:
            result = transport.send_message(
                to="bob@example.com",
                subject="Hello Bob",
                body="How are you?",
            )

        cmd = mock_run.call_args[0][0]
        assert "--to" in cmd
        idx = cmd.index("--to")
        assert cmd[idx + 1] == "bob@example.com"
        assert "--body" in cmd
        assert "--body-html" not in cmd
        assert result["status"] == "sent"
        assert result["to"] == "bob@example.com"
        assert result["transport"] == "gog"

    def test_send_html(self):
        transport = GogTransport()
        mock_result = _mock_subprocess_result(stdout='{"id": "msg456"}')

        with patch("subprocess.run", return_value=mock_result) as mock_run:
            result = transport.send_message(
                to="bob@example.com",
                subject="HTML",
                body="<p>Hello</p>",
                html=True,
            )

        cmd = mock_run.call_args[0][0]
        assert "--body-html" in cmd
        assert "--body" not in cmd or cmd.index("--body-html") < len(cmd)

    def test_send_with_cc_bcc(self):
        transport = GogTransport()
        mock_result = _mock_subprocess_result(stdout='{}')

        with patch("subprocess.run", return_value=mock_result) as mock_run:
            transport.send_message(
                to="bob@example.com",
                subject="Test",
                body="Body",
                cc="alice@example.com",
                bcc="eve@example.com",
            )

        cmd = mock_run.call_args[0][0]
        assert "--cc" in cmd
        assert "--bcc" in cmd

    def test_send_error_propagates(self):
        transport = GogTransport()
        mock_result = _mock_subprocess_result(
            stderr="quota exceeded", returncode=1
        )

        with patch("subprocess.run", return_value=mock_result):
            result = transport.send_message(
                to="bob@example.com",
                subject="Test",
                body="Body",
            )

        assert "error" in result
        assert "quota exceeded" in result["error"]


# ── Tests: GogTransport.search_messages() ────────────────────────


class TestGogSearch:
    """Verify search_messages and result normalization."""

    def test_search_calls_correct_command(self):
        transport = GogTransport()
        mock_result = _mock_subprocess_result(stdout='{"messages": []}')

        with patch("subprocess.run", return_value=mock_result) as mock_run:
            transport.search_messages(query="from:alice", max_results=5)

        cmd = mock_run.call_args[0][0]
        assert "gmail" in cmd
        assert "search" in cmd
        assert "--max" in cmd
        assert "5" in cmd

    def test_search_normalizes_results(self):
        transport = GogTransport()
        gog_output = {
            "messages": [
                {
                    "id": "msg1",
                    "payload": {
                        "headers": [
                            {"name": "From", "value": "alice@example.com"},
                            {"name": "Subject", "value": "Hello"},
                            {"name": "Date", "value": "Mon, 10 Mar 2026"},
                        ]
                    },
                    "snippet": "How are you?",
                }
            ]
        }
        mock_result = _mock_subprocess_result(stdout=json.dumps(gog_output))

        with patch("subprocess.run", return_value=mock_result):
            result = transport.search_messages(query="from:alice")

        assert result["count"] == 1
        assert result["results"][0]["uid"] == "msg1"
        assert result["results"][0]["from"] == "alice@example.com"
        assert result["results"][0]["subject"] == "Hello"

    def test_search_empty_results(self):
        transport = GogTransport()
        mock_result = _mock_subprocess_result(stdout='{"messages": []}')

        with patch("subprocess.run", return_value=mock_result):
            result = transport.search_messages(query="nonexistent")

        assert result["count"] == 0
        assert result["results"] == []

    def test_search_handles_list_output(self):
        """Some gog versions return a bare list."""
        transport = GogTransport()
        gog_output = [
            {"id": "msg1", "subject": "Test", "from": "a@b.com", "snippet": "..."}
        ]
        mock_result = _mock_subprocess_result(stdout=json.dumps(gog_output))

        with patch("subprocess.run", return_value=mock_result):
            result = transport.search_messages(query="test")

        assert result["count"] == 1


# ── Tests: GogTransport.read_message() ──────────────────────────


class TestGogRead:
    """Verify read_message and normalization."""

    def test_read_calls_get(self):
        transport = GogTransport()
        gog_output = {
            "id": "msg123",
            "payload": {
                "headers": [
                    {"name": "From", "value": "alice@example.com"},
                    {"name": "Subject", "value": "Hello"},
                    {"name": "Date", "value": "Mon, 10 Mar 2026"},
                    {"name": "To", "value": "bob@example.com"},
                ]
            },
            "snippet": "How are you doing?",
        }
        mock_result = _mock_subprocess_result(stdout=json.dumps(gog_output))

        with patch("subprocess.run", return_value=mock_result) as mock_run:
            result = transport.read_message("msg123")

        cmd = mock_run.call_args[0][0]
        assert "get" in cmd
        assert "msg123" in cmd
        assert result["uid"] == "msg123"
        assert result["from"] == "alice@example.com"
        assert result["subject"] == "Hello"

    def test_read_with_body_field(self):
        transport = GogTransport()
        gog_output = {
            "id": "msg456",
            "body": "Full message body text here.",
            "payload": {"headers": []},
        }
        mock_result = _mock_subprocess_result(stdout=json.dumps(gog_output))

        with patch("subprocess.run", return_value=mock_result):
            result = transport.read_message("msg456")

        assert "Full message body text" in result["body"]

    def test_read_error(self):
        transport = GogTransport()
        mock_result = _mock_subprocess_result(
            stderr="message not found", returncode=1
        )

        with patch("subprocess.run", return_value=mock_result):
            result = transport.read_message("nonexistent")

        assert "error" in result


# ── Tests: GogTransport.create_draft() ──────────────────────────


class TestGogDraft:
    """Verify create_draft."""

    def test_draft_creates_with_correct_args(self):
        transport = GogTransport()
        mock_result = _mock_subprocess_result(stdout='{"id": "draft1"}')

        with patch("subprocess.run", return_value=mock_result) as mock_run:
            result = transport.create_draft(
                to="bob@example.com",
                subject="Draft Subject",
                body="Draft body",
            )

        cmd = mock_run.call_args[0][0]
        assert "drafts" in cmd
        assert "create" in cmd
        assert "--subject" in cmd
        assert result["status"] == "drafted"
        assert result["transport"] == "gog"


# ── Tests: GogTransport.list_folders() ──────────────────────────


class TestGogFolders:
    """Verify list_folders and label normalization."""

    def test_folders_returns_label_names(self):
        transport = GogTransport()
        gog_output = {
            "labels": [
                {"id": "INBOX", "name": "INBOX", "type": "system"},
                {"id": "SENT", "name": "SENT", "type": "system"},
                {"id": "Label_1", "name": "My Custom Label", "type": "user"},
            ]
        }
        mock_result = _mock_subprocess_result(stdout=json.dumps(gog_output))

        with patch("subprocess.run", return_value=mock_result):
            result = transport.list_folders()

        assert "INBOX" in result["folders"]
        assert "SENT" in result["folders"]
        assert "My Custom Label" in result["folders"]

    def test_folders_handles_string_list(self):
        """Some gog versions return labels as plain strings."""
        transport = GogTransport()
        gog_output = {"labels": ["INBOX", "SENT", "DRAFTS"]}
        mock_result = _mock_subprocess_result(stdout=json.dumps(gog_output))

        with patch("subprocess.run", return_value=mock_result):
            result = transport.list_folders()

        assert result["folders"] == ["INBOX", "SENT", "DRAFTS"]

    def test_folders_handles_list_output(self):
        """Bare list output."""
        transport = GogTransport()
        gog_output = [
            {"name": "INBOX"},
            {"name": "Starred"},
        ]
        mock_result = _mock_subprocess_result(stdout=json.dumps(gog_output))

        with patch("subprocess.run", return_value=mock_result):
            result = transport.list_folders()

        assert "INBOX" in result["folders"]
        assert "Starred" in result["folders"]


# ── Tests: IMAP-to-Gmail query mapping ──────────────────────────


class TestImapToGmailQuery:
    """Verify the _imap_to_gmail_query static method."""

    def test_unseen_maps_to_unread(self):
        assert GogTransport._imap_to_gmail_query("UNSEEN") == "is:unread"

    def test_seen_maps_to_read(self):
        assert GogTransport._imap_to_gmail_query("SEEN") == "is:read"

    def test_flagged_maps_to_starred(self):
        assert GogTransport._imap_to_gmail_query("FLAGGED") == "is:starred"

    def test_all_maps_to_newer_than(self):
        result = GogTransport._imap_to_gmail_query("ALL")
        assert "newer_than" in result

    def test_passthrough_gmail_query(self):
        """Gmail-style queries pass through unchanged."""
        q = "from:alice@b.com subject:invoice"
        assert GogTransport._imap_to_gmail_query(q) == q

    def test_case_insensitive(self):
        assert GogTransport._imap_to_gmail_query("unseen") == "is:unread"


# ── Tests: Transport factory / auto-detection ────────────────────


class TestTransportFactory:
    """Verify get_transport() auto-detection logic."""

    def test_auto_prefers_gog_when_available(self):
        with patch.dict(os.environ, {"II_MAIL_TRANSPORT": "auto"}):
            with patch.object(mail_mod, "_gog_available", return_value=True):
                transport = get_transport()
                assert isinstance(transport, GogTransport)

    def test_auto_falls_back_to_smtp(self):
        with patch.dict(os.environ, {"II_MAIL_TRANSPORT": "auto"}):
            with patch.object(mail_mod, "_gog_available", return_value=False):
                transport = get_transport()
                assert isinstance(transport, SmtpImapTransport)

    def test_force_gog(self):
        with patch.dict(os.environ, {"II_MAIL_TRANSPORT": "gog"}):
            transport = get_transport()
            assert isinstance(transport, GogTransport)

    def test_force_smtp(self):
        with patch.dict(os.environ, {"II_MAIL_TRANSPORT": "smtp"}):
            transport = get_transport()
            assert isinstance(transport, SmtpImapTransport)

    def test_default_is_auto(self):
        env = os.environ.copy()
        env.pop("II_MAIL_TRANSPORT", None)
        with patch.dict(os.environ, env, clear=True):
            with patch.object(mail_mod, "_gog_available", return_value=True):
                transport = get_transport()
                assert isinstance(transport, GogTransport)

    def test_gog_available_checks_which(self):
        with patch("shutil.which", return_value="/usr/local/bin/gog"):
            assert _gog_available() is True

        with patch("shutil.which", return_value=None):
            assert _gog_available() is False


# ── Tests: SmtpImapTransport credential check ───────────────────


class TestSmtpTransportCreds:
    """Verify SmtpImapTransport raises when credentials missing."""

    def test_send_raises_without_creds(self):
        env = os.environ.copy()
        env.pop("II_MAIL_USER", None)
        env.pop("II_MAIL_PASSWORD", None)
        with patch.dict(os.environ, env, clear=True):
            transport = SmtpImapTransport()
            with pytest.raises(EnvironmentError, match="II_MAIL_USER"):
                transport.send_message("a@b.com", "Test", "Body")

    def test_search_raises_without_creds(self):
        env = os.environ.copy()
        env.pop("II_MAIL_USER", None)
        env.pop("II_MAIL_PASSWORD", None)
        with patch.dict(os.environ, env, clear=True):
            transport = SmtpImapTransport()
            with pytest.raises(EnvironmentError, match="II_MAIL_USER"):
                transport.search_messages("ALL")

    def test_config_shows_smtp_transport(self):
        with patch.dict(os.environ, {
            "II_MAIL_USER": "user@test.com",
            "II_MAIL_PASSWORD": "pass",
        }):
            transport = SmtpImapTransport()
            info = transport.get_config_info()
            assert info["transport"] == "smtp"
            assert info["password"] == "***"


# ── Tests: GogTransport.get_config_info() ───────────────────────


class TestGogConfig:
    """Verify GogTransport config info."""

    def test_config_shows_gog_transport(self):
        transport = GogTransport(account="test@gmail.com")
        info = transport.get_config_info()
        assert info["transport"] == "gog"
        assert info["gog_account"] == "test@gmail.com"

    def test_config_shows_gog_availability(self):
        transport = GogTransport()
        with patch("shutil.which", return_value="/usr/local/bin/gog"):
            info = transport.get_config_info()
            assert info["gog_available"] is True

        with patch("shutil.which", return_value=None):
            info = transport.get_config_info()
            assert info["gog_available"] is False
