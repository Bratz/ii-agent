"""Pi RPC subprocess wrapper.

Manages a ``pi --rpc`` child process, communicating via JSONL over
stdin/stdout.  Thread-safe — designed to be called from the synchronous
agent loop running inside ``anyio.to_thread.run_sync()``.

Pi is a TypeScript coding agent from https://github.com/badlogic/pi-mono
with built-in Read, Write, Edit, Bash, Grep, and Find tools.  When
invoked in RPC mode it accepts JSON commands on stdin and streams
JSONL responses on stdout.

Usage::

    session = PiSession(model="claude-sonnet-4-5", workspace_dir=Path("."))
    result = session.send_prompt("Create a Python file that prints hello world")
    print(result.output_text)
    session.stop()
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import os
import platform
import queue
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)
logger.setLevel(logging.WARNING)  # Only show tool calls, errors, and agent lifecycle — suppress message_update noise

IS_WINDOWS = platform.system() == "Windows"

# Maximum output size returned to the LLM (50 KB) — kept for back-compat as the
# hard-truncation cap used when filesystem offload is unavailable.
_MAX_OUTPUT_BYTES = 50_000

# Default threshold above which summaries are offloaded to disk (32 KB).
# Overridable at call time via the PI_OUTPUT_OFFLOAD_BYTES env var.
_DEFAULT_OFFLOAD_THRESHOLD_BYTES = 32_768

# Preview shown inline when output is offloaded (first 8 KB).
_OFFLOAD_PREVIEW_BYTES = 8 * 1024
# Tail shown inline when output is offloaded (last 2 KB).
_OFFLOAD_TAIL_BYTES = 2 * 1024


def _resolve_offload_threshold() -> int:
    """Read PI_OUTPUT_OFFLOAD_BYTES at call time, fall back to the default.

    Invalid values (non-integer, <= 0) produce a warning and return the default.
    """
    raw = os.environ.get("PI_OUTPUT_OFFLOAD_BYTES")
    if raw is None or raw == "":
        return _DEFAULT_OFFLOAD_THRESHOLD_BYTES
    try:
        value = int(raw)
    except (TypeError, ValueError):
        logger.warning(
            "PI_OUTPUT_OFFLOAD_BYTES=%r is not an integer; using default %d",
            raw, _DEFAULT_OFFLOAD_THRESHOLD_BYTES,
        )
        return _DEFAULT_OFFLOAD_THRESHOLD_BYTES
    if value <= 0:
        logger.warning(
            "PI_OUTPUT_OFFLOAD_BYTES=%d is not positive; using default %d",
            value, _DEFAULT_OFFLOAD_THRESHOLD_BYTES,
        )
        return _DEFAULT_OFFLOAD_THRESHOLD_BYTES
    return value


@dataclass
class PiToolCall:
    """A single tool call made by Pi during execution."""
    tool_name: str
    tool_input: Dict[str, Any]
    tool_output: str = ""


@dataclass
class PiPromptResult:
    """Structured result from a Pi prompt execution."""
    output_text: str = ""
    files_modified: List[str] = field(default_factory=list)
    tool_calls: List[PiToolCall] = field(default_factory=list)
    error: Optional[str] = None
    raw_events: List[Dict[str, Any]] = field(default_factory=list)
    # Workspace root used for filesystem offload of oversized summaries.
    # Attached here (rather than threaded through summary() kwargs) because
    # both existing callers — pi_code_execution_tool.py and pi_native_agent's
    # _build_response_text — call result.summary() with no arguments and
    # don't have workspace_dir in scope. Populated by PiSession when it
    # creates the result; None means "offload disabled, fall back to truncation."
    workspace_dir: Optional[Path] = None

    @property
    def success(self) -> bool:
        """Consider the task successful if there's meaningful output,
        even if a non-fatal error was reported along the way.
        A task with tool calls AND output text likely succeeded despite
        a late-stage errorMessage from Pi.
        """
        if self.error is None:
            return True
        # If Pi did substantial work and produced output, treat as success
        # (the error may be non-fatal, e.g. a single failed bash command)
        if self.tool_calls and self.output_text:
            return True
        return False

    def summary(self, max_chars: int = _MAX_OUTPUT_BYTES) -> str:
        """Format a human-readable summary for the LLM.

        For outputs above the offload threshold (PI_OUTPUT_OFFLOAD_BYTES,
        default 32 KB), write the full formatted summary to
        ``<workspace>/_outputs/<ts>-<uuid8>.md`` and return a short
        preview+tail representation instead of hard-truncating.

        If offload is unavailable (no workspace_dir, write failure), fall
        back to the legacy hard truncation at ``max_chars`` so the agent
        turn still completes.
        """
        parts: list[str] = []

        if self.error:
            parts.append(f"## Error\n{self.error}")

        if self.files_modified:
            parts.append("## Files Modified")
            for f in self.files_modified:
                parts.append(f"- {f}")

        if self.tool_calls:
            parts.append(f"\n## Tool Calls ({len(self.tool_calls)} total)")
            for tc in self.tool_calls:
                parts.append(f"### {tc.tool_name}")
                if tc.tool_input:
                    # Show relevant input params (skip large blobs)
                    brief = {k: v for k, v in tc.tool_input.items()
                             if isinstance(v, str) and len(v) < 500}
                    if brief:
                        parts.append(f"Input: {json.dumps(brief, indent=2)}")
                if tc.tool_output:
                    output = tc.tool_output
                    if len(output) > 2000:
                        output = output[:2000] + "\n... (truncated)"
                    parts.append(f"Output:\n```\n{output}\n```")

        if self.output_text:
            parts.append(f"\n## Pi's Response\n{self.output_text}")

        result = "\n".join(parts) if parts else "Pi completed with no output."

        threshold = _resolve_offload_threshold()

        # Small output — preserve legacy behaviour exactly.
        if len(result) <= threshold:
            return result

        # Oversized — try filesystem offload.
        if self.workspace_dir is not None:
            try:
                outputs_dir = self.workspace_dir / "_outputs"
                outputs_dir.mkdir(parents=True, exist_ok=True)
                ts = _dt.datetime.utcnow().strftime("%Y-%m-%dT%H%M%S")
                fname = f"{ts}-{uuid.uuid4().hex[:8]}.md"
                fpath = outputs_dir / fname
                fpath.write_text(result, encoding="utf-8")

                preview = result[:_OFFLOAD_PREVIEW_BYTES]
                tail = result[-_OFFLOAD_TAIL_BYTES:] if len(result) > _OFFLOAD_PREVIEW_BYTES + _OFFLOAD_TAIL_BYTES else ""
                rel_path = f"_outputs/{fname}"
                byte_count = len(result.encode("utf-8"))

                offloaded = [
                    "## Pi Output (offloaded)",
                    "",
                    f"Full output saved to: `{rel_path}` ({byte_count:,} bytes)",
                    "",
                    f"### Preview (first {_OFFLOAD_PREVIEW_BYTES // 1024} KB)",
                    "",
                    preview,
                    "...",
                ]
                if tail:
                    offloaded.extend([
                        f"### Tail (last {_OFFLOAD_TAIL_BYTES // 1024} KB)",
                        "",
                        tail,
                    ])
                return "\n".join(offloaded)
            except Exception as e:
                logger.warning(
                    "Pi output offload failed (%s); falling back to hard truncation",
                    e,
                )

        # Fallback: legacy hard truncation.
        if len(result) > max_chars:
            result = result[:max_chars] + "\n\n... (output truncated at 50KB)"
        return result


class PiSession:
    """Manages a Pi subprocess (RPC or Embedded pi-runner mode).

    Two modes:
      1. **RPC mode** (legacy): Spawns ``pi --mode rpc``. Pi has only built-in
         tools (Read, Write, Edit, Bash, Grep, Find). No custom tools.
      2. **Embedded mode** (OpenClaw pattern): Spawns ``node pi-runner/dist/main.js``
         which embeds Pi via ``createAgentSession({ customTools })`` and gives Pi
         access to all ii-agent tools (web_search, canvas, banking, email, etc.).

    The mode is determined by ``use_embedded``:
      - ``True`` (default for agent-form agents): full tool suite via pi-runner
      - ``False`` (legacy): bare Pi subprocess with RPC protocol

    Lifecycle:
        1. Created in ``assemble_tools_from_config()`` when ``pi_coding`` is enabled.
        2. Lazily started on first ``send_prompt()`` call.
        3. Stopped on WebSocket disconnect via ``cleanup_connection()``.

    Thread safety:
        - A ``_write_lock`` serialises writes to stdin.
        - A ``_prompt_lock`` is kept as a safety-net (non-blocking acquire
          first, blocking fallback) to prevent concurrent stdin prompt
          writes — Pi processes prompts sequentially.
        - A dedicated reader thread routes stdout events to per-prompt
          queues using ``_active_prompt_key`` (lifecycle-based routing)
          or the event's ``promptId`` field (pi-runner tagged routing).
        - ``send_prompt()`` blocks on its OWN queue until Pi signals
          completion (``agent_end``) or timeout.
    """

    def __init__(
        self,
        model: str = "claude-sonnet-4-5",
        workspace_dir: Optional[Path] = None,
        pi_command: str = "npx",
        timeout: int = 300,
        thinking_level: str = "medium",
        api_key: Optional[str] = None,
        on_event: Optional[Any] = None,
        # ── Embedded mode (OpenClaw pattern) ──
        use_embedded: bool = False,
        backend_url: str = "http://localhost:8765",
        agent_id: Optional[str] = None,
        session_id: Optional[str] = None,
        skill_catalog: Optional[List[Dict[str, str]]] = None,
        enabled_tools: Optional[List[str]] = None,
        system_prompt: Optional[str] = None,
        keep_builtin_tools: bool = False,
        agent_mode: str = "bridge",
        append_system_prompt: Optional[str] = None,
        # ── Session persistence (OpenClaw-aligned) ──
        # Tells the embedded pi-runner whether to persist the session as
        # JSONL on disk and resume across spawns. Default is "inmemory" to
        # preserve existing behaviour; switch to "continue_recent" for
        # multi-turn continuity.
        session_dir: Optional[Path] = None,
        session_mode: str = "inmemory",
    ):
        # Pi expects provider-prefixed model names (e.g. "anthropic/claude-sonnet-4-5")
        if "/" not in model:
            model = f"anthropic/{model}"
        self.model = model
        self.workspace_dir = workspace_dir or Path(".")
        self.pi_command = pi_command
        self.timeout = timeout
        self.thinking_level = thinking_level
        self.api_key = api_key
        self.session_dir = session_dir
        self.session_mode = session_mode
        # Real-time event callback: called for each Pi JSONL event as it arrives.
        # Signature: on_event(event_type: str, event: dict) -> None
        self.on_event = on_event

        # ── Embedded mode config (OpenClaw pattern) ──
        self.use_embedded = use_embedded
        self.backend_url = backend_url
        self.agent_id = agent_id or ""
        self.session_id = session_id or ""
        self.skill_catalog = skill_catalog or []
        self.enabled_tools = enabled_tools
        self.system_prompt = system_prompt
        self.keep_builtin_tools = keep_builtin_tools
        self.agent_mode = agent_mode
        self.append_system_prompt = append_system_prompt

        self._process: Optional[subprocess.Popen] = None
        self._write_lock = threading.Lock()
        # _prompt_lock is kept as a SAFETY NET for stdin write serialisation.
        # With per-prompt queue routing it is no longer the primary
        # concurrency mechanism — acquire is non-blocking first, falling
        # back to a blocking wait only when true contention is detected.
        self._prompt_lock = threading.Lock()
        self._response_queues: Dict[str, queue.Queue] = {}
        # ── Per-prompt event routing state ──
        # Tracks which prompt queue should receive stdout events.
        # Set when a prompt starts, cleared on agent_end.
        self._active_prompt_key: Optional[str] = None
        self._active_prompt_key_lock = threading.Lock()  # protects _active_prompt_key
        self._prompt_counter = 0
        self._reader_thread: Optional[threading.Thread] = None
        self._stderr_thread: Optional[threading.Thread] = None
        self._started = False
        self._stopping = False

    # ── Lifecycle ──────────────────────────────────────────────────

    def start(self) -> None:
        """Spawn the Pi subprocess (RPC or embedded pi-runner)."""
        if self._started and self.is_alive():
            return

        cmd = self._build_command()
        mode_label = "embedded pi-runner" if self.use_embedded else "RPC"
        logger.info("Starting Pi %s subprocess: %s", mode_label, " ".join(cmd))

        try:
            # Build environment — ensure API key is available to Pi
            env = {**os.environ}
            api_key = self.api_key or self._resolve_api_key()
            if api_key:
                env["ANTHROPIC_API_KEY"] = api_key
            # Do NOT use shell=True on Windows — it spawns a cmd.exe wrapper
            # that owns node.exe as a child. Killing cmd.exe leaves node.exe
            # orphaned and leaks ~50MB per Pi turn. subprocess.Popen with
            # shell=False launches node.exe/pi.cmd directly via PATH lookup,
            # so self._process.kill() terminates the real runtime.
            self._process = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(self.workspace_dir),
                shell=False,
                # Ensure line-buffered text mode with UTF-8 encoding
                # (Windows defaults to charmap/cp1252 which can't decode
                # Pi's UTF-8 output — e.g. emoji, Unicode symbols)
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
            )
        except FileNotFoundError:
            raise RuntimeError(
                "Pi is not installed. Install it with:\n"
                "  npm install -g @mariozechner/pi-coding-agent\n"
                "Or ensure 'npx' is on your PATH."
            )

        self._started = True
        self._stopping = False

        # In embedded mode, send config as first JSONL line
        if self.use_embedded:
            config_payload = {
                "model": self.model,
                "thinkingLevel": self.thinking_level,
                "apiKey": self.api_key or self._resolve_api_key(),
                "backendUrl": self.backend_url,
                "agentId": self.agent_id,
                "sessionId": self.session_id,
                "skillCatalog": self.skill_catalog,
                "enabledTools": self.enabled_tools,
                "keepBuiltinTools": self.keep_builtin_tools,
                "systemPrompt": self.system_prompt,
                "workspaceDir": str(self.workspace_dir),
                "agentMode": self.agent_mode,
                "appendSystemPrompt": self.append_system_prompt,
                # OpenClaw-aligned session persistence. pi-runner branches
                # on sessionMode and uses sessionDir as the JSONL store.
                "sessionDir": str(self.session_dir) if self.session_dir else None,
                "sessionMode": self.session_mode,
            }
            config_line = json.dumps(config_payload, separators=(",", ":")) + "\n"
            try:
                self._process.stdin.write(config_line)
                self._process.stdin.flush()
                logger.info("Sent embedded config to pi-runner (agent=%s, %d skills, %d tools)",
                            self.agent_id,
                            len(self.skill_catalog),
                            len(self.enabled_tools) if self.enabled_tools else 0)
            except Exception as e:
                logger.error("Failed to send config to pi-runner: %s", e)
                raise RuntimeError(f"pi-runner config send failed: {e}")

        # Start reader threads
        self._reader_thread = threading.Thread(
            target=self._stdout_reader,
            daemon=True,
            name="pi-stdout-reader",
        )
        self._reader_thread.start()

        self._stderr_thread = threading.Thread(
            target=self._stderr_reader,
            daemon=True,
            name="pi-stderr-reader",
        )
        self._stderr_thread.start()

        logger.info("Pi subprocess started (PID=%s, mode=%s, shell=%s)",
                     self._process.pid, mode_label, IS_WINDOWS)

    def stop(self) -> None:
        """Kill the Pi subprocess and clean up threads."""
        if not self._started:
            return

        self._stopping = True
        logger.info("Stopping Pi RPC subprocess...")

        if self._process:
            try:
                # Close stdin to signal EOF
                if self._process.stdin and not self._process.stdin.closed:
                    self._process.stdin.close()
            except Exception:
                pass

            try:
                self._process.terminate()
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout=3)
            except Exception as e:
                logger.warning("Error stopping Pi: %s", e)

        # Join threads
        for thread in (self._reader_thread, self._stderr_thread):
            if thread and thread.is_alive():
                thread.join(timeout=3)

        # Unblock any waiting callers
        for q in self._response_queues.values():
            try:
                q.put_nowait({"type": "error", "error": "Pi session stopped"})
            except queue.Full:
                pass

        self._response_queues.clear()
        with self._active_prompt_key_lock:
            self._active_prompt_key = None
        self._prompt_counter = 0
        self._started = False
        self._process = None
        logger.info("Pi RPC subprocess stopped")

    def is_alive(self) -> bool:
        """Check if the Pi subprocess is still running."""
        return (
            self._process is not None
            and self._process.poll() is None
        )

    # ── Command Interface ─────────────────────────────────────────

    def send_prompt(self, text: str, extra_system_prompt: str = "") -> PiPromptResult:
        """Send a coding task to Pi and wait for completion.

        This is the main interface.  Blocks until Pi finishes the task
        or the timeout is reached.

        Per-prompt queue routing means each call waits on its OWN queue,
        so concurrent calls don't steal each other's events.  The
        ``_prompt_lock`` is kept as a safety-net: we first try a
        non-blocking acquire — if it succeeds there's no contention.
        If it fails we log and fall back to a blocking wait (Pi processes
        prompts sequentially anyway).

        Args:
            text: The coding task description.

        Returns:
            PiPromptResult with output text, modified files, tool calls.
        """
        import time as _time
        _t0 = _time.monotonic()

        # Try non-blocking first — fast path when there's no contention.
        if not self._prompt_lock.acquire(blocking=False):
            logger.info(
                "send_prompt: prompt lock contention detected, waiting "
                "(another prompt is in-flight)..."
            )
            if not self._prompt_lock.acquire(timeout=self.timeout):
                return PiPromptResult(
                    error=f"send_prompt: timed out waiting for prompt lock after {self.timeout}s"
                )
        _lock_wait = _time.monotonic() - _t0
        if _lock_wait > 0.1:
            logger.info(
                "send_prompt: waited %.1fs for prompt lock (another prompt was in-flight)",
                _lock_wait,
            )

        try:
            return self._send_prompt_locked(text, extra_system_prompt, _t0)
        finally:
            self._prompt_lock.release()

    def _send_prompt_locked(
        self,
        text: str,
        extra_system_prompt: str,
        _t0: float,
    ) -> PiPromptResult:
        """Inner implementation of send_prompt, called with _prompt_lock held."""
        import time as _time

        # Lazy start
        if not self._started or not self.is_alive():
            logger.info("send_prompt: lazy-starting Pi subprocess...")
            self.start()
            logger.info("send_prompt: Pi subprocess started in %.1fs", _time.monotonic() - _t0)

        # Per-prompt queue key: each send_prompt() call gets a unique ID
        # based on a monotonic counter.  The _active_prompt_key tells the
        # stdout reader which queue should receive events.
        self._prompt_counter += 1
        prompt_id = f"prompt_{self._prompt_counter}"
        queue_key = prompt_id
        result = PiPromptResult(workspace_dir=self.workspace_dir)

        # Create response queue keyed by unique prompt counter
        response_q: queue.Queue = queue.Queue()
        self._response_queues[queue_key] = response_q

        # Mark this prompt as the active recipient of stdout events.
        with self._active_prompt_key_lock:
            self._active_prompt_key = queue_key
        logger.debug("Active prompt key set to '%s'", queue_key)

        logger.info("send_prompt: sending prompt (%d chars, id=%s) to Pi...", len(text), prompt_id)

        try:
            # Pi RPC protocol: {"type":"prompt","message":"...","promptId":"..."}
            _cmd = {
                "type": "prompt",
                "message": text,
                "promptId": prompt_id,
            }
            if extra_system_prompt:
                _cmd["extraSystemPrompt"] = extra_system_prompt
                logger.info("send_prompt: including extraSystemPrompt (%d chars)", len(extra_system_prompt))
            self._write_command(_cmd)
            logger.info("send_prompt: prompt written to stdin, waiting for events (timeout=%ds)...", self.timeout)

            # Collect events until terminal (agent_end)
            while True:
                try:
                    event = response_q.get(timeout=self.timeout)
                except queue.Empty:
                    elapsed = _time.monotonic() - _t0
                    alive = self.is_alive()
                    logger.error(
                        "send_prompt: TIMEOUT after %.1fs (limit=%ds). "
                        "Process alive=%s, events_received=%d, queues=%d",
                        elapsed, self.timeout, alive,
                        len(result.raw_events),
                        len(self._response_queues),
                    )
                    result.error = f"Pi timed out after {self.timeout}s"
                    # Kill the zombie pi-runner process to stop further bridge calls
                    try:
                        self._write_command({"type": "abort"})
                    except Exception:
                        pass
                    # Give it a moment to clean up, then force kill
                    import time as _time_mod
                    _time_mod.sleep(1)
                    if self.is_alive():
                        logger.warning("Pi process still alive after abort, force killing")
                        try:
                            self._process.kill()
                        except Exception:
                            pass
                    break

                result.raw_events.append(event)
                event_type = event.get("type", "")

                # ── Reader-injected failure (EOF sentinel from _stdout_reader) ──
                # Without this case the sentinel fell through to the Unknown
                # branch and the loop blocked another full timeout period,
                # holding the prompt lock while the process was already dead.
                if event_type == "error":
                    result.error = event.get("error", "Pi subprocess error")
                    logger.error("send_prompt: reader signaled failure: %s", result.error)
                    break

                # ── ACK ──
                if event_type == "response":
                    # Command acknowledgement — check for errors
                    if not event.get("success", True):
                        result.error = event.get("error", "Pi command failed")
                        break
                    continue

                # ── Agent lifecycle ──
                if event_type in ("agent_start", "turn_start"):
                    continue

                # ── Tool execution events (reliable tool tracking) ──
                if event_type == "tool_execution_start":
                    tool_name = event.get("toolName", "unknown")
                    tool_args = event.get("args", {})
                    tc = PiToolCall(
                        tool_name=tool_name,
                        tool_input=tool_args,
                    )
                    result.tool_calls.append(tc)
                    # Track file modifications
                    if tool_name.lower() in ("write", "edit", "edit-diff"):
                        path = (
                            tool_args.get("file_path")
                            or tool_args.get("path")
                            or tool_args.get("file")
                            or ""
                        )
                        if path and path not in result.files_modified:
                            result.files_modified.append(path)
                    continue

                if event_type == "tool_execution_end":
                    tool_call_id = event.get("toolCallId", "")
                    tool_name = event.get("toolName", "")
                    result_data = event.get("result", {})
                    # Extract output text
                    output = ""
                    if isinstance(result_data, dict):
                        content = result_data.get("content", [])
                        if isinstance(content, list):
                            parts = []
                            for item in content:
                                if isinstance(item, dict) and item.get("type") == "text":
                                    parts.append(item.get("text", ""))
                                elif isinstance(item, str):
                                    parts.append(item)
                            output = "\n".join(parts)
                        elif isinstance(content, str):
                            output = content
                    elif isinstance(result_data, str):
                        output = result_data
                    # Attach to matching tool call
                    for tc in reversed(result.tool_calls):
                        if tc.tool_name == tool_name and not tc.tool_output:
                            tc.tool_output = str(output)[:5000]
                            break
                    continue

                # ── Message events ──
                if event_type == "message_start":
                    msg = event.get("message", {})
                    if msg.get("role") == "assistant":
                        # Check for error in message
                        err = msg.get("errorMessage")
                        if err:
                            logger.warning("Pi message_start errorMessage: %s", str(err)[:200])
                            result.error = str(err)
                    continue

                if event_type == "message_end":
                    msg = event.get("message", {})
                    if msg.get("role") == "assistant":
                        # Extract text content from assistant message
                        for block in msg.get("content", []):
                            if block.get("type") == "text":
                                text = block.get("text", "")
                                if text:
                                    if result.output_text:
                                        result.output_text += "\n\n"
                                    result.output_text += text
                            elif block.get("type") == "toolCall":
                                tc = PiToolCall(
                                    tool_name=block.get("name", "unknown"),
                                    tool_input=block.get("arguments", block.get("input", {})),
                                )
                                result.tool_calls.append(tc)
                                # Track file modifications
                                tname = tc.tool_name.lower()
                                if tname in ("write", "edit", "edit-diff"):
                                    path = (
                                        tc.tool_input.get("file_path")
                                        or tc.tool_input.get("path")
                                        or tc.tool_input.get("file")
                                        or ""
                                    )
                                    if path and path not in result.files_modified:
                                        result.files_modified.append(path)
                        # Check for errors
                        err = msg.get("errorMessage")
                        if err:
                            logger.warning("Pi message_end errorMessage: %s", str(err)[:200])
                            result.error = str(err)
                    continue

                # ── Turn end (may contain tool results) ──
                if event_type == "turn_end":
                    msg = event.get("message", {})
                    # Extract tool results from turn_end
                    for tr in event.get("toolResults", []):
                        tool_name = tr.get("toolName", tr.get("name", ""))
                        output = tr.get("output", tr.get("content", ""))
                        # Attach to matching tool call
                        for tc in reversed(result.tool_calls):
                            if tc.tool_name == tool_name and not tc.tool_output:
                                tc.tool_output = str(output)[:5000]
                                break
                    # Check for errors
                    err = msg.get("errorMessage")
                    if err:
                        logger.warning("Pi turn_end errorMessage: %s", str(err)[:200])
                        result.error = str(err)
                    continue

                # ── Extension UI requests (tool approval dialogs) ──
                if event_type == "extension_ui_request":
                    ui_id = event.get("id", "")
                    ui_method = event.get("method", "")
                    if ui_method == "confirm":
                        # Auto-approve: respond with confirmed=true
                        # For sub-agents this is mandatory (no WebSocket for user dialog).
                        # For parent agents, we also auto-approve since our security
                        # model trusts the tool set configured for each agent.
                        logger.info(
                            "Pi approval request auto-approved: id=%s title=%s",
                            ui_id, event.get("title", "")[:80],
                        )
                        self._write_command({
                            "type": "extension_ui_response",
                            "id": ui_id,
                            "confirmed": True,
                        })
                    elif ui_method == "select":
                        # Auto-select first option
                        options = event.get("options", [])
                        self._write_command({
                            "type": "extension_ui_response",
                            "id": ui_id,
                            "value": options[0] if options else "",
                        })
                    elif ui_method == "input":
                        # Cannot auto-fill input — send empty
                        self._write_command({
                            "type": "extension_ui_response",
                            "id": ui_id,
                            "value": "",
                        })
                    elif ui_method in ("notify", "setStatus", "setWidget", "setTitle"):
                        # Informational — no response needed
                        logger.debug("Pi UI %s: %s", ui_method, event.get("message", event.get("title", ""))[:80])
                    else:
                        logger.warning("Pi unknown UI method: %s", ui_method)
                    continue

                # ── Terminal event ──
                if event_type == "agent_end":
                    # Extract final messages if we haven't already
                    for msg in event.get("messages", []):
                        if msg.get("role") == "assistant" and not result.output_text:
                            for block in msg.get("content", []):
                                if block.get("type") == "text":
                                    result.output_text += block.get("text", "")
                    break

                # ── Unknown ──
                logger.debug("Pi event: %s", event_type)

        except Exception as e:
            result.error = f"Pi communication error: {e}"

        finally:
            # Clear active prompt key so the reader stops routing to this queue
            with self._active_prompt_key_lock:
                if self._active_prompt_key == queue_key:
                    self._active_prompt_key = None
                    logger.debug("Active prompt key cleared (was '%s')", queue_key)
            self._response_queues.pop(queue_key, None)

        return result

    def send_command(self, command: str, **params: Any) -> Dict[str, Any]:
        """Send an arbitrary RPC command and wait for one response.

        For commands like ``abort``, ``setModel``, etc.
        """
        if not self._started or not self.is_alive():
            self.start()

        queue_key = "__cmd__"
        response_q: queue.Queue = queue.Queue()
        self._response_queues[queue_key] = response_q

        try:
            self._write_command({"type": command, **params})
            event = response_q.get(timeout=30)
            return event
        except queue.Empty:
            return {"type": "error", "error": f"Timeout waiting for {command} response"}
        finally:
            self._response_queues.pop(queue_key, None)

    # ── Internal ──────────────────────────────────────────────────

    def _build_command(self) -> list[str]:
        """Build the subprocess command line.

        Two modes:
          1. **Embedded** (``use_embedded=True``): Spawns ``node pi-runner/dist/main.js``
             Config is sent as first JSONL line (not CLI flags).
          2. **RPC** (legacy): Spawns ``pi --mode rpc`` with CLI flags.

        Resolution order for the Pi binary (RPC mode only):
          1. Explicit ``pi_command`` constructor arg (if not "npx")
          2. ``PI_COMMAND`` env var (e.g. ``pi`` if installed globally)
          3. Globally installed ``pi`` on PATH
          4. Fallback: ``npx @mariozechner/pi-coding-agent``
        """
        import shutil

        # ── Embedded mode: spawn pi-runner (OpenClaw pattern) ──
        if self.use_embedded:
            # Find pi-runner/dist/main.js relative to ii-agent root
            # __file__ = src/ii_agent/tools/pi/pi_session.py
            # parents: [0]=pi, [1]=tools, [2]=ii_agent, [3]=src, [4]=ii-agent root
            ii_agent_root = Path(__file__).resolve().parents[4]
            runner_path = ii_agent_root / "pi-runner" / "dist" / "main.js"

            if not runner_path.exists():
                raise RuntimeError(
                    f"pi-runner not built. Run:\n"
                    f"  cd {ii_agent_root / 'pi-runner'}\n"
                    f"  npm install && npm run build"
                )

            return ["node", str(runner_path)]

        # ── RPC mode (legacy) ──
        env_cmd = os.environ.get("PI_COMMAND")

        if self.pi_command != "npx":
            # Explicit override
            cmd = [self.pi_command]
        elif env_cmd:
            # Environment override
            cmd = env_cmd.split()
        elif shutil.which("pi"):
            # Globally installed `pi` binary (fastest — no npx overhead)
            cmd = ["pi"]
        else:
            # Fallback to npx (downloads on first run, slower)
            cmd = ["npx", "@mariozechner/pi-coding-agent"]

        cmd.extend(["--mode", "rpc", "--model", self.model])

        # Pass thinking level if not default
        if self.thinking_level and self.thinking_level != "off":
            cmd.extend(["--thinking", self.thinking_level])

        # Pass API key explicitly so Pi doesn't need env var inheritance
        api_key = self.api_key or self._resolve_api_key()
        if api_key:
            cmd.extend(["--api-key", api_key])

        return cmd

    def _resolve_api_key(self) -> Optional[str]:
        """Resolve the Anthropic API key from multiple sources.

        Resolution order:
          1. Explicit ``api_key`` constructor arg
          2. ``ANTHROPIC_API_KEY`` environment variable
          3. Read from known .env files (ii-agent, banking_query_system)
          4. ``None`` — let Pi try its own resolution (login, auth.json)
        """
        # 1. Already set
        if self.api_key:
            return self.api_key

        # 2. Environment variable
        key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        if key:
            return key

        # 3. Search .env files in known locations
        search_paths = [
            self.workspace_dir / ".env",
            Path(__file__).resolve().parents[3] / ".env",  # ii-agent root
        ]
        # Also check banking_query_system (sibling directory)
        ii_agent_root = Path(__file__).resolve().parents[3]
        banking_env = ii_agent_root.parent / "banking_query_system" / ".env"
        search_paths.append(banking_env)

        for env_path in search_paths:
            try:
                if env_path.exists():
                    for line in env_path.read_text(encoding="utf-8").splitlines():
                        line = line.strip()
                        if line.startswith("ANTHROPIC_API_KEY=") and not line.startswith("#"):
                            val = line.split("=", 1)[1].strip().strip('"').strip("'")
                            if val:
                                logger.info("Resolved ANTHROPIC_API_KEY from %s", env_path)
                                return val
            except Exception:
                pass

        return None

    def _write_command(self, cmd: Dict[str, Any]) -> None:
        """Write a JSON command line to Pi's stdin (thread-safe)."""
        if not self._process or not self._process.stdin:
            raise RuntimeError("Pi process not started or stdin closed")

        line = json.dumps(cmd, separators=(",", ":")) + "\n"

        with self._write_lock:
            try:
                self._process.stdin.write(line)
                self._process.stdin.flush()
            except (BrokenPipeError, OSError) as e:
                raise RuntimeError(f"Pi stdin write failed: {e}")

    def _stdout_reader(self) -> None:
        """Background thread: read JSONL from Pi's stdout, route to per-prompt queues.

        Event routing priority:
          1. If the event carries a ``promptId`` that matches a registered
             queue key, deliver directly to that queue.
          2. Otherwise deliver to the *active* prompt's queue (set by
             ``_active_prompt_key`` — lifecycle-based routing).
          3. Fallback: broadcast to all queues (backward compat for
             ``send_command`` / ``__cmd__`` and legacy RPC mode).

        IMPORTANT: Uses readline() instead of ``for line in file`` to avoid
        Python's read-ahead buffering which can delay line delivery on pipes.
        """
        assert self._process and self._process.stdout

        logger.warning("Pi stdout reader thread started (PID=%s)", self._process.pid if self._process else "?")
        line_count = 0

        try:
            while not self._stopping:
                line = self._process.stdout.readline()
                if not line:
                    # EOF — process exited
                    logger.warning("Pi stdout EOF after %d lines", line_count)
                    break

                line = line.strip()
                if not line:
                    continue

                line_count += 1

                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    logger.warning("Pi non-JSON stdout: %s", line[:200])
                    continue

                event_type = event.get("type", "unknown")
                # Log first 5 events and key events at WARNING level (always visible)
                if line_count <= 5 or event_type in ("error", "response", "agent_start", "agent_end"):
                    logger.warning("Pi event [%d]: %s — %s", line_count, event_type, json.dumps(event)[:300])
                else:
                    logger.info("Pi event [%d]: %s", line_count, event_type)

                # Real-time callback (for streaming to frontend)
                if self.on_event:
                    try:
                        self.on_event(event_type, event)
                    except Exception as cb_err:
                        logger.warning("Pi on_event callback error: %s", cb_err)

                # ── Event routing: per-prompt queues ──
                # 1. If pi-runner tagged the event with a promptId that
                #    matches a known queue, route directly (highest priority).
                # 2. Otherwise use the _active_prompt_key (lifecycle-based
                #    routing — the prompt that is currently "in flight").
                # 3. Fallback: broadcast to all queues (backward compat).
                _evt_prompt_id = event.get("promptId")
                _routed = False

                if _evt_prompt_id and _evt_prompt_id in self._response_queues:
                    # Targeted: route to the specific queue for this prompt
                    try:
                        self._response_queues[_evt_prompt_id].put_nowait(event)
                        _routed = True
                        logger.debug("Event routed to prompt queue '%s'", _evt_prompt_id)
                    except queue.Full:
                        pass

                if not _routed:
                    # Try lifecycle-based active prompt key
                    with self._active_prompt_key_lock:
                        _active_key = self._active_prompt_key

                    if _active_key and _active_key in self._response_queues:
                        try:
                            self._response_queues[_active_key].put_nowait(event)
                            _routed = True
                            logger.debug("Event routed to prompt queue '%s'", _active_key)
                        except queue.Full:
                            pass

                if not _routed:
                    # Fallback: broadcast to all queues (backward compat / __cmd__ queues)
                    active_queues = list(self._response_queues.values())
                    if active_queues:
                        logger.debug(
                            "Event routed to prompt queue '%s' (broadcast fallback, %d queues)",
                            "all", len(active_queues),
                        )
                    for q in active_queues:
                        try:
                            q.put_nowait(event)
                        except queue.Full:
                            pass

        except Exception as e:
            if not self._stopping:
                logger.error("Pi stdout reader error: %s", e)

        # Signal EOF to all waiting callers
        if not self._stopping:
            logger.warning("Pi stdout reader: process exited, signaling waiters")
            for q in self._response_queues.values():
                try:
                    q.put_nowait({
                        "type": "error",
                        "error": "Pi subprocess exited unexpectedly",
                    })
                except queue.Full:
                    pass

    def _stderr_reader(self) -> None:
        """Background thread: read Pi's stderr and forward to Python logger.

        Uses WARNING level so lines always appear in console output
        (INFO was being filtered by Python's default logging threshold).
        """
        assert self._process and self._process.stderr

        try:
            while not self._stopping:
                line = self._process.stderr.readline()
                if not line:
                    break
                line = line.strip()
                if line:
                    logger.warning("Pi stderr: %s", line[:1000])
        except Exception:
            pass

        # Log exit code when the process terminates
        if self._process:
            rc = self._process.poll()
            if rc is not None:
                logger.warning("Pi process exited with code %s", rc)

    def __del__(self) -> None:
        """Best-effort cleanup on garbage collection."""
        try:
            self.stop()
        except Exception:
            pass
