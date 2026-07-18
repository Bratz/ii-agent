"""Cron / Scheduled Tasks — Agent can schedule itself.

OpenClaw equivalent: cron-tool.ts — lets agents schedule recurring or one-shot
tasks that fire at specified times.

Architecture:
    - CronScheduler: process-wide singleton managing scheduled jobs
    - CronTool: LLMTool subclass exposing add/list/remove/pause/resume actions
    - When a job fires, it pushes a synthetic message to the agent's
      _pending_injections queue (same pattern as sub-agent completions)

Scheduling uses threading.Timer for simplicity and zero external deps.
For production, swap to APScheduler.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional
from enum import Enum

from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput

logger = logging.getLogger(__name__)


class CronJobStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"      # One-shot that has fired
    CANCELLED = "cancelled"


@dataclass
class CronJob:
    """A single scheduled task."""
    id: str
    session_id: str              # Owner session
    name: str                    # Human-readable label
    task: str                    # Instruction to execute when fired
    schedule_type: str           # "once", "interval", "daily"
    interval_seconds: Optional[int] = None   # For "interval" type
    daily_time: Optional[str] = None         # "HH:MM" for "daily" type
    delay_seconds: Optional[int] = None      # For "once" type (seconds from now)
    status: CronJobStatus = CronJobStatus.ACTIVE
    created_at: float = field(default_factory=time.time)
    last_fired_at: Optional[float] = None
    fire_count: int = 0
    max_fires: Optional[int] = None          # None = unlimited
    _timer: Optional[threading.Timer] = field(default=None, repr=False)
    _callback: Optional[Callable] = field(default=None, repr=False)


class CronScheduler:
    """Process-wide scheduler managing timed jobs.

    Uses threading.Timer for each job. Thread-safe via Lock.
    """

    _instance: Optional[CronScheduler] = None
    _instance_lock = threading.Lock()

    def __init__(self) -> None:
        self._jobs: Dict[str, CronJob] = {}
        self._lock = threading.Lock()

    @classmethod
    def get_instance(cls) -> CronScheduler:
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def add_job(self, job: CronJob, callback: Callable[[CronJob], None]) -> None:
        """Register and start a scheduled job."""
        with self._lock:
            job._callback = callback
            self._jobs[job.id] = job
            self._schedule_next(job)
        logger.info("Scheduled job %s (%s): %s", job.id[:8], job.schedule_type, job.name)

    def remove_job(self, job_id: str) -> bool:
        """Cancel and remove a job."""
        with self._lock:
            job = self._jobs.pop(job_id, None)
            if job:
                if job._timer:
                    job._timer.cancel()
                job.status = CronJobStatus.CANCELLED
                return True
            return False

    def pause_job(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job and job.status == CronJobStatus.ACTIVE:
                if job._timer:
                    job._timer.cancel()
                job.status = CronJobStatus.PAUSED
                return True
            return False

    def resume_job(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job and job.status == CronJobStatus.PAUSED:
                job.status = CronJobStatus.ACTIVE
                self._schedule_next(job)
                return True
            return False

    def get_jobs(self, session_id: Optional[str] = None) -> List[CronJob]:
        with self._lock:
            if session_id:
                return [j for j in self._jobs.values() if j.session_id == session_id]
            return list(self._jobs.values())

    def get_job(self, job_id: str) -> Optional[CronJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def remove_all_for_session(self, session_id: str) -> int:
        with self._lock:
            to_remove = [jid for jid, j in self._jobs.items() if j.session_id == session_id]
            for jid in to_remove:
                job = self._jobs.pop(jid)
                if job._timer:
                    job._timer.cancel()
            return len(to_remove)

    def _schedule_next(self, job: CronJob) -> None:
        """Schedule the next firing of a job (must hold self._lock)."""
        if job.status != CronJobStatus.ACTIVE:
            return

        delay = self._compute_delay(job)
        if delay is None:
            job.status = CronJobStatus.COMPLETED
            return

        timer = threading.Timer(delay, self._fire_job, args=[job.id])
        timer.daemon = True
        timer.name = f"cron-{job.id[:8]}"
        job._timer = timer
        timer.start()

    def _compute_delay(self, job: CronJob) -> Optional[float]:
        """Compute seconds until next firing."""
        if job.schedule_type == "once":
            if job.fire_count > 0:
                return None  # Already fired
            return max(0, job.delay_seconds or 60)

        elif job.schedule_type == "interval":
            return max(1, job.interval_seconds or 60)

        elif job.schedule_type == "daily":
            # Parse "HH:MM" and compute seconds until next occurrence
            if not job.daily_time:
                return 3600  # Fallback: 1 hour
            try:
                h, m = map(int, job.daily_time.split(":"))
                now = datetime.now()
                target = now.replace(hour=h, minute=m, second=0, microsecond=0)
                if target <= now:
                    target += timedelta(days=1)
                return (target - now).total_seconds()
            except (ValueError, AttributeError):
                return 3600

        return None

    def _fire_job(self, job_id: str) -> None:
        """Called by Timer when a job fires."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job.status != CronJobStatus.ACTIVE:
                return

            job.fire_count += 1
            job.last_fired_at = time.time()

            # Check max fires
            if job.max_fires and job.fire_count >= job.max_fires:
                job.status = CronJobStatus.COMPLETED
                logger.info("Job %s completed after %d fires", job_id[:8], job.fire_count)

            callback = job._callback

        # Call callback outside lock
        if callback:
            try:
                callback(job)
            except Exception as e:
                logger.error("Cron callback error for job %s: %s", job_id[:8], e)

        # Schedule next firing (for recurring jobs)
        with self._lock:
            job = self._jobs.get(job_id)
            if job and job.status == CronJobStatus.ACTIVE:
                self._schedule_next(job)


class CronTool(LLMTool):
    """Schedule tasks to run at specified times.

    OpenClaw equivalent: cron tool — lets the agent schedule itself.

    Actions:
        - add: Create a new scheduled task
        - list: Show all scheduled tasks for this session
        - remove: Cancel a scheduled task
        - pause: Temporarily pause a scheduled task
        - resume: Resume a paused task
    """

    name = "cron"

    description = (
        "Schedule tasks to run automatically at specified times. "
        "Use this to set up recurring checks, reminders, or automated workflows. "
        "Supported schedules: 'once' (fire after N seconds), 'interval' (every N seconds), "
        "'daily' (at HH:MM every day). When a scheduled task fires, you'll receive "
        "a notification with the task instruction."
    )

    input_schema = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["add", "list", "remove", "pause", "resume"],
                "description": "Action to perform",
            },
            "name": {
                "type": "string",
                "description": "Human-readable name for the task (required for 'add')",
            },
            "task": {
                "type": "string",
                "description": "The instruction to execute when the schedule fires (required for 'add')",
            },
            "schedule_type": {
                "type": "string",
                "enum": ["once", "interval", "daily"],
                "description": "Type of schedule (required for 'add')",
            },
            "interval_seconds": {
                "type": "integer",
                "description": "Interval in seconds (for 'interval' schedule_type)",
            },
            "daily_time": {
                "type": "string",
                "description": "Time of day as 'HH:MM' in 24h format (for 'daily' schedule_type)",
            },
            "delay_seconds": {
                "type": "integer",
                "description": "Seconds from now to fire (for 'once' schedule_type, default: 60)",
            },
            "max_fires": {
                "type": "integer",
                "description": "Maximum number of times to fire (null = unlimited)",
            },
            "job_id": {
                "type": "string",
                "description": "Job ID (required for 'remove', 'pause', 'resume')",
            },
        },
        "required": ["action"],
    }

    def __init__(
        self,
        session_id: str,
        injection_queue: Any = None,   # thread_queue.Queue for injecting into parent
        scheduler: Optional[CronScheduler] = None,
    ) -> None:
        self._session_id = session_id
        self._injection_queue = injection_queue
        self._scheduler = scheduler or CronScheduler.get_instance()

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        action = tool_input["action"]

        if action == "add":
            return self._action_add(tool_input)
        elif action == "list":
            return self._action_list()
        elif action == "remove":
            return self._action_remove(tool_input)
        elif action == "pause":
            return self._action_pause(tool_input)
        elif action == "resume":
            return self._action_resume(tool_input)
        else:
            return ToolImplOutput(
                tool_output=f"Unknown action: {action}",
                tool_result_message="Invalid cron action",
            )

    def _action_add(self, tool_input: dict) -> ToolImplOutput:
        name = tool_input.get("name", "Unnamed task")
        task = tool_input.get("task")
        schedule_type = tool_input.get("schedule_type")

        if not task:
            return ToolImplOutput(
                tool_output="Error: 'task' is required for 'add' action.",
                tool_result_message="Missing task",
            )
        if not schedule_type:
            return ToolImplOutput(
                tool_output="Error: 'schedule_type' is required for 'add' action.",
                tool_result_message="Missing schedule_type",
            )

        job_id = str(uuid.uuid4())
        job = CronJob(
            id=job_id,
            session_id=self._session_id,
            name=name,
            task=task,
            schedule_type=schedule_type,
            interval_seconds=tool_input.get("interval_seconds"),
            daily_time=tool_input.get("daily_time"),
            delay_seconds=tool_input.get("delay_seconds"),
            max_fires=tool_input.get("max_fires"),
        )

        self._scheduler.add_job(job, callback=self._on_job_fired)

        # Build human-readable schedule description
        sched_desc = self._describe_schedule(job)

        return ToolImplOutput(
            tool_output=(
                f"Scheduled task created successfully.\n"
                f"  job_id: {job_id}\n"
                f"  name: {name}\n"
                f"  schedule: {sched_desc}\n"
                f"  task: {task[:200]}\n\n"
                f"You will receive a notification when the task fires."
            ),
            tool_result_message=f"Cron job {job_id[:8]} created",
        )

    def _action_list(self) -> ToolImplOutput:
        jobs = self._scheduler.get_jobs(session_id=self._session_id)
        if not jobs:
            return ToolImplOutput(
                tool_output="No scheduled tasks for this session.",
                tool_result_message="No cron jobs",
            )

        lines = ["Scheduled Tasks:\n"]
        for job in jobs:
            sched = self._describe_schedule(job)
            fired_str = ""
            if job.last_fired_at:
                ago = int(time.time() - job.last_fired_at)
                fired_str = f", last fired {ago}s ago"
            lines.append(
                f"  [{job.status.value}] {job.id[:8]} — {job.name}\n"
                f"    Schedule: {sched}{fired_str}\n"
                f"    Fires: {job.fire_count}"
                + (f"/{job.max_fires}" if job.max_fires else "")
                + f"\n    Task: {job.task[:100]}..."
            )

        return ToolImplOutput(
            tool_output="\n".join(lines),
            tool_result_message=f"{len(jobs)} cron job(s)",
        )

    def _action_remove(self, tool_input: dict) -> ToolImplOutput:
        job_id = tool_input.get("job_id")
        if not job_id:
            return ToolImplOutput(
                tool_output="Error: 'job_id' is required for 'remove' action.",
                tool_result_message="Missing job_id",
            )
        if self._scheduler.remove_job(job_id):
            return ToolImplOutput(
                tool_output=f"Job {job_id[:8]} removed.",
                tool_result_message=f"Cron job {job_id[:8]} removed",
            )
        return ToolImplOutput(
            tool_output=f"Job {job_id[:8]} not found.",
            tool_result_message="Job not found",
        )

    def _action_pause(self, tool_input: dict) -> ToolImplOutput:
        job_id = tool_input.get("job_id")
        if not job_id:
            return ToolImplOutput(
                tool_output="Error: 'job_id' is required for 'pause' action.",
                tool_result_message="Missing job_id",
            )
        if self._scheduler.pause_job(job_id):
            return ToolImplOutput(
                tool_output=f"Job {job_id[:8]} paused.",
                tool_result_message=f"Cron job {job_id[:8]} paused",
            )
        return ToolImplOutput(
            tool_output=f"Job {job_id[:8]} not found or not active.",
            tool_result_message="Cannot pause job",
        )

    def _action_resume(self, tool_input: dict) -> ToolImplOutput:
        job_id = tool_input.get("job_id")
        if not job_id:
            return ToolImplOutput(
                tool_output="Error: 'job_id' is required for 'resume' action.",
                tool_result_message="Missing job_id",
            )
        if self._scheduler.resume_job(job_id):
            return ToolImplOutput(
                tool_output=f"Job {job_id[:8]} resumed.",
                tool_result_message=f"Cron job {job_id[:8]} resumed",
            )
        return ToolImplOutput(
            tool_output=f"Job {job_id[:8]} not found or not paused.",
            tool_result_message="Cannot resume job",
        )

    def _on_job_fired(self, job: CronJob) -> None:
        """Called when a scheduled job fires. Injects into parent agent."""
        logger.info("Cron job fired: %s (%s)", job.id[:8], job.name)

        if self._injection_queue is not None:
            injection = {
                "cron_job_id": job.id,
                "cron_job_name": job.name,
                "cron_task": job.task,
                "fire_count": job.fire_count,
                "status": "fired",
            }
            try:
                self._injection_queue.put_nowait(injection)
            except Exception as e:
                logger.error("Failed to inject cron event: %s", e)

    def _describe_schedule(self, job: CronJob) -> str:
        if job.schedule_type == "once":
            return f"once, {job.delay_seconds or 60}s from creation"
        elif job.schedule_type == "interval":
            secs = job.interval_seconds or 60
            if secs >= 3600:
                return f"every {secs // 3600}h {(secs % 3600) // 60}m"
            elif secs >= 60:
                return f"every {secs // 60}m"
            return f"every {secs}s"
        elif job.schedule_type == "daily":
            return f"daily at {job.daily_time or '??:??'}"
        return job.schedule_type
