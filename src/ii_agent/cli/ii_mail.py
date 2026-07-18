#!/usr/bin/env python3
"""ii-mail — lightweight email CLI for ii-agent skills.

Supports two transport backends:

  1. **gog** (preferred) — calls the ``gog`` CLI binary which wraps Gmail
     REST API over HTTPS (port 443).  Works behind corporate firewalls that
     block SMTP/IMAP.  Ported from OpenClaw's ``gog`` pattern.
     Requires: ``gog`` on PATH + ``GOG_ACCOUNT`` env var.
     Setup: https://gogcli.sh/

  2. **smtp** (fallback) — uses Python stdlib ``smtplib`` / ``imaplib``.
     Requires: ``II_MAIL_USER`` + ``II_MAIL_PASSWORD`` env vars.

Transport selection (``II_MAIL_TRANSPORT`` env var):
  - ``"gog"``   — force gog transport
  - ``"smtp"``  — force SMTP/IMAP transport
  - ``"auto"``  — (default) use gog if available, else SMTP/IMAP

Usage
-----
  ii-mail send --to <addr> --subject <subj> [--body <text>] [--cc <addr>] [--bcc <addr>] [--html]
  ii-mail draft --to <addr> --subject <subj> [--body <text>]
  ii-mail search --query <query> [--folder INBOX] [--max 10]
  ii-mail read --uid <uid> [--folder INBOX]
  ii-mail folders
  ii-mail config --show

Environment Variables
---------------------
  II_MAIL_TRANSPORT     Transport: "auto", "gog", "smtp"       (default: auto)
  GOG_ACCOUNT           Gmail account for gog CLI               (gog transport)
  II_MAIL_SMTP_HOST     SMTP server hostname                    (default: smtp.gmail.com)
  II_MAIL_SMTP_PORT     SMTP server port                        (default: 587)
  II_MAIL_IMAP_HOST     IMAP server hostname                    (default: imap.gmail.com)
  II_MAIL_IMAP_PORT     IMAP server port                        (default: 993)
  II_MAIL_USER          Email username / address                (smtp transport)
  II_MAIL_PASSWORD      Email password or app-password          (smtp transport)
  II_MAIL_FROM          From address (defaults to II_MAIL_USER) (smtp transport)
"""
from __future__ import annotations

import argparse
import email
import email.mime.multipart
import email.mime.text
import email.utils
import imaplib
import json
import os
import shutil
import smtplib
import ssl
import subprocess
import sys
import textwrap
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------

def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


def _require_env(key: str) -> str:
    val = os.environ.get(key)
    if not val:
        print(f"ERROR: Required environment variable {key} is not set.", file=sys.stderr)
        sys.exit(1)
    return val


def _get_smtp_config() -> dict:
    return {
        "smtp_host": _env("II_MAIL_SMTP_HOST", "smtp.gmail.com"),
        "smtp_port": int(_env("II_MAIL_SMTP_PORT", "587")),
        "imap_host": _env("II_MAIL_IMAP_HOST", "imap.gmail.com"),
        "imap_port": int(_env("II_MAIL_IMAP_PORT", "993")),
        "user": _env("II_MAIL_USER"),
        "password": _env("II_MAIL_PASSWORD"),
        "from_addr": _env("II_MAIL_FROM") or _env("II_MAIL_USER"),
    }


# ---------------------------------------------------------------------------
# Transport ABC
# ---------------------------------------------------------------------------

class MailTransport(ABC):
    """Abstract base for pluggable email transport backends."""

    @abstractmethod
    def send_message(
        self, to: str, subject: str, body: str,
        cc: str = "", bcc: str = "", html: bool = False,
    ) -> dict:
        ...

    @abstractmethod
    def create_draft(
        self, to: str, subject: str, body: str = "",
        cc: str = "", bcc: str = "",
    ) -> dict:
        ...

    @abstractmethod
    def search_messages(
        self, query: str, folder: str = "INBOX", max_results: int = 10,
    ) -> dict:
        ...

    @abstractmethod
    def read_message(self, uid_or_id: str, folder: str = "INBOX") -> dict:
        ...

    @abstractmethod
    def list_folders(self) -> dict:
        ...

    @abstractmethod
    def get_config_info(self) -> dict:
        ...


# ---------------------------------------------------------------------------
# SMTP / IMAP Transport  (existing, refactored into class)
# ---------------------------------------------------------------------------

class SmtpImapTransport(MailTransport):
    """Email transport using Python stdlib smtplib/imaplib."""

    def __init__(self):
        self._cfg = _get_smtp_config()

    def _require_creds(self) -> None:
        if not self._cfg["user"] or not self._cfg["password"]:
            raise EnvironmentError(
                "SMTP transport requires II_MAIL_USER and II_MAIL_PASSWORD"
            )

    # -- send --

    def send_message(
        self, to: str, subject: str, body: str,
        cc: str = "", bcc: str = "", html: bool = False,
    ) -> dict:
        self._require_creds()
        cfg = self._cfg

        msg = email.mime.multipart.MIMEMultipart("alternative")
        msg["From"] = cfg["from_addr"]
        msg["To"] = to
        msg["Subject"] = subject
        if cc:
            msg["Cc"] = cc
        if bcc:
            msg["Bcc"] = bcc

        subtype = "html" if html else "plain"
        msg.attach(email.mime.text.MIMEText(body, subtype, "utf-8"))

        recipients: List[str] = [to]
        if cc:
            recipients.extend(a.strip() for a in cc.split(","))
        if bcc:
            recipients.extend(a.strip() for a in bcc.split(","))

        ctx = ssl.create_default_context()
        with smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"]) as server:
            server.ehlo()
            server.starttls(context=ctx)
            server.ehlo()
            server.login(cfg["user"], cfg["password"])
            server.sendmail(cfg["from_addr"], recipients, msg.as_string())

        return {
            "status": "sent",
            "to": to,
            "subject": subject,
            "transport": "smtp",
            "timestamp": datetime.utcnow().isoformat() + "Z",
        }

    # -- draft --

    def create_draft(
        self, to: str, subject: str, body: str = "",
        cc: str = "", bcc: str = "",
    ) -> dict:
        self._require_creds()
        cfg = self._cfg

        msg = email.mime.multipart.MIMEMultipart("alternative")
        msg["From"] = cfg["from_addr"]
        msg["To"] = to
        msg["Subject"] = subject
        msg["Date"] = email.utils.formatdate(localtime=True)
        msg.attach(email.mime.text.MIMEText(body, "plain", "utf-8"))

        ctx = ssl.create_default_context()
        with imaplib.IMAP4_SSL(cfg["imap_host"], cfg["imap_port"], ssl_context=ctx) as imap:
            imap.login(cfg["user"], cfg["password"])
            for folder in ["[Gmail]/Drafts", "Drafts", "INBOX.Drafts"]:
                status, _ = imap.select(f'"{folder}"')
                if status == "OK":
                    imap.append(
                        f'"{folder}"',
                        "\\Draft",
                        imaplib.Time2Internaldate(datetime.now().timetuple()),
                        msg.as_bytes(),
                    )
                    return {
                        "status": "drafted",
                        "folder": folder,
                        "to": to,
                        "subject": subject,
                        "transport": "smtp",
                    }
        return {"error": "Could not find Drafts folder"}

    # -- search --

    def search_messages(
        self, query: str, folder: str = "INBOX", max_results: int = 10,
    ) -> dict:
        self._require_creds()
        cfg = self._cfg

        ctx = ssl.create_default_context()
        with imaplib.IMAP4_SSL(cfg["imap_host"], cfg["imap_port"], ssl_context=ctx) as imap:
            imap.login(cfg["user"], cfg["password"])
            imap.select(f'"{folder}"', readonly=True)

            status, data = imap.search(None, query or "ALL")
            if status != "OK":
                return {"error": f"IMAP search failed: {status}"}

            uids = data[0].split()
            if not uids:
                return {"results": [], "count": 0}

            uids = uids[-max_results:]
            uids.reverse()

            results = []
            for uid in uids:
                status, msg_data = imap.fetch(
                    uid, "(BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE)])"
                )
                if status == "OK" and msg_data[0] is not None:
                    header_bytes = (
                        msg_data[0][1] if isinstance(msg_data[0], tuple)
                        else msg_data[0]
                    )
                    msg = email.message_from_bytes(header_bytes)
                    results.append({
                        "uid": uid.decode(),
                        "from": msg.get("From", ""),
                        "to": msg.get("To", ""),
                        "subject": msg.get("Subject", ""),
                        "date": msg.get("Date", ""),
                    })

            return {"results": results, "count": len(results)}

    # -- read --

    def read_message(self, uid_or_id: str, folder: str = "INBOX") -> dict:
        self._require_creds()
        cfg = self._cfg

        ctx = ssl.create_default_context()
        with imaplib.IMAP4_SSL(cfg["imap_host"], cfg["imap_port"], ssl_context=ctx) as imap:
            imap.login(cfg["user"], cfg["password"])
            imap.select(f'"{folder}"', readonly=True)

            status, msg_data = imap.fetch(uid_or_id.encode(), "(RFC822)")
            if status != "OK" or msg_data[0] is None:
                return {"error": f"Could not fetch UID {uid_or_id}"}

            raw = (
                msg_data[0][1] if isinstance(msg_data[0], tuple)
                else msg_data[0]
            )
            msg = email.message_from_bytes(raw)

            body_text = ""
            if msg.is_multipart():
                for part in msg.walk():
                    ct = part.get_content_type()
                    if ct == "text/plain":
                        body_text = part.get_payload(decode=True).decode(
                            "utf-8", errors="replace"
                        )
                        break
                    elif ct == "text/html" and not body_text:
                        body_text = part.get_payload(decode=True).decode(
                            "utf-8", errors="replace"
                        )
            else:
                body_text = msg.get_payload(decode=True).decode(
                    "utf-8", errors="replace"
                )

            return {
                "uid": uid_or_id,
                "from": msg.get("From", ""),
                "to": msg.get("To", ""),
                "subject": msg.get("Subject", ""),
                "date": msg.get("Date", ""),
                "body": body_text[:5000],
            }

    # -- folders --

    def list_folders(self) -> dict:
        self._require_creds()
        cfg = self._cfg

        ctx = ssl.create_default_context()
        with imaplib.IMAP4_SSL(cfg["imap_host"], cfg["imap_port"], ssl_context=ctx) as imap:
            imap.login(cfg["user"], cfg["password"])
            status, folders = imap.list()
            if status != "OK":
                return {"error": "IMAP LIST failed"}

            folder_names = []
            for f in folders:
                if isinstance(f, bytes):
                    decoded = f.decode("utf-8", errors="replace")
                    parts = decoded.rsplit('"', 2)
                    if len(parts) >= 2:
                        folder_names.append(parts[-1].strip().strip('"'))
                    else:
                        folder_names.append(decoded)
            return {"folders": folder_names}

    # -- config --

    def get_config_info(self) -> dict:
        cfg = self._cfg.copy()
        cfg["password"] = "***" if cfg["password"] else "(not set)"
        cfg["transport"] = "smtp"
        return cfg


# ---------------------------------------------------------------------------
# Gog Transport  (OpenClaw pattern — Gmail API over HTTPS via gog CLI)
# ---------------------------------------------------------------------------

class GogTransport(MailTransport):
    """Email transport using the ``gog`` CLI (https://gogcli.sh/).

    All traffic goes over HTTPS (port 443) via Gmail REST API — bypasses
    corporate firewalls that block SMTP/IMAP ports.
    """

    def __init__(self, gog_binary: str = "gog", account: str = ""):
        self._gog = gog_binary
        self._account = account or os.environ.get("GOG_ACCOUNT", "")

    def _run(self, *args: str) -> dict:
        """Execute a gog command and return parsed JSON output."""
        cmd: List[str] = [self._gog]
        if self._account:
            cmd.extend(["--account", self._account])
        cmd.extend(args)
        cmd.append("--json")

        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=60,
            )
        except FileNotFoundError:
            return {"error": f"gog binary not found: {self._gog}"}
        except subprocess.TimeoutExpired:
            return {"error": "gog command timed out (60s)"}

        if result.returncode != 0:
            stderr = result.stderr.strip()
            return {"error": stderr or f"gog exited with code {result.returncode}"}

        stdout = result.stdout.strip()
        if not stdout:
            return {"status": "ok"}

        try:
            return json.loads(stdout)
        except json.JSONDecodeError:
            # gog may output non-JSON text for some commands
            return {"status": "ok", "output": stdout}

    # -- send --

    def send_message(
        self, to: str, subject: str, body: str,
        cc: str = "", bcc: str = "", html: bool = False,
    ) -> dict:
        args = ["gmail", "send", "--to", to, "--subject", subject]
        if html:
            args.extend(["--body-html", body])
        else:
            args.extend(["--body", body])
        if cc:
            args.extend(["--cc", cc])
        if bcc:
            args.extend(["--bcc", bcc])

        result = self._run(*args)
        if "error" not in result:
            result.setdefault("status", "sent")
            result.setdefault("to", to)
            result.setdefault("subject", subject)
            result["transport"] = "gog"
            result.setdefault("timestamp", datetime.utcnow().isoformat() + "Z")
        return result

    # -- draft --

    def create_draft(
        self, to: str, subject: str, body: str = "",
        cc: str = "", bcc: str = "",
    ) -> dict:
        args = ["gmail", "drafts", "create", "--subject", subject]
        if body:
            args.extend(["--body", body])
        # Note: gog drafts create doesn't support --to directly in all versions,
        # but the subject/body are the key fields for a draft.
        result = self._run(*args)
        if "error" not in result:
            result.setdefault("status", "drafted")
            result.setdefault("to", to)
            result.setdefault("subject", subject)
            result["transport"] = "gog"
        return result

    # -- search --

    def search_messages(
        self, query: str, folder: str = "INBOX", max_results: int = 10,
    ) -> dict:
        # gog uses Gmail search syntax (not IMAP).
        # Map common IMAP queries to Gmail syntax for compatibility.
        gmail_query = self._imap_to_gmail_query(query)

        result = self._run(
            "gmail", "search", gmail_query, "--max", str(max_results),
        )
        if "error" in result:
            return result

        # Normalize gog output to match SmtpImapTransport format
        return self._normalize_search_results(result)

    @staticmethod
    def _imap_to_gmail_query(query: str) -> str:
        """Best-effort mapping of IMAP search to Gmail search syntax.

        IMAP: ``UNSEEN``, ``(FROM "alice@b.com")``, ``(SUBJECT "hello")``
        Gmail: ``is:unread``, ``from:alice@b.com``, ``subject:hello``
        """
        q = query.strip()
        # Pass through if it's already Gmail-style or plain text
        if not q or q == "ALL":
            return "newer_than:30d"

        mappings = {
            "UNSEEN": "is:unread",
            "SEEN": "is:read",
            "FLAGGED": "is:starred",
            "UNFLAGGED": "-is:starred",
            "ANSWERED": "is:sent",
        }
        if q.upper() in mappings:
            return mappings[q.upper()]

        # Already Gmail-style query — pass through
        return q

    @staticmethod
    def _normalize_search_results(raw: dict) -> dict:
        """Normalize gog search output to {results: [{uid, from, to, subject, date}], count: N}."""
        # gog --json search returns a list of message objects or a wrapper
        messages = []
        if isinstance(raw, list):
            items = raw
        elif isinstance(raw, dict):
            items = raw.get("messages", raw.get("threads", raw.get("results", [])))
            if not isinstance(items, list):
                items = []
        else:
            items = []

        for item in items:
            if isinstance(item, dict):
                # gog message format may vary; extract common fields
                headers = {}
                for h in item.get("payload", {}).get("headers", []):
                    headers[h.get("name", "")] = h.get("value", "")

                messages.append({
                    "uid": item.get("id", item.get("threadId", "")),
                    "from": headers.get("From", item.get("from", "")),
                    "to": headers.get("To", item.get("to", "")),
                    "subject": headers.get("Subject", item.get("subject", "")),
                    "date": headers.get("Date", item.get("date", "")),
                    "snippet": item.get("snippet", ""),
                })

        return {"results": messages, "count": len(messages)}

    # -- read --

    def read_message(self, uid_or_id: str, folder: str = "INBOX") -> dict:
        result = self._run("gmail", "get", uid_or_id)
        if "error" in result:
            return result

        # Normalize to {uid, from, to, subject, date, body}
        return self._normalize_message(uid_or_id, result)

    @staticmethod
    def _normalize_message(uid: str, raw: dict) -> dict:
        """Normalize gog message output to match SmtpImapTransport format."""
        headers = {}
        payload = raw.get("payload", {})
        for h in payload.get("headers", []):
            headers[h.get("name", "")] = h.get("value", "")

        # Extract body — gog may provide decoded body or base64 parts
        body = raw.get("body", raw.get("text", ""))
        if not body:
            body = raw.get("snippet", "")

        return {
            "uid": raw.get("id", uid),
            "from": headers.get("From", raw.get("from", "")),
            "to": headers.get("To", raw.get("to", "")),
            "subject": headers.get("Subject", raw.get("subject", "")),
            "date": headers.get("Date", raw.get("date", "")),
            "body": body[:5000],
        }

    # -- folders / labels --

    def list_folders(self) -> dict:
        result = self._run("gmail", "labels", "list")
        if "error" in result:
            return result

        # Normalize to {"folders": [...]}
        labels = []
        if isinstance(result, list):
            items = result
        elif isinstance(result, dict):
            items = result.get("labels", result.get("results", []))
            if not isinstance(items, list):
                items = []
        else:
            items = []

        for item in items:
            if isinstance(item, dict):
                labels.append(item.get("name", item.get("id", str(item))))
            elif isinstance(item, str):
                labels.append(item)

        return {"folders": labels}

    # -- config --

    def get_config_info(self) -> dict:
        return {
            "transport": "gog",
            "gog_binary": self._gog,
            "gog_account": self._account or "(from GOG_ACCOUNT env)",
            "gog_available": shutil.which(self._gog) is not None,
        }


# ---------------------------------------------------------------------------
# Transport factory
# ---------------------------------------------------------------------------

def _gog_available() -> bool:
    """Check if gog binary is on PATH."""
    return shutil.which("gog") is not None


def get_transport() -> MailTransport:
    """Create the appropriate transport based on II_MAIL_TRANSPORT env var.

    - ``"gog"``  — force gog CLI transport
    - ``"smtp"`` — force SMTP/IMAP transport
    - ``"auto"`` — (default) use gog if on PATH, else SMTP/IMAP
    """
    mode = os.environ.get("II_MAIL_TRANSPORT", "auto").lower()

    if mode == "gog":
        return GogTransport()
    elif mode == "smtp":
        return SmtpImapTransport()
    else:  # "auto"
        if _gog_available():
            return GogTransport()
        return SmtpImapTransport()


# ---------------------------------------------------------------------------
# CLI commands — thin wrappers around transport methods
# ---------------------------------------------------------------------------

def cmd_send(args: argparse.Namespace) -> None:
    """Send an email via the active transport."""
    transport = get_transport()
    result = transport.send_message(
        to=args.to,
        subject=args.subject,
        body=args.body or "",
        cc=args.cc or "",
        bcc=args.bcc or "",
        html=getattr(args, "html", False),
    )
    print(json.dumps(result, indent=2))


def cmd_draft(args: argparse.Namespace) -> None:
    """Save a draft via the active transport."""
    transport = get_transport()
    result = transport.create_draft(
        to=args.to,
        subject=args.subject,
        body=args.body or "",
    )
    print(json.dumps(result, indent=2))


def cmd_search(args: argparse.Namespace) -> None:
    """Search emails via the active transport."""
    transport = get_transport()
    result = transport.search_messages(
        query=args.query or "ALL",
        folder=getattr(args, "folder", "INBOX"),
        max_results=getattr(args, "max", 10),
    )
    print(json.dumps(result, indent=2))


def cmd_read(args: argparse.Namespace) -> None:
    """Read a specific email via the active transport."""
    transport = get_transport()
    result = transport.read_message(
        uid_or_id=args.uid,
        folder=getattr(args, "folder", "INBOX"),
    )
    print(json.dumps(result, indent=2))


def cmd_folders(args: argparse.Namespace) -> None:
    """List email folders/labels via the active transport."""
    transport = get_transport()
    result = transport.list_folders()
    print(json.dumps(result, indent=2))


def cmd_config(args: argparse.Namespace) -> None:
    """Show current transport configuration."""
    transport = get_transport()
    result = transport.get_config_info()
    result["transport_mode"] = os.environ.get("II_MAIL_TRANSPORT", "auto")
    result["gog_on_path"] = _gog_available()
    print(json.dumps(result, indent=2))


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        prog="ii-mail",
        description="Lightweight email CLI for ii-agent skills",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # --- send ---
    p_send = sub.add_parser("send", help="Send an email")
    p_send.add_argument("--to", required=True, help="Recipient email")
    p_send.add_argument("--subject", required=True, help="Email subject")
    p_send.add_argument("--body", default="", help="Email body text")
    p_send.add_argument("--cc", default=None, help="CC recipients (comma-separated)")
    p_send.add_argument("--bcc", default=None, help="BCC recipients (comma-separated)")
    p_send.add_argument("--html", action="store_true", help="Treat body as HTML")
    p_send.set_defaults(func=cmd_send)

    # --- draft ---
    p_draft = sub.add_parser("draft", help="Save email as draft")
    p_draft.add_argument("--to", required=True, help="Recipient email")
    p_draft.add_argument("--subject", required=True, help="Email subject")
    p_draft.add_argument("--body", default="", help="Draft body text")
    p_draft.set_defaults(func=cmd_draft)

    # --- search ---
    p_search = sub.add_parser("search", help="Search emails")
    p_search.add_argument("--query", default="ALL", help="Search query")
    p_search.add_argument("--folder", default="INBOX", help="Folder (SMTP) or ignored (gog)")
    p_search.add_argument("--max", type=int, default=10, help="Max results")
    p_search.set_defaults(func=cmd_search)

    # --- read ---
    p_read = sub.add_parser("read", help="Read a specific email by UID/ID")
    p_read.add_argument("--uid", required=True, help="Email UID (SMTP) or message ID (gog)")
    p_read.add_argument("--folder", default="INBOX", help="Folder (SMTP) or ignored (gog)")
    p_read.set_defaults(func=cmd_read)

    # --- folders ---
    p_folders = sub.add_parser("folders", help="List email folders/labels")
    p_folders.set_defaults(func=cmd_folders)

    # --- config ---
    p_config = sub.add_parser("config", help="Show configuration")
    p_config.add_argument("--show", action="store_true", default=True)
    p_config.set_defaults(func=cmd_config)

    args = parser.parse_args()
    try:
        args.func(args)
    except EnvironmentError as e:
        print(json.dumps({"error": str(e)}), file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(json.dumps({"error": str(e)}), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
