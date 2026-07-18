"""Sub-agent registry — thread-safe tracking of active sub-agent runs.

OpenClaw equivalent: subagent-registry.ts (1450 lines) — simplified for
ii-agent's in-process model where sub-agents are AnthropicFC instances
running in the same process (not separate gateway sessions).

Thread safety: All mutations under ``threading.Lock`` because
``run_impl()`` executes in a worker thread while the asyncio event loop
runs in the main thread.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Any, Dict, List, Optional

if TYPE_CHECKING:
    from .spawn_tool import SubagentHooks

from .types import SubagentRun, SubagentStatus, MAX_SPAWN_DEPTH

logger = logging.getLogger(__name__)

# Module-level singleton
_instance: Optional[SubagentRegistry] = None
_instance_lock = threading.Lock()


class SubagentRegistry:
    """Tracks active sub-agent runs across the entire process.

    OpenClaw persists this to ``~/.openclaw/subagent-registry.json``;
    we keep it in-memory since ii-agent sub-agents are ephemeral
    in-process instances.
    """

    def __init__(self) -> None:
        self._runs: Dict[str, SubagentRun] = {}        # run_id → SubagentRun
        self._children: Dict[str, List[str]] = {}       # parent_session_id → [run_ids]
        self._lock = threading.Lock()
        # ── Gap #9: Lifecycle hooks (context engine integration) ──
        self._hooks: Optional[Any] = None  # Optional[SubagentHooks]

    def set_hooks(self, hooks: "SubagentHooks") -> None:
        """Set lifecycle hooks that will be passed to spawn tools.

        The hooks object is stored on the registry and can be retrieved
        by spawn tools to fire on_prepare_spawn / on_subagent_ended.
        """
        self._hooks = hooks
        logger.info("SubagentRegistry: lifecycle hooks set (%s)", type(hooks).__name__)

    @classmethod
    def get_instance(cls) -> SubagentRegistry:
        """Return the process-wide singleton."""
        global _instance
        if _instance is None:
            with _instance_lock:
                if _instance is None:
                    _instance = cls()
        return _instance

    # ── Mutations ──────────────────────────────────────────────────

    def register(self, run: SubagentRun) -> None:
        """Register a new sub-agent run."""
        with self._lock:
            self._runs[run.id] = run
            children = self._children.setdefault(run.parent_session_id, [])
            children.append(run.id)
        logger.info(
            "Registered sub-agent run=%s parent=%s depth=%d task=%s",
            run.id, run.parent_session_id, run.depth, run.task[:80],
        )

    def update_status(
        self,
        run_id: str,
        status: SubagentStatus,
        result: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        """Update a run's status and optional result/error."""
        with self._lock:
            run = self._runs.get(run_id)
            if not run:
                return
            run.status = status
            if result is not None:
                run.result = result
            if error is not None:
                run.error = error
            if status in (SubagentStatus.COMPLETED, SubagentStatus.FAILED, SubagentStatus.CANCELLED):
                run.completed_at = time.time()
            elif status == SubagentStatus.RUNNING:
                run.started_at = time.time()

    def remove(self, run_id: str) -> None:
        """Remove a run from the registry (cleanup_policy='delete')."""
        with self._lock:
            run = self._runs.pop(run_id, None)
            if run:
                children = self._children.get(run.parent_session_id, [])
                if run_id in children:
                    children.remove(run_id)

    def cancel(self, run_id: str) -> bool:
        """Cancel a running sub-agent. Returns True if it was running.

        Sets the child agent's ``interrupted`` flag so it exits its
        turn loop on the next iteration.
        """
        with self._lock:
            run = self._runs.get(run_id)
            if not run or run.status != SubagentStatus.RUNNING:
                return False
            run.status = SubagentStatus.CANCELLED
            run.completed_at = time.time()
            # Signal the child agent to stop (cooperative)
            agent = run._agent_ref
            if agent and hasattr(agent, "interrupted"):
                agent.interrupted = True
                logger.info("Cancelled sub-agent run=%s (cooperative)", run_id)
            # Also cancel the thread if it has a _cancel_timer
            if hasattr(run, "_thread") and run._thread and run._thread.is_alive():
                logger.info(
                    "Sub-agent run=%s thread still alive after cancel signal; "
                    "will be cleaned up on next turn check or daemon exit",
                    run_id,
                )
            return True

    def remove_all_for_parent(self, parent_session_id: str) -> int:
        """Remove all runs for a parent session (disconnect cleanup)."""
        with self._lock:
            run_ids = self._children.pop(parent_session_id, [])
            count = 0
            for rid in run_ids:
                run = self._runs.pop(rid, None)
                if run:
                    # Cancel if still running
                    if run.status == SubagentStatus.RUNNING and run._agent_ref:
                        run._agent_ref.interrupted = True
                    count += 1
            return count

    # ── Queries ────────────────────────────────────────────────────

    def get_run(self, run_id: str) -> Optional[SubagentRun]:
        """Get a specific run by ID."""
        with self._lock:
            return self._runs.get(run_id)

    def get_children(self, parent_session_id: str) -> List[SubagentRun]:
        """Get all child runs for a parent session (snapshot)."""
        with self._lock:
            run_ids = self._children.get(parent_session_id, [])
            return [self._runs[rid] for rid in run_ids if rid in self._runs]

    def get_active_count(self, parent_session_id: str) -> int:
        """Count currently running children for a parent."""
        with self._lock:
            run_ids = self._children.get(parent_session_id, [])
            return sum(
                1 for rid in run_ids
                if rid in self._runs
                and self._runs[rid].status in (SubagentStatus.PENDING, SubagentStatus.RUNNING)
            )

    def get_depth(self, parent_session_id: str) -> int:
        """Get the spawn depth for a parent session.

        Traces the parent chain to count nesting levels.
        OpenClaw equivalent: getSubagentDepthFromSessionStore()
        """
        with self._lock:
            # Find any run where this session is the parent
            # and check if that run itself is a child of another
            visited = set()
            current = parent_session_id
            depth = 0
            while current and current not in visited:
                visited.add(current)
                # Find a run whose ID matches a child that has this as parent
                found_parent = False
                for run in self._runs.values():
                    # If this session was spawned as a child, trace upward
                    if run.id == current or run.parent_session_id == current:
                        # Check if parent_session_id itself is a run
                        parent_run = None
                        for r in self._runs.values():
                            if r.id == run.parent_session_id:
                                parent_run = r
                                break
                        if parent_run:
                            depth = max(depth, parent_run.depth + 1)
                            found_parent = True
                            break
                if not found_parent:
                    break
            return depth
