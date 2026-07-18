"""SpawnSubagentTool — ASYNC sub-agent spawning (OpenClaw auto-announce model).

OpenClaw equivalent: sessions-spawn-tool.ts + subagent-spawn.ts + subagent-announce.ts

Architecture (async, matching OpenClaw exactly):
    Parent LLM calls spawn_subagent(task="...")
        -> SpawnSubagentTool.run_impl() validates, registers, and returns IMMEDIATELY
           with {"status": "accepted", "run_id": "..."}
        -> Child AnthropicFC runs in a BACKGROUND THREAD
        -> Child events forwarded to parent's message_queue (frontend visibility)
        -> On completion, result pushed to parent's _pending_injections queue
        -> Parent's turn loop drains the injection as a synthetic user message
        -> Parent LLM sees the completion and can synthesize/use the result

This matches OpenClaw's auto-announce pattern where child completion is
delivered as a "user message" to the parent session, NOT as a blocking
tool result.

The child agent shares the parent's:
    - LLM client (same API key, connection pool)
    - Workspace (same filesystem)
    - Tool set (fresh instances to avoid shared mutable state)

But gets its own:
    - MessageHistory (isolated context)
    - ContextManager (isolated token budget)
    - Message queue (wrapped to forward events to parent)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import queue as thread_queue
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, List, Optional

from src.ii_agent.core.event import EventType, RealtimeEvent
from src.ii_agent.llm.base import LLMClient
from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput
from src.ii_agent.utils.workspace_manager import WorkspaceManager

from .registry import SubagentRegistry
from .types import (
    SubagentRun,
    SubagentStatus,
    MAX_SPAWN_DEPTH,
    MAX_CHILDREN_PER_PARENT,
)

logger = logging.getLogger(__name__)


class _SubagentEventQueue:
    """Wrapper queue that forwards child events to parent with metadata.

    OpenClaw equivalent: the announce-dispatch system, but simplified
    for in-process communication.  Every event the child emits is
    immediately forwarded to the parent's message_queue with
    ``subagent_id`` and ``subagent_task`` metadata added.
    """

    # Event types that are always forwarded (spawn/completion lifecycle)
    _LIFECYCLE_TYPES = frozenset({EventType.SUBAGENT_SPAWNED, EventType.SUBAGENT_COMPLETED})

    # Event types forwarded only when stream_to_parent is True
    _STREAMING_TYPES = frozenset({
        EventType.AGENT_THINKING,
        EventType.TOOL_CALL,
        EventType.TOOL_RESULT,
        EventType.AGENT_RESPONSE,
    })

    def __init__(
        self,
        parent_queue: asyncio.Queue,
        run_id: str,
        task_preview: str,
        stream_to_parent: bool = False,
    ) -> None:
        self._parent = parent_queue
        self._run_id = run_id
        self._task = task_preview[:100]
        self._stream_to_parent = stream_to_parent

    def put_nowait(self, event: RealtimeEvent) -> None:
        """Forward event to parent queue with subagent metadata.

        If stream_to_parent is False (default), only lifecycle events
        (SUBAGENT_SPAWNED, SUBAGENT_COMPLETED) are forwarded.
        If stream_to_parent is True, intermediate events (thinking,
        tool calls, responses) are also forwarded in real-time.
        """
        # Filter: always forward lifecycle events; stream others only if opted in
        if not self._stream_to_parent and event.type not in self._LIFECYCLE_TYPES:
            if event.type in self._STREAMING_TYPES:
                return  # Skip intermediate events when not streaming

        wrapped = RealtimeEvent(
            type=event.type,
            content={
                "subagent_id": self._run_id,
                "subagent_task": self._task,
                **event.content,
            },
        )
        try:
            self._parent.put_nowait(wrapped)
        except Exception:
            pass  # Non-critical — don't break child execution

    # asyncio.Queue interface stubs (AnthropicFC only uses put_nowait)
    async def get(self) -> Any:
        raise NotImplementedError("Child queue is write-only")

    def get_nowait(self) -> Any:
        raise NotImplementedError("Child queue is write-only")

    def task_done(self) -> None:
        pass

    def empty(self) -> bool:
        return True


class SubagentHooks:
    """Optional hooks for subagent lifecycle events.

    Override methods in a subclass to add custom behaviour around
    sub-agent spawning and completion (e.g. context engine integration).
    """

    def on_prepare_spawn(
        self,
        parent_session_id: str,
        child_session_id: str,
        task: str,
    ) -> Optional[Callable]:
        """Called before spawn. Return a rollback callable, or None."""
        return None

    def on_subagent_ended(
        self,
        child_session_id: str,
        reason: str,
        result: Optional[str] = None,
    ) -> None:
        """Called after subagent completes/fails/cancelled."""
        pass


class SpawnSubagentTool(LLMTool):
    """Spawn an isolated sub-agent to work on a delegated task (ASYNC).

    OpenClaw equivalent: sessions_spawn tool + auto-announce

    The sub-agent is a fresh AnthropicFC instance that runs in a BACKGROUND
    THREAD.  This tool returns immediately with a "spawned" acknowledgment.
    When the child completes, its result is injected as a synthetic user
    message into the parent's conversation via _pending_injections.

    The parent LLM can continue working on other tasks while children run.
    It will see child completions as injected messages on its next turn.

    Use this for tasks that benefit from decomposition: research one topic
    while the parent continues with another, generate code in isolation,
    or run multi-step analysis without polluting the parent's context.
    """

    name = "spawn_subagent"

    description = (
        "Spawn an isolated sub-agent to handle a delegated task ASYNCHRONOUSLY. "
        "The sub-agent runs in the background with its own tools and context. "
        "This tool returns immediately with a run_id — you can continue working "
        "on other tasks. When the sub-agent finishes, its result will be "
        "automatically delivered to you as a message. "
        "Use manage_subagents to check status or cancel. "
        "Use this for tasks that benefit from parallel decomposition."
    )

    input_schema = {
        "type": "object",
        "properties": {
            "task": {
                "type": "string",
                "description": (
                    "Clear, detailed task instruction for the sub-agent. "
                    "Include all context it needs — it cannot see your "
                    "conversation history."
                ),
            },
            "label": {
                "type": "string",
                "description": "Optional short label for this sub-agent (e.g. 'researcher', 'coder')",
            },
            "max_turns": {
                "type": "integer",
                "description": "Maximum turns for the sub-agent (default: 10, max: 25)",
            },
            "system_prompt_addendum": {
                "type": "string",
                "description": "Optional extra context appended to the sub-agent's system prompt",
            },
            "run_timeout_seconds": {
                "type": "number",
                "description": "Maximum run time in seconds before auto-abort (default: 300, max: 3600). 0 = no timeout.",
            },
            "cleanup_policy": {
                "type": "string",
                "enum": ["delete", "keep"],
                "description": (
                    "'delete' removes sub-agent state after result is delivered (default). "
                    "'keep' preserves for later inspection via manage_subagents."
                ),
            },
            "mode": {
                "type": "string",
                "enum": ["run", "session"],
                "default": "run",
                "description": (
                    "run=one-shot (complete task and exit), "
                    "session=persistent (stays alive for follow-up messages via sessions_send)"
                ),
            },
            "streamTo": {
                "type": "string",
                "enum": ["none", "parent"],
                "default": "none",
                "description": (
                    "none=only final result delivered, "
                    "parent=stream all events (thinking, tool calls, responses) to parent in real-time"
                ),
            },
        },
        "required": ["task"],
    }

    def __init__(
        self,
        registry: SubagentRegistry,
        parent_session_id: str,
        parent_client: LLMClient,
        parent_tools_factory: Callable[[], List[LLMTool]],
        workspace_manager: WorkspaceManager,
        message_queue: asyncio.Queue,
        logger_inst: logging.Logger,
        parent_depth: int = 0,
        system_prompt_provider: Optional[Callable[[], str]] = None,
        parent_agent_ref: Optional[Any] = None,
    ) -> None:
        self.registry = registry
        self.parent_session_id = parent_session_id
        self.parent_client = parent_client
        self.parent_tools_factory = parent_tools_factory
        self.workspace_manager = workspace_manager
        self._message_queue = message_queue
        self._logger = logger_inst
        self.parent_depth = parent_depth
        self._system_prompt_provider = system_prompt_provider
        self._parent_agent_ref = parent_agent_ref  # For runtime-type detection

        # ── Gap #9: Optional lifecycle hooks (context engine integration) ──
        self._hooks: Optional[SubagentHooks] = None

        # ── DB persistence (set externally by wire_agent_tools / headless_factory) ──
        self._agent_manager = None  # Set externally for DB persistence

        # ── Completion injection queue (OpenClaw auto-announce) ────────
        # This queue is wired to the parent AnthropicFC's _pending_injections
        # after agent construction.  Background threads push completions here,
        # and the parent's turn loop drains them as synthetic user messages.
        self.completion_queue: thread_queue.Queue = thread_queue.Queue()

    def get_tool_start_message(self, tool_input: dict) -> str:
        task = tool_input.get("task", "")
        label = tool_input.get("label", "")
        preview = task[:80] + "..." if len(task) > 80 else task
        prefix = f"[{label}] " if label else ""
        return f"Spawning sub-agent: {prefix}{preview}"

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        """Spawn a child agent in a background thread (ASYNC — returns immediately).

        OpenClaw equivalent: sessions_spawn returns "accepted" immediately,
        then auto-announce delivers the result as a user message later.
        """
        task = tool_input["task"]
        label = tool_input.get("label")
        max_turns = min(tool_input.get("max_turns", 10), 25)
        addendum = tool_input.get("system_prompt_addendum", "")
        cleanup = tool_input.get("cleanup_policy", "delete")
        run_timeout = min(tool_input.get("run_timeout_seconds", 300), 3600)
        mode = tool_input.get("mode", "run")
        if mode not in ("run", "session"):
            mode = "run"
        stream_to = tool_input.get("streamTo", "none")
        if stream_to not in ("none", "parent"):
            stream_to = "none"

        run_id = str(uuid.uuid4())
        child_depth = self.parent_depth + 1

        # ── Validation (matching OpenClaw's gates) ────────────────
        if child_depth > MAX_SPAWN_DEPTH:
            return ToolImplOutput(
                tool_output=f"Cannot spawn sub-agent: maximum depth ({MAX_SPAWN_DEPTH}) exceeded.",
                tool_result_message="Spawn rejected — depth limit",
            )

        active = self.registry.get_active_count(self.parent_session_id)
        if active >= MAX_CHILDREN_PER_PARENT:
            return ToolImplOutput(
                tool_output=(
                    f"Cannot spawn sub-agent: maximum concurrent children "
                    f"({MAX_CHILDREN_PER_PARENT}) reached. Wait for existing "
                    f"sub-agents to complete or cancel them."
                ),
                tool_result_message="Spawn rejected — child limit",
            )

        # ── Register the run ─────────────────────────────────────
        run = SubagentRun(
            id=run_id,
            parent_session_id=self.parent_session_id,
            task=task,
            status=SubagentStatus.PENDING,
            depth=child_depth,
            label=label,
            cleanup_policy=cleanup,
            run_timeout_seconds=run_timeout,
            mode=mode,
            stream_to=stream_to,
        )
        self.registry.register(run)

        # ── Persist to DB ───────────────────────────────────────
        if self._agent_manager:
            try:
                self._agent_manager.create_subagent_run(
                    run_id=run_id,
                    parent_session_id=str(self.parent_session_id),
                    task=task,
                    label=label,
                    mode=mode,
                    spawn_depth=child_depth,
                    cleanup_policy=cleanup,
                    agent_name=getattr(self, '_agent_name', None),
                    run_timeout_seconds=run_timeout,
                    metadata={"stream_to": stream_to} if stream_to != "none" else None,
                )
            except Exception as e:
                logger.warning("Failed to persist subagent run to DB: %s", e)

        # ── Gap #9: Fire on_prepare_spawn hook ──────────────────
        rollback = None
        if self._hooks:
            try:
                rollback = self._hooks.on_prepare_spawn(
                    parent_session_id=self.parent_session_id,
                    child_session_id=run_id,
                    task=task,
                )
            except Exception as e:
                self._logger.warning("on_prepare_spawn hook failed: %s", e)

        # ── Emit SUBAGENT_SPAWNED event ──────────────────────────
        self._emit_event(EventType.SUBAGENT_SPAWNED, {
            "subagent_id": run_id,
            "subagent_task": task[:200],
            "subagent_label": label or "",
            "depth": child_depth,
        })

        # ── Launch child in background thread (OpenClaw async spawn) ──
        child_thread = threading.Thread(
            target=self._run_child_background,
            args=(run_id, run, task, label, max_turns, addendum, cleanup, run_timeout, mode, rollback, stream_to),
            name=f"subagent-{run_id[:8]}",
            daemon=True,
        )
        child_thread.start()

        self._logger.info(
            "Sub-agent %s spawned async: depth=%d, label=%s, task=%s",
            run_id[:8], child_depth, label or "(none)", task[:100],
        )

        # ── Return immediately (OpenClaw "accepted" pattern) ──────
        mode_note = (
            "The sub-agent will stay alive for follow-up messages via sessions_send."
            if mode == "session"
            else "Its result will be automatically delivered to you when it completes."
        )
        accepted_msg = (
            f"Sub-agent spawned successfully.\n"
            f"  run_id: {run_id}\n"
            f"  label: {label or '(none)'}\n"
            f"  depth: {child_depth}\n"
            f"  max_turns: {max_turns}\n"
            f"  mode: {mode}\n"
            f"  streamTo: {stream_to}\n"
            f"  run_timeout: {run_timeout}s\n\n"
            f"The sub-agent is now running in the background. "
            f"{mode_note} "
            f"You can continue working on other tasks in the meantime. "
            f"Use manage_subagents(action='list') to check status."
        )
        return ToolImplOutput(
            tool_output=accepted_msg,
            tool_result_message=f"Sub-agent {run_id[:8]} spawned (async)",
            auxiliary_data={
                "subagent_id": run_id,
                "subagent_label": label,
                "subagent_depth": child_depth,
                "async": True,
            },
        )

    # ── Background child execution (runs in a daemon thread) ──────

    def _run_child_background(
        self,
        run_id: str,
        run: SubagentRun,
        task: str,
        label: Optional[str],
        max_turns: int,
        addendum: str,
        cleanup: str,
        run_timeout: float = 300,
        mode: str = "run",
        rollback: Optional[Callable] = None,
        stream_to: str = "none",
    ) -> None:
        """Run a child agent to completion in a background thread.

        On completion (success or failure), pushes the result to
        self.completion_queue for the parent's turn loop to pick up
        via _drain_pending_injections (OpenClaw auto-announce pattern).

        If mode="session", the child stays alive after the initial task
        and processes follow-up messages from _pending_injections until
        idle timeout (5 min).
        """
        child_depth = self.parent_depth + 1
        success = False
        result_text: Optional[str] = None

        # ── Build child agent ────────────────────────────────────
        try:
            child_agent = self._create_child_agent(
                run_id=run_id,
                task=task,
                label=label,
                max_turns=max_turns,
                addendum=addendum,
                stream_to=stream_to,
            )
            run._agent_ref = child_agent

            # Feature #11: Spawn tree tracking — set metadata on child
            child_agent.spawned_by = self.parent_session_id
            child_agent.spawn_label = label
        except Exception as e:
            error_msg = f"Failed to create sub-agent: {e}"
            self._logger.error(error_msg)
            self.registry.update_status(
                run_id, SubagentStatus.FAILED, error=error_msg,
            )
            self._push_completion(run_id, label, "failed", error=error_msg)
            # Gap #9: rollback on spawn failure
            if rollback:
                try:
                    rollback()
                except Exception:
                    self._logger.warning("Rollback callable failed for %s", run_id[:8])
            return

        # ── Run timeout safety valve ─────────────────────────────
        timer = None
        if run_timeout > 0:
            def _timeout_handler():
                self._logger.warning("Sub-agent %s timed out after %ds", run_id[:8], run_timeout)
                self.registry.update_status(run_id, SubagentStatus.FAILED, error=f"Timed out after {run_timeout}s")
                if run._agent_ref and hasattr(run._agent_ref, 'interrupted'):
                    run._agent_ref.interrupted = True
            timer = threading.Timer(run_timeout, _timeout_handler)
            timer.daemon = True
            timer.start()

        # ── Run child to completion ──────────────────────────────
        self.registry.update_status(run_id, SubagentStatus.RUNNING)
        self._logger.info(
            "Sub-agent %s running: depth=%d, mode=%s, task=%s",
            run_id[:8], child_depth, mode, task[:100],
        )

        start_time = time.time()
        error_msg = None
        try:
            result_text = child_agent.run_agent(task)
            success = True
        except Exception as e:
            error_msg = f"Sub-agent execution error: {e}"
            self._logger.error(error_msg)
            self.registry.update_status(
                run_id, SubagentStatus.FAILED, error=error_msg,
            )
            self._push_completion(run_id, label, "failed", error=error_msg)
            return
        finally:
            if timer:
                timer.cancel()
            # ── Gap #9: Fire on_subagent_ended hook ──────────────
            if self._hooks:
                try:
                    self._hooks.on_subagent_ended(
                        child_session_id=run_id,
                        reason="completed" if success else "failed",
                        result=result_text,
                    )
                except Exception as e:
                    self._logger.warning("on_subagent_ended hook failed: %s", e)
            # ── Update DB record (both success and failure paths) ──
            if self._agent_manager:
                try:
                    from datetime import datetime
                    final_status = "completed" if success else "failed"
                    self._agent_manager.update_subagent_run(
                        run_id=run_id,
                        status=final_status,
                        result_summary=result_text[:50000] if result_text else None,
                        error_message=error_msg,
                        completed_at=datetime.utcnow(),
                        duration_ms=int((time.time() - start_time) * 1000),
                    )
                except Exception as e:
                    logger.warning("Failed to update subagent run in DB: %s", e)

        # ── Completion ───────────────────────────────────────────
        # Truncate result if too large (50KB) — warn parent explicitly
        if result_text and len(result_text) > 50_000:
            original_len = len(result_text)
            result_text = result_text[:50_000] + (
                f"\n\n⚠️ WARNING: Output was truncated from {original_len:,} chars to 50,000 chars. "
                f"The result above is INCOMPLETE — {original_len - 50_000:,} chars were discarded. "
                f"Consider breaking the task into smaller subtasks for complete results."
            )
            logger.warning(
                "Subagent %s result truncated: %d → 50000 chars",
                run_id[:8], original_len,
            )

        result_text = result_text or "(no output)"

        self.registry.update_status(
            run_id, SubagentStatus.COMPLETED, result=result_text,
        )

        self._logger.info(
            "Sub-agent %s completed: %d chars output",
            run_id[:8], len(result_text),
        )

        # ── Push to parent's injection queue (auto-announce) ─────
        self._push_completion(run_id, label, "completed", result=result_text)

        # ── Gap #8: Persistent session mode ──────────────────────
        if mode == "session" and hasattr(child_agent, '_pending_injections'):
            self._logger.info(
                "Sub-agent %s entering persistent session mode (idle timeout=300s)",
                run_id[:8],
            )
            while not getattr(child_agent, 'interrupted', False):
                try:
                    injection = child_agent._pending_injections.get(timeout=300)
                    # Process injection as a new turn
                    injection_text = (
                        injection.get("message", str(injection))
                        if isinstance(injection, dict)
                        else str(injection)
                    )
                    try:
                        turn_result = child_agent.run_agent(injection_text)
                        if turn_result:
                            self._push_completion(
                                run_id, label, "session_reply", result=turn_result,
                            )
                    except Exception as e:
                        self._logger.error(
                            "Sub-agent %s session turn error: %s", run_id[:8], e,
                        )
                except thread_queue.Empty:
                    self._logger.info(
                        "Sub-agent %s session idle timeout — exiting", run_id[:8],
                    )
                    break

        # ── Cleanup (deferred — let parent see result first) ─────
        if cleanup == "delete":
            # Don't remove immediately; parent needs to read the result.
            # The registry entry stays until parent drains the injection.
            # The entry will be cleaned up by remove_all_for_parent on disconnect.
            pass

    def _push_completion(
        self,
        run_id: str,
        label: Optional[str],
        status: str,
        result: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        """Push a completion event to the parent's injection queue AND event queue.

        OpenClaw equivalent: auto-announce dispatch to parent session.
        """
        completion = {
            "subagent_id": run_id,
            "subagent_label": label or "",
            "status": status,
            "result": result or "",
            "error": error,
            "provenance": {"kind": "subagent_completion"},
        }

        # Push to parent's _pending_injections (turn loop picks this up)
        try:
            self.completion_queue.put_nowait(completion)
        except Exception as e:
            self._logger.error("Failed to push completion to injection queue: %s", e)

        # Also emit as an event (frontend visibility)
        self._emit_event(EventType.SUBAGENT_COMPLETED, {
            "subagent_id": run_id,
            "status": status,
            "result_preview": (result or "")[:200],
            "error": error,
        })

    # ── Child agent construction ─────────────────────────────────

    def _is_pi_parent(self) -> bool:
        """Check if the parent agent is a PiNativeAgent."""
        if self._parent_agent_ref is None:
            return False
        return type(self._parent_agent_ref).__name__ == "PiNativeAgent"

    def _create_child_agent(
        self,
        run_id: str,
        task: str,
        label: Optional[str],
        max_turns: int,
        addendum: str,
        stream_to: str = "none",
    ) -> Any:
        """Create a child agent matching the parent's runtime type.

        - PiNativeAgent parent → PiNativeAgent child (via pi-runner)
        - AnthropicFC parent   → AnthropicFC child (direct LLM calls)

        Import here to avoid circular imports.
        """
        # Build child system prompt
        parent_prompt = ""
        if self._system_prompt_provider:
            try:
                parent_prompt = self._system_prompt_provider()
            except Exception:
                pass

        child_prompt = self._build_child_system_prompt(
            parent_prompt=parent_prompt,
            task=task,
            label=label,
            addendum=addendum,
            depth=self.parent_depth + 1,
        )

        # Create child's event queue (forwards to parent)
        child_queue = _SubagentEventQueue(
            parent_queue=self._message_queue,
            run_id=run_id,
            task_preview=task,
            stream_to_parent=(stream_to == "parent"),
        )

        if self._is_pi_parent():
            return self._create_pi_child(
                run_id=run_id, child_prompt=child_prompt,
                child_queue=child_queue, max_turns=max_turns,
            )
        else:
            return self._create_anthropic_child(
                run_id=run_id, child_prompt=child_prompt,
                child_queue=child_queue, max_turns=max_turns,
            )

    def _create_pi_child(
        self, run_id: str, child_prompt: str,
        child_queue: _SubagentEventQueue, max_turns: int,
    ) -> Any:
        """Create a PiNativeAgent child with its own PiSession.

        Inherits the parent's model, workspace, and backend_url but gets
        a fresh Pi subprocess with isolated context.
        """
        from src.ii_agent.agents.pi_native_agent import PiNativeAgent
        from src.ii_agent.tools.pi.pi_session import PiSession

        parent = self._parent_agent_ref
        parent_pi = getattr(parent, "pi_session", None)

        # Inherit Pi config from parent, fall back to env vars
        pi_model = getattr(parent_pi, "model", None) or os.environ.get(
            "PI_MODEL", "anthropic/claude-sonnet-4-5"
        )
        pi_thinking = getattr(parent_pi, "thinking_level", None) or os.environ.get(
            "PI_THINKING_LEVEL", "medium"
        )
        pi_timeout = getattr(parent_pi, "timeout", None) or int(
            os.environ.get("PI_TIMEOUT", "300")
        )
        backend_url = getattr(parent_pi, "backend_url", None) or "http://localhost:9001"
        workspace_dir = Path(getattr(self.workspace_manager, "root", "."))

        # Child gets a fresh PiSession (its own subprocess)
        child_session_id = str(uuid.uuid4())
        child_pi_session = PiSession(
            model=pi_model.replace("anthropic/", ""),  # PiSession adds prefix
            workspace_dir=workspace_dir,
            timeout=pi_timeout,
            thinking_level=pi_thinking,
            use_embedded=True,
            backend_url=backend_url,
            agent_id=getattr(parent_pi, "agent_id", "") or "",
            session_id=child_session_id,
            skill_catalog=[],  # Sub-agents don't get skills (focused task)
            system_prompt=child_prompt,
        )

        child = PiNativeAgent(
            system_prompt=child_prompt,
            workspace_manager=self.workspace_manager,
            message_queue=child_queue,
            logger_for_agent_logs=self._logger,
            pi_session=child_pi_session,
            max_turns=max_turns,
        )

        self._logger.info(
            "Sub-agent %s: created PiNativeAgent child (model=%s, thinking=%s)",
            run_id[:8], pi_model, pi_thinking,
        )
        return child

    def _create_anthropic_child(
        self, run_id: str, child_prompt: str,
        child_queue: _SubagentEventQueue, max_turns: int,
    ) -> Any:
        """Create an AnthropicFC child with its own LLM client.

        Clones the parent's client with thinking DISABLED to avoid
        the max_tokens > budget_tokens constraint.
        """
        from src.ii_agent.agents.anthropic_fc import AnthropicFC
        from src.ii_agent.llm.context_manager.llm_summarizing import (
            LLMSummarizingContextManager,
        )
        from src.ii_agent.llm.token_counter import TokenCounter

        # Create fresh tools (isolated from parent's mutable state)
        try:
            child_tools = self.parent_tools_factory()
        except Exception as e:
            self._logger.warning(
                "Sub-agent %s: tools_factory raised %s — falling back to empty toolset",
                run_id[:8], e,
            )
            child_tools = []

        # Clone client with thinking disabled (cheaper/faster children)
        child_client = self.parent_client
        parent_thinking = getattr(self.parent_client, "thinking_tokens", 0) or 0
        if parent_thinking > 0:
            try:
                child_client = type(self.parent_client)(
                    model_name=self.parent_client.model_name,
                    thinking_tokens=0,
                )
                self._logger.info(
                    "Sub-agent %s: cloned client with thinking disabled "
                    "(parent had budget_tokens=%d)",
                    run_id[:8], parent_thinking,
                )
            except Exception as e:
                self._logger.warning(
                    "Sub-agent %s: failed to clone client (%s), "
                    "will use parent client with raised max_tokens",
                    run_id[:8], e,
                )

        # Create child's context manager
        token_counter = TokenCounter()
        child_context_manager = LLMSummarizingContextManager(
            client=child_client,
            token_counter=token_counter,
            logger=self._logger,
            token_budget=100_000,
        )

        # Ensure max_output_tokens > thinking budget (safety net)
        child_max_output = 16_384
        client_thinking = getattr(child_client, "thinking_tokens", 0) or 0
        if client_thinking > 0 and child_max_output <= client_thinking:
            child_max_output = client_thinking + 4096

        child = AnthropicFC(
            system_prompt=child_prompt,
            client=child_client,
            tools=child_tools,
            workspace_manager=self.workspace_manager,
            message_queue=child_queue,
            logger_for_agent_logs=self._logger,
            context_manager=child_context_manager,
            max_output_tokens_per_turn=child_max_output,
            max_turns=max_turns,
            interactive_mode=False,
        )

        self._logger.info(
            "Sub-agent %s: created AnthropicFC child (model=%s)",
            run_id[:8], getattr(self.parent_client, "model_name", "unknown"),
        )
        return child

    def _build_child_system_prompt(
        self,
        parent_prompt: str,
        task: str,
        label: Optional[str],
        addendum: str,
        depth: int,
    ) -> str:
        """Build the sub-agent's system prompt.

        OpenClaw equivalent: buildSubagentSystemPrompt() in subagent-announce.ts
        """
        parts = []

        # Include parent's base prompt (tools, workspace info, etc.)
        if parent_prompt:
            parts.append(parent_prompt)

        # Sub-agent context header
        label_str = f" ({label})" if label else ""
        parts.append(f"""
## Sub-Agent Context

You are a **sub-agent**{label_str} spawned to handle a specific task.
Your spawn depth is {depth} (max: {MAX_SPAWN_DEPTH}).

### Your Role
- Complete the assigned task. That is your entire purpose.
- Your final response will be returned to the parent agent as a tool result.

### Rules
1. **Stay focused** — Do your assigned task, nothing else.
2. **Be thorough** — Your output is all the parent agent will see.
3. **Be concise** — Include key results, not verbose logs.
4. **No user interaction** — You cannot ask the user questions.
5. **Shared workspace** — You share the filesystem with the parent.
   Be careful not to overwrite files the parent is using.
""")

        # Allow further nesting if depth allows
        if depth < MAX_SPAWN_DEPTH:
            parts.append(
                "6. **Sub-agent spawning** — You CAN spawn your own "
                "sub-agents if the task benefits from decomposition.\n"
            )

        if addendum:
            parts.append(f"\n### Additional Context\n{addendum}")

        return "\n".join(parts)

    def _emit_event(self, event_type: EventType, content: dict) -> None:
        """Emit a RealtimeEvent to the parent's message queue."""
        try:
            self._message_queue.put_nowait(
                RealtimeEvent(type=event_type, content=content)
            )
        except Exception:
            pass
