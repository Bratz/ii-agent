"""Background daemon thread that checks for and executes scheduled tasks.

Adapted from OpenClaw's CronService (src/cron/service.ts) but simplified:
- No delivery modes (web-only, results stored in DB)
- No stagger offset
- No heartbeat integration
- Python threading.Thread pattern (matches SessionCleanupDaemon)

Error handling follows OpenClaw's exponential backoff from
src/cron/service/timer.ts: [30s, 60s, 5min, 15min, 60min].
"""

from __future__ import annotations

import logging
import threading
import time
import traceback
import uuid as uuid_mod
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, Optional

if TYPE_CHECKING:
    from .pg_manager import AgentManager

logger = logging.getLogger(__name__)

# Exponential backoff intervals (seconds) for retry on consecutive errors
# Matches OpenClaw: [30s, 60s, 5min, 15min, 60min]
BACKOFF_INTERVALS = [30, 60, 300, 900, 3600]
MAX_CONSECUTIVE_ERRORS = 10  # Auto-disable after this many


class ScheduledTaskDaemon:
    """Daemon thread that polls for due tasks and executes them.

    Usage::

        daemon = ScheduledTaskDaemon(agent_manager)
        daemon.start()          # non-blocking
        # ...later...
        daemon.stop()           # optional — daemon thread dies with main
    """

    def __init__(
        self,
        agent_manager: "AgentManager",
        poll_interval_seconds: int = 30,
    ):
        self._mgr = agent_manager
        self._interval = poll_interval_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            logger.warning("ScheduledTaskDaemon already running")
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="scheduled-task-daemon"
        )
        self._thread.start()
        logger.info(
            "ScheduledTaskDaemon started (poll_interval=%ds)",
            self._interval,
        )

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=10)
        logger.info("ScheduledTaskDaemon stopped")

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._poll_and_execute()
            except Exception:
                logger.exception("Error in scheduled task poll cycle")
            self._stop_event.wait(self._interval)

    def _poll_and_execute(self) -> None:
        """Check for due tasks and execute them."""
        due_tasks = self._mgr.get_due_tasks()
        if not due_tasks:
            return

        logger.info("Found %d due scheduled tasks", len(due_tasks))
        for task_dict in due_tasks:
            if self._stop_event.is_set():
                break

            task_id = uuid_mod.UUID(task_dict["id"])

            # Check auto-disable threshold
            consec = task_dict.get("consecutive_errors", 0)
            if consec >= MAX_CONSECUTIVE_ERRORS:
                logger.warning(
                    "Task '%s' auto-disabled after %d consecutive errors",
                    task_dict["name"],
                    consec,
                )
                self._mgr.update_scheduled_task(task_id, {"is_enabled": False})
                continue

            # Apply exponential backoff for tasks with recent errors
            if consec > 0:
                backoff_idx = min(consec - 1, len(BACKOFF_INTERVALS) - 1)
                backoff_s = BACKOFF_INTERVALS[backoff_idx]
                last_run = task_dict.get("last_run_at")
                if last_run:
                    try:
                        last_run_dt = datetime.fromisoformat(last_run)
                        elapsed = (datetime.utcnow() - last_run_dt).total_seconds()
                        if elapsed < backoff_s:
                            logger.debug(
                                "Task '%s' in backoff (%ds remaining)",
                                task_dict["name"],
                                int(backoff_s - elapsed),
                            )
                            continue
                    except (ValueError, TypeError):
                        pass  # If parsing fails, proceed with execution

            # Acquire optimistic lock
            if not self._mgr.mark_task_running(task_id):
                logger.debug("Task '%s' already running, skipping", task_dict["name"])
                continue

            # Execute in the same thread (one task at a time)
            try:
                self._execute_task(task_dict)
            except Exception as e:
                logger.exception("Fatal error executing task '%s'", task_dict["name"])
                self._mgr.mark_task_completed(
                    task_id, "error", error=str(e)
                )

    def _execute_task(self, task_dict: Dict[str, Any]) -> None:
        """Build and run an agent turn for the scheduled task.

        Uses HeadlessAgentFactory to create a fully-wired agent from the
        DB definition, then runs it headlessly via run_headless_turn().

        Follows the execution flow from OpenClaw's runCronIsolatedAgentTurn
        (src/cron/isolated-agent/run.ts) adapted for II-Agent's architecture.
        """
        task_id = uuid_mod.UUID(task_dict["id"])
        agent_id = uuid_mod.UUID(task_dict["agent_id"])
        start_time = time.monotonic()
        factory = None
        session_uuid = None

        try:
            from src.ii_agent.agents.headless_factory import (
                HeadlessAgentFactory,
                run_headless_turn,
            )

            # Build cron instruction with context
            cron_instruction = (
                f"## Scheduled Task: {task_dict['name']}\n\n"
                f"Schedule: {task_dict['cron_expression']}\n\n"
                f"### Instruction\n\n{task_dict['instruction']}"
            )

            # ── Office context (optional) ────────────────────────────────
            # If the task was created with office_device_id + office_slug,
            # resolve the absolute office path and pass it to the factory.
            # This lets bash `cwd` and `$OFFICE_DIR` resolve correctly inside
            # the agent — the OpenClaw pattern (src/cron/isolated-agent/run.ts
            # `resolveAgentWorkspaceDir`). Without this, scheduled tasks
            # have no office binding and bash falls back to server cwd.
            office_dir = None
            office_slug = task_dict.get("office_slug") or ""
            office_device_id = task_dict.get("office_device_id") or ""
            if office_device_id and office_slug:
                from pathlib import Path as _Path
                _candidate = (
                    _Path("workspace") / "offices" / office_device_id / office_slug
                )
                if _candidate.exists() and _candidate.is_dir():
                    office_dir = _candidate.resolve()
                    logger.info(
                        "Scheduled task '%s' bound to office %s/%s → %s",
                        task_dict["name"], office_device_id, office_slug, office_dir,
                    )
                else:
                    logger.warning(
                        "Scheduled task '%s' references nonexistent office %s/%s; "
                        "running without office context",
                        task_dict["name"], office_device_id, office_slug,
                    )

            # Create headless agent from DB definition
            factory = HeadlessAgentFactory(self._mgr)
            agent, session_uuid = factory.create_headless_agent(
                agent_id,
                instruction=cron_instruction,
                run_kind="cron",
                context_mode="lightweight",
                session_type="cron",
                office_dir=office_dir,
                office_slug=office_slug,
                device_id=office_device_id or None,
            )

            logger.info(
                "Executing scheduled task '%s' for agent '%s' (session: %s)",
                task_dict["name"],
                getattr(agent, "agent_name", "unknown"),
                str(session_uuid)[:8],
            )

            # Run the agent with the cron instruction
            # Timeout: 10 minutes per cron turn (generous for complex tasks)
            result_text = run_headless_turn(
                agent, cron_instruction, timeout_seconds=600
            )

            elapsed_ms = int((time.monotonic() - start_time) * 1000)

            # Build result summary from agent output
            result_summary = result_text[:2000] if result_text else (
                f"Task '{task_dict['name']}' completed with no output."
            )

            # Get the DB session ID from the agent metadata
            db_session_id = getattr(agent, 'agent_session_id', None)

            self._mgr.mark_task_completed(
                task_id,
                "ok",
                duration_ms=elapsed_ms,
                result_summary=result_summary,
                agent_session_id=db_session_id,
            )

            # Record workspace state for the cron session
            if db_session_id:
                from datetime import datetime as _dt
                self._mgr.update_session_workspace_state(db_session_id, {
                    "lastCronRunAt": _dt.utcnow().isoformat(),
                    "cronTaskName": task_dict["name"],
                    "cronResult": result_summary[:500],
                })

            logger.info(
                "Scheduled task '%s' completed in %dms (result: %d chars)",
                task_dict["name"],
                elapsed_ms,
                len(result_text or ""),
            )

            # Handle delete-after-run tasks
            if task_dict.get("delete_after_run"):
                try:
                    self._mgr.delete_scheduled_task(task_id)
                    logger.info(
                        "Deleted one-shot task '%s' after successful run",
                        task_dict["name"],
                    )
                except Exception as del_err:
                    logger.warning(
                        "Failed to delete one-shot task '%s': %s",
                        task_dict["name"], del_err,
                    )

        except Exception as e:
            elapsed_ms = int((time.monotonic() - start_time) * 1000)
            error_msg = f"{type(e).__name__}: {e}"
            # Include last 500 chars of traceback for debugging
            tb = traceback.format_exc()
            if len(tb) > 500:
                error_msg += f"\n...{tb[-500:]}"
            else:
                error_msg += f"\n{tb}"

            self._mgr.mark_task_completed(
                task_id,
                "error",
                error=error_msg[:2000],
                duration_ms=elapsed_ms,
            )
            logger.error(
                "Scheduled task '%s' failed after %dms: %s",
                task_dict["name"],
                elapsed_ms,
                e,
            )

        finally:
            # Always clean up the headless agent
            if factory and session_uuid:
                try:
                    factory.cleanup(session_uuid)
                except Exception:
                    pass
