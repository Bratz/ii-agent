"""Bash tool for executing shell commands.

This completes the implementation specified in Anthropic's blogpost:
https://www.anthropic.com/engineering/swe-bench-sonnet.

This tool allows the agent to execute bash commands in a controlled environment.
It provides a simple interface for running shell commands and getting their output.
It also supports command filters for transforming commands before execution.

Changes from original:
  - Windows support via subprocess.run() (pexpect only on Unix)
  - Web-based approval via message_queue (replaces console input())
  - Sensitive command patterns that ALWAYS require approval (e.g. ii-mail send)
"""

import asyncio
import logging
import platform
import re
import subprocess
import time
import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.ii_agent.core.event import RealtimeEvent, EventType
from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput

logger = logging.getLogger(__name__)

IS_WINDOWS = platform.system() == "Windows"

# ── Approval timeout (matches approval_tool.py) ──────────────────
APPROVAL_TIMEOUT_SECONDS = 120

# ── Sensitive command patterns ────────────────────────────────────
# Commands matching ANY of these patterns will ALWAYS require
# web-based approval before execution, regardless of
# require_confirmation setting.  This is the hard gate.
SENSITIVE_COMMAND_PATTERNS: List[re.Pattern] = [
    re.compile(r"\bii-mail\s+send\b", re.IGNORECASE),
    re.compile(r"\bii-mail\s+draft\b", re.IGNORECASE),
    re.compile(r"\brm\s+-rf\b", re.IGNORECASE),
    re.compile(r"\bsudo\b", re.IGNORECASE),
    re.compile(r"\bcurl\b.*-X\s*(POST|PUT|DELETE)\b", re.IGNORECASE),
    # System mailers — should be banned but mark sensitive as safety net
    re.compile(r"\bsendmail\b", re.IGNORECASE),
    re.compile(r"\bmail\s+-s\b", re.IGNORECASE),  # mail -s "subject"
    re.compile(r"\bmailx\b", re.IGNORECASE),
    re.compile(r"\bmutt\b", re.IGNORECASE),
    # Python/curl email attempts (LLMs sometimes try these)
    re.compile(r"\bpython.*smtplib\b", re.IGNORECASE),
    re.compile(r"\bpython.*email\.mime\b", re.IGNORECASE),
]


# ── Shell helpers ─────────────────────────────────────────────────

def _start_persistent_shell_unix(timeout: int):
    """Start a persistent bash shell via pexpect (Unix only)."""
    import pexpect

    child = pexpect.spawn(
        "/bin/bash", encoding="utf-8", echo=False, timeout=timeout
    )
    custom_prompt = "PEXPECT_PROMPT>> "
    child.sendline("stty -onlcr")
    child.sendline("unset PROMPT_COMMAND")
    child.sendline(f"PS1='{custom_prompt}'")
    child.expect(custom_prompt)
    return child, custom_prompt


def _run_command_unix(child, custom_prompt: str, cmd: str) -> str:
    """Run a single command in the persistent pexpect shell (Unix)."""
    child.sendline(cmd)
    child.expect(custom_prompt)
    raw_output = child.before.strip()
    ansi_escape = re.compile(r"\x1B\[[0-?]*[ -/]*[@-~]")
    clean_output = ansi_escape.sub("", raw_output)
    if clean_output.startswith("\r"):
        clean_output = clean_output[1:]
    return clean_output


def _run_command_windows(cmd: str, cwd: Optional[Path], timeout: int) -> str:
    """Run a single command via subprocess (Windows).

    Uses cmd /C for plain commands or Git Bash if available.
    """
    import os
    import shutil

    # Prefer Git Bash for consistent POSIX-style commands
    git_bash = r"C:\Program Files\Git\bin\bash.exe"
    if os.path.exists(git_bash):
        shell_args = [git_bash, "-c", cmd]
    elif shutil.which("bash"):
        # WSL or MSYS bash on PATH
        shell_args = ["bash", "-c", cmd]
    else:
        # Fallback to cmd.exe
        shell_args = ["cmd", "/C", cmd]

    try:
        result = subprocess.run(
            shell_args,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(cwd) if cwd else None,
            env={**os.environ},
        )
        output = result.stdout
        if result.returncode != 0 and result.stderr:
            output = output + "\n" + result.stderr if output else result.stderr
        return output.strip()
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"Command timed out after {timeout}s: {cmd}")


# Legacy aliases for callers that still reference the old names
def start_persistent_shell(timeout: int):
    """Start a persistent shell.  Unix-only (raises on Windows)."""
    if IS_WINDOWS:
        raise RuntimeError(
            "Persistent pexpect shell is not supported on Windows. "
            "Use _run_command_windows() instead."
        )
    return _start_persistent_shell_unix(timeout)


def run_command(child, custom_prompt, cmd):
    """Run a command in a persistent shell (Unix only)."""
    return _run_command_unix(child, custom_prompt, cmd)


# ── Command filters ───────────────────────────────────────────────

class CommandFilter(ABC):
    """Abstract base class for command filters.

    Command filters transform commands before they are executed.
    They can be used to implement remote execution, sandboxing, etc.
    """

    @abstractmethod
    def filter_command(self, command: str) -> str:
        """Transform a command before execution.

        Args:
            command: The original command

        Returns:
            The transformed command
        """
        pass


class SSHCommandFilter(CommandFilter):
    """Filter that wraps commands for execution over SSH."""

    def __init__(
        self,
        host: str,
        user: Optional[str] = None,
        port: int = 22,
        identity_file: Optional[Path] = None,
    ):
        self.host = host
        self.user = user
        self.port = port
        self.identity_file = identity_file

    def filter_command(self, command: str) -> str:
        ssh_parts: List[str] = ["ssh"]
        if self.port != 22:
            ssh_parts.extend(["-p", str(self.port)])
        if self.identity_file:
            ssh_parts.extend(["-i", str(self.identity_file)])
        host_str = f"{self.user}@{self.host}" if self.user else self.host
        ssh_parts.append(host_str)
        escaped_cmd = command.replace('"', '\\"')
        ssh_parts.append(f'"{escaped_cmd}"')
        return " ".join(ssh_parts)


class DockerCommandFilter(CommandFilter):
    """Filter that wraps commands for execution in a Docker container."""

    def __init__(self, container: str, user: Optional[str] = None):
        self.container = container
        self.user = user

    def filter_command(self, command: str) -> str:
        docker_parts = ["docker", "exec"]
        if self.user:
            docker_parts.extend(["-u", self.user])
        docker_parts.append(self.container)
        escaped_cmd = command.replace('"', '\\"')
        docker_parts.extend(["/bin/bash", "-l", "-c", f'"{escaped_cmd}"'])
        return " ".join(docker_parts)


# ── BashTool ──────────────────────────────────────────────────────

class BashTool(LLMTool):
    """A tool for executing bash commands.

    This tool allows the agent to run shell commands and get their output.
    Commands are executed in a controlled environment with appropriate safeguards.
    Command filters can be added to transform commands before execution.

    On Unix: uses a persistent pexpect shell for stateful sessions.
    On Windows: uses subprocess.run() per command (stateless).

    Approval modes:
      - Web mode (message_queue provided): emits APPROVAL_REQUIRED event
        and polls for user response via WebSocket, same as ApprovalTool.
      - CLI mode (no message_queue): uses console input().
      - Sensitive commands (ii-mail send, rm -rf, sudo, etc.) ALWAYS
        require approval regardless of require_confirmation flag.
    """

    name = "bash"
    description = """\
Run commands in a bash shell
* When invoking this tool, the contents of the "command" parameter does NOT need to be XML-escaped.
* You have access to common linux and python packages via apt and pip.
* State is persistent across command calls and discussions with the user.
* To inspect a particular line range of a file, e.g. lines 10-25, try 'sed -n 10,25p /path/to/the/file'.
* Please avoid commands that may produce a very large amount of output.
* Please run long lived commands in the background, e.g. 'sleep 10 &' or start a server in the background.
* IMPORTANT: For sending emails, ALWAYS use the `ii-mail` CLI tool (e.g. `ii-mail send --to "..." --subject "..." --body "..."`). NEVER use sendmail, mail, mutt, mailx, or any other system mailer — they are banned and will be rejected.
* IMPORTANT: For sensitive operations (sending emails, deleting files, etc.) the command will require user approval before execution."""

    input_schema = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "The bash command to run.",
            },
        },
        "required": ["command"],
    }

    def __init__(
        self,
        workspace_root: Optional[Path] = None,
        require_confirmation: bool = True,
        command_filters: Optional[List[CommandFilter]] = None,
        timeout: int = 60,
        additional_banned_command_strs: Optional[List[str]] = None,
        message_queue: Optional[asyncio.Queue] = None,
        sensitive_patterns: Optional[List[re.Pattern]] = None,
    ):
        """Initialize the BashTool.

        Args:
            workspace_root: Root directory of the workspace
            require_confirmation: Whether to require user confirmation
            command_filters: Optional list of command filters
            timeout: Command execution timeout in seconds
            additional_banned_command_strs: Extra banned command strings
            message_queue: Async queue for web-based approval events.
                           When provided, approval uses WebSocket instead
                           of console input().
            sensitive_patterns: Regex patterns for commands that ALWAYS
                                require approval.  Defaults to
                                SENSITIVE_COMMAND_PATTERNS.
        """
        super().__init__()
        self.workspace_root = workspace_root
        self.require_confirmation = require_confirmation
        self.command_filters = command_filters or []
        self.timeout = timeout
        self._message_queue = message_queue
        self._pending: Dict[str, Optional[bool]] = {}
        self._sensitive_patterns = (
            sensitive_patterns
            if sensitive_patterns is not None
            else SENSITIVE_COMMAND_PATTERNS
        )

        self.banned_command_strs = [
            "git init",
            "git commit",
            "git add",
            # Ban system mailers — the LLM must use ii-mail instead.
            # Without this, models default to sendmail/mail/mutt which
            # either don't exist or bypass the ii-mail approval flow.
            "sendmail",
            "/usr/sbin/sendmail",
            "/usr/lib/sendmail",
            "mailx",
            "mutt",
        ]
        if additional_banned_command_strs is not None:
            self.banned_command_strs.extend(additional_banned_command_strs)

        # Platform-specific shell initialization
        self._use_subprocess = IS_WINDOWS
        self.child = None
        self.custom_prompt = None

        if not IS_WINDOWS:
            try:
                self.child, self.custom_prompt = _start_persistent_shell_unix(
                    timeout=timeout
                )
                if self.workspace_root:
                    _run_command_unix(
                        self.child,
                        self.custom_prompt,
                        f"cd {self.workspace_root}",
                    )
            except Exception as exc:
                logger.warning(
                    "pexpect shell failed, falling back to subprocess: %s", exc
                )
                self._use_subprocess = True
        else:
            logger.info(
                "Windows detected — using subprocess.run() for exec tool"
            )

    # ── Approval helpers ──────────────────────────────────────────

    def _is_sensitive(self, command: str) -> bool:
        """Check if a command matches any sensitive pattern."""
        return any(p.search(command) for p in self._sensitive_patterns)

    def _request_web_approval(
        self, command: str, display_command: str
    ) -> bool:
        """Emit APPROVAL_REQUIRED event and poll for response.

        Returns True if approved, False if denied or timed out.
        Uses the same pattern as ApprovalTool.
        """
        approval_id = str(uuid.uuid4())
        self._pending[approval_id] = None

        # Determine risk level
        risk = "high" if self._is_sensitive(command) else "medium"

        event = RealtimeEvent(
            type=EventType.APPROVAL_REQUIRED,
            content={
                "approval_id": approval_id,
                "action_description": (
                    f"Execute command: {display_command}"
                ),
                "command": command,
                "risk_level": risk,
            },
        )
        self._message_queue.put_nowait(event)
        logger.info(
            "Approval requested for command (risk=%s): %s", risk, command
        )

        # Poll for response
        start = time.time()
        while time.time() - start < APPROVAL_TIMEOUT_SECONDS:
            result = self._pending.get(approval_id)
            if result is not None:
                del self._pending[approval_id]
                logger.info(
                    "Command %s: %s",
                    "approved" if result else "denied",
                    command,
                )
                return result
            time.sleep(0.5)

        # Timeout → deny
        self._pending.pop(approval_id, None)
        logger.warning("Approval timed out for command: %s", command)
        return False

    def _get_approval(self, command: str, display_command: str) -> bool:
        """Get user approval for a command.

        Uses web-based approval if message_queue is available,
        otherwise falls back to console input().
        """
        if self._message_queue is not None:
            return self._request_web_approval(command, display_command)
        else:
            # CLI fallback
            try:
                confirmation = input(
                    f"Do you want to execute the command: "
                    f"{display_command}? (y/n): "
                )
                return confirmation.lower() == "y"
            except (EOFError, OSError):
                logger.warning(
                    "Console input unavailable — denying command: %s", command
                )
                return False

    # ── Command filters ───────────────────────────────────────────

    def add_command_filter(self, command_filter: CommandFilter) -> None:
        """Add a command filter to the filter chain."""
        self.command_filters.append(command_filter)

    def apply_filters(self, command: str) -> str:
        """Apply all command filters to a command."""
        filtered_command = command
        for f in self.command_filters:
            filtered_command = f.filter_command(filtered_command)
        return filtered_command

    # ── Execution ─────────────────────────────────────────────────

    def _execute(self, command: str) -> str:
        """Execute a command using the appropriate backend."""
        if self._use_subprocess:
            return _run_command_windows(
                command, self.workspace_root, self.timeout
            )
        else:
            return _run_command_unix(self.child, self.custom_prompt, command)

    def _ensure_shell_healthy(self):
        """Verify the persistent shell is still alive (Unix only)."""
        if self._use_subprocess:
            return  # subprocess is stateless — always healthy
        try:
            echo_result = _run_command_unix(
                self.child, self.custom_prompt, "echo hello"
            )
            assert echo_result.strip() == "hello"
        except Exception:
            logger.info("Persistent shell unhealthy — restarting")
            self.child, self.custom_prompt = _start_persistent_shell_unix(
                self.timeout
            )

    def run_impl(
        self,
        tool_input: Dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        """Execute a bash command and return its output."""
        original_command = tool_input["command"]

        # Apply all command filters
        command = self.apply_filters(original_command)
        aux_data = {
            "original_command": original_command,
            "executed_command": command,
        }

        display_command = original_command
        if command != original_command:
            display_command = f"{original_command}\nTransformed to: {command}"

        # ── Banned commands ───────────────────────────────────────
        for banned_str in self.banned_command_strs:
            if banned_str in command:
                return ToolImplOutput(
                    f"Command not executed due to banned string: "
                    f"{banned_str} found in {command}.",
                    f"Banned command rejected: {banned_str}",
                    aux_data | {"success": False, "reason": "Banned command"},
                )

        # ── Approval gate ─────────────────────────────────────────
        # Sensitive commands ALWAYS require approval.
        # Other commands require approval only if require_confirmation=True.
        needs_approval = (
            self._is_sensitive(command) or self.require_confirmation
        )
        if needs_approval:
            approved = self._get_approval(command, display_command)
            if not approved:
                reason = (
                    "Sensitive command requires approval"
                    if self._is_sensitive(command)
                    else "User did not confirm"
                )
                return ToolImplOutput(
                    f"Command not executed: {reason}. "
                    f"The user denied execution of: {display_command}",
                    "Command execution cancelled",
                    aux_data | {"success": False, "reason": reason},
                )

        # ── Health check (Unix persistent shell) ──────────────────
        self._ensure_shell_healthy()

        # ── Execute ───────────────────────────────────────────────
        try:
            result = self._execute(command)
        except TimeoutError:
            return ToolImplOutput(
                "Command timed out. Please try again.",
                "Command timed out",
                aux_data | {"success": False},
            )
        except Exception as e:
            if "Timeout exceeded." in str(e):
                return ToolImplOutput(
                    "Command timed out. Please try again.",
                    "Command timed out",
                    aux_data | {"success": False},
                )
            return ToolImplOutput(
                f"Error executing command: {str(e)}",
                f"Failed to execute command '{original_command}'",
                aux_data | {"success": False, "error": str(e)},
            )

        return ToolImplOutput(
            result,
            f"Command '{command}' executed.",
            aux_data | {"success": True},
        )

    def get_tool_start_message(self, tool_input: Dict[str, Any]) -> str:
        return f"Executing bash command: {tool_input['command']}"


# ── Factory functions ─────────────────────────────────────────────


def create_bash_tool(
    ask_user_permission: bool = True,
    cwd: Optional[Path] = None,
    command_filters: Optional[List[CommandFilter]] = None,
    additional_banned_command_strs: Optional[List[str]] = None,
    message_queue: Optional[asyncio.Queue] = None,
) -> BashTool:
    """Create a bash tool for executing bash commands.

    Args:
        ask_user_permission: Whether to ask user permission for commands
        cwd: Default working directory for commands
        command_filters: Optional list of command filters
        additional_banned_command_strs: Extra banned command patterns
        message_queue: Async queue for web-based approval.
                       When provided, approval uses WebSocket UI
                       instead of console input().

    Returns:
        BashTool instance configured with the provided parameters
    """
    return BashTool(
        workspace_root=cwd,
        require_confirmation=ask_user_permission,
        command_filters=command_filters,
        additional_banned_command_strs=additional_banned_command_strs,
        message_queue=message_queue,
    )


def create_ssh_bash_tool(
    host: str,
    user: Optional[str] = None,
    port: int = 22,
    identity_file: Optional[Path] = None,
    ask_user_permission: bool = True,
    cwd: Optional[Path] = None,
) -> BashTool:
    """Create a bash tool that executes commands over SSH."""
    ssh_filter = SSHCommandFilter(
        host=host,
        user=user,
        port=port,
        identity_file=identity_file,
    )
    return create_bash_tool(
        ask_user_permission=ask_user_permission,
        cwd=cwd,
        command_filters=[ssh_filter],
    )


def create_docker_bash_tool(
    container: str,
    user: Optional[str] = None,
    ask_user_permission: bool = True,
    cwd: Optional[Path] = None,
    additional_banned_command_strs: Optional[List[str]] = None,
) -> BashTool:
    """Create a bash tool that executes commands in a Docker container."""
    docker_filter = DockerCommandFilter(
        container=container,
        user=user,
    )
    return create_bash_tool(
        ask_user_permission=ask_user_permission,
        cwd=cwd,
        command_filters=[docker_filter],
        additional_banned_command_strs=additional_banned_command_strs,
    )
