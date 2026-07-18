"""Repository classes for agent definitions, skills, sessions, and messages.

Provides CRUD operations for the ``spinedb`` schema tables.
Follows the same context-manager pattern as :class:`MemoryManager`.
"""

from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, Generator, List, Optional

from sqlalchemy import delete, select, update, func, text, inspect
from sqlalchemy.orm import Session as DBSession, joinedload

from .connection import get_engine, get_session_factory, ensure_schema_and_extensions
from .pg_models import (
    Base,
    PgAgent,
    PgSkill,
    PgAgentSession,
    PgAgentMessage,
    PgScheduledTask,
    PgScheduledTaskRun,
    PgUserProfile,
    PgWorkflow,
    PgWorkflowExecution,
    PgSubagentRun,
    SPINEDB_SCHEMA,
)

logger = logging.getLogger(__name__)


class AgentManager:
    """Unified persistence manager for agent definitions and skills.

    Manages the ``spinedb`` schema tables: agent, skill, agent_session,
    and agent_message.
    """

    def __init__(self) -> None:
        self._engine = get_engine()
        self._session_factory = get_session_factory()

        # Ensure spinedb schema exists, then create tables
        ensure_schema_and_extensions(self._engine)
        Base.metadata.create_all(self._engine)
        # Sync missing columns on existing tables (handles P0.5+ additions)
        self._ensure_column_migrations()
        logger.info("AgentManager initialised — spinedb tables ensured")

    # ------------------------------------------------------------------
    # Auto-migration: add missing columns to existing tables
    # ------------------------------------------------------------------
    def _ensure_column_migrations(self) -> None:
        """Add columns defined in ORM models that are missing from existing DB tables.

        Uses ``ALTER TABLE ... ADD COLUMN IF NOT EXISTS`` (PostgreSQL 9.6+)
        so this is safe to run repeatedly. Handles the gap between
        ``create_all()`` (which only creates missing tables) and full
        Alembic migrations (which this project does not use).
        """
        # Map of (schema, table) -> list of (column_name, column_sql_type, default_clause)
        column_migrations: list[tuple[str, str, str, str, str | None]] = [
            # P0: Routing config on agent table
            (SPINEDB_SCHEMA, "agent", "routing_config", "JSONB", None),
            # P0.5: Identity metadata on agent table
            (SPINEDB_SCHEMA, "agent", "identity_name", "VARCHAR(100)", None),
            (SPINEDB_SCHEMA, "agent", "identity_emoji", "VARCHAR(10)", None),
            (SPINEDB_SCHEMA, "agent", "identity_avatar", "TEXT", None),
            (SPINEDB_SCHEMA, "agent", "identity_creature", "VARCHAR(100)", None),
            (SPINEDB_SCHEMA, "agent", "identity_vibe", "VARCHAR(100)", None),
            # P0.5: Bootstrap context on agent table
            (SPINEDB_SCHEMA, "agent", "bootstrap_prompt_md", "TEXT", None),
            (SPINEDB_SCHEMA, "agent", "bootstrap_user_md", "TEXT", None),
            (SPINEDB_SCHEMA, "agent", "onboarding_completed", "BOOLEAN", "DEFAULT false"),
            # P1: Headless wake instructions (OpenClaw BOOTSTRAP.md parity)
            (SPINEDB_SCHEMA, "agent", "headless_wake_md", "TEXT", None),
        ]

        added = 0
        with self._engine.begin() as conn:
            for schema, table, col, col_type, default in column_migrations:
                ddl = f'ALTER TABLE {schema}.{table} ADD COLUMN IF NOT EXISTS "{col}" {col_type}'
                if default:
                    ddl += f" {default}"
                try:
                    conn.execute(text(ddl))
                    added += 1
                except Exception as e:
                    logger.warning("Column migration failed (%s.%s.%s): %s", schema, table, col, e)
        if added:
            logger.info("Column migrations checked: %d statements executed", added)

    # ------------------------------------------------------------------
    # DB session helper
    # ------------------------------------------------------------------
    @contextmanager
    def get_db(self) -> Generator[DBSession, None, None]:
        """Yield a DB session that auto-commits or rolls back."""
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ==================================================================
    # AGENT CRUD
    # ==================================================================
    def create_agent(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Create a new agent definition and return it as a dict."""
        # Extract identity fields from nested dict or flat keys
        identity = data.get("identity", {})
        with self.get_db() as db:
            agent = PgAgent(
                name=data["name"],
                description=data.get("description"),
                soul_text=data.get("soul_text", ""),
                model_name=data["model_name"],
                thinking_tokens=data.get("thinking_tokens", 0),
                routing_config=data.get("routing_config"),
                tool_config=data.get("tool_config", {}),
                mcp_config=data.get("mcp_config"),
                owner_id=data["owner_id"],
                # Identity fields (from OpenClaw IDENTITY.md concept)
                identity_name=identity.get("name") or data.get("identity_name"),
                identity_emoji=identity.get("emoji") or data.get("identity_emoji"),
                identity_avatar=identity.get("avatar") or data.get("identity_avatar"),
                identity_creature=identity.get("creature") or data.get("identity_creature"),
                identity_vibe=identity.get("vibe") or data.get("identity_vibe"),
                # Bootstrap context files
                bootstrap_prompt_md=data.get("bootstrap_prompt_md"),
                bootstrap_user_md=data.get("bootstrap_user_md"),
                # Additional bootstrap files (from OpenClaw's workspace.ts)
                heartbeat_md=data.get("heartbeat_md"),
                agents_md=data.get("agents_md"),
                tools_md=data.get("tools_md"),
                # Headless wake instructions (OpenClaw BOOTSTRAP.md parity)
                headless_wake_md=data.get("headless_wake_md"),
            )
            db.add(agent)
            db.flush()
            return self._agent_to_dict(agent, include_skills=False)

    def get_agent(self, agent_id: uuid.UUID) -> Optional[Dict[str, Any]]:
        """Get full agent details including skills."""
        with self.get_db() as db:
            agent = db.execute(
                select(PgAgent)
                .options(joinedload(PgAgent.skills))
                .where(PgAgent.id == agent_id)
            ).unique().scalar_one_or_none()
            if agent is None:
                return None
            return self._agent_to_dict(agent, include_skills=True)

    def list_agents_by_owner(self, owner_id: str) -> List[Dict[str, Any]]:
        """List all agents for a given owner (summary view)."""
        with self.get_db() as db:
            agents = db.execute(
                select(PgAgent)
                .options(joinedload(PgAgent.skills))
                .where(PgAgent.owner_id == owner_id)
                .where(PgAgent.is_active == True)
                .order_by(PgAgent.created_at.desc())
            ).unique().scalars().all()

            result = []
            for agent in agents:
                d = self._agent_to_dict(agent, include_skills=False)
                d["skill_count"] = len([s for s in agent.skills if s.is_enabled])
                result.append(d)
            return result

    def list_agents(self) -> List[Dict[str, Any]]:
        """List all active agents across all owners (for inter-agent discovery)."""
        with self.get_db() as db:
            agents = db.execute(
                select(PgAgent)
                .where(PgAgent.is_active == True)
                .order_by(PgAgent.created_at.desc())
            ).unique().scalars().all()

            return [self._agent_to_dict(agent, include_skills=False) for agent in agents]

    def update_agent(
        self, agent_id: uuid.UUID, data: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """Partial update of an agent definition."""
        with self.get_db() as db:
            agent = db.get(PgAgent, agent_id)
            if agent is None:
                return None

            updatable = [
                "name", "description", "soul_text", "model_name",
                "thinking_tokens", "routing_config", "tool_config",
                "mcp_config", "is_active",
                # Identity fields (from OpenClaw IDENTITY.md concept)
                "identity_name", "identity_emoji", "identity_avatar",
                "identity_creature", "identity_vibe",
                # Bootstrap context files
                "bootstrap_prompt_md", "bootstrap_user_md",
                "onboarding_completed",
                # Additional bootstrap files (from OpenClaw's workspace.ts)
                "heartbeat_md", "agents_md", "tools_md",
                # Headless wake instructions (OpenClaw BOOTSTRAP.md parity)
                "headless_wake_md",
            ]
            for field in updatable:
                if field in data:
                    setattr(agent, field, data[field])

            # Support nested identity dict from frontend
            identity = data.get("identity")
            if isinstance(identity, dict):
                if "name" in identity:
                    agent.identity_name = identity["name"]
                if "emoji" in identity:
                    agent.identity_emoji = identity["emoji"]
                if "avatar" in identity:
                    agent.identity_avatar = identity["avatar"]
                if "creature" in identity:
                    agent.identity_creature = identity["creature"]
                if "vibe" in identity:
                    agent.identity_vibe = identity["vibe"]

            agent.updated_at = datetime.utcnow()
            db.flush()
            return self._agent_to_dict(agent, include_skills=False)

    def delete_agent(self, agent_id: uuid.UUID) -> bool:
        """Delete an agent (cascades to skills, sessions, messages)."""
        with self.get_db() as db:
            agent = db.get(PgAgent, agent_id)
            if agent is None:
                return False
            db.delete(agent)
            return True

    # ==================================================================
    # SKILL CRUD (instruction playbooks — matches OpenClaw's SKILL.md)
    # ==================================================================
    def create_skill(
        self, agent_id: uuid.UUID, data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Add a skill (instruction playbook) to an agent.

        Supports OpenClaw-compatible metadata and invocation_policy JSONB
        columns.  If ``skill_text`` contains YAML frontmatter, the caller
        can pre-parse it and pass the resulting dicts in ``metadata`` and
        ``invocation_policy``.
        """
        with self.get_db() as db:
            skill = PgSkill(
                agent_id=agent_id,
                name=data["name"],
                description=data.get("description"),
                skill_text=data.get("skill_text", ""),
                is_enabled=data.get("is_enabled", True),
                # OpenClaw-compatible columns (ported from types.ts)
                skill_metadata=data.get("metadata"),
                invocation_policy=data.get("invocation_policy"),
            )
            db.add(skill)
            db.flush()
            return self._skill_to_dict(skill)

    def get_skill(self, skill_id: uuid.UUID) -> Optional[Dict[str, Any]]:
        """Get a single skill by ID."""
        with self.get_db() as db:
            skill = db.get(PgSkill, skill_id)
            if skill is None:
                return None
            return self._skill_to_dict(skill)

    def list_skills_by_agent(
        self, agent_id: uuid.UUID, enabled_only: bool = False
    ) -> List[Dict[str, Any]]:
        """List skills for a given agent."""
        with self.get_db() as db:
            stmt = (
                select(PgSkill)
                .where(PgSkill.agent_id == agent_id)
                .order_by(PgSkill.created_at)
            )
            if enabled_only:
                stmt = stmt.where(PgSkill.is_enabled == True)
            skills = db.execute(stmt).scalars().all()
            return [self._skill_to_dict(s) for s in skills]

    def update_skill(
        self, skill_id: uuid.UUID, data: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """Update a skill."""
        with self.get_db() as db:
            skill = db.get(PgSkill, skill_id)
            if skill is None:
                return None

            updatable = [
                "name", "description", "skill_text", "is_enabled",
                # OpenClaw-compatible columns (ported from types.ts)
                "invocation_policy",
            ]
            for field in updatable:
                if field in data:
                    setattr(skill, field, data[field])
            # "metadata" key in data maps to "skill_metadata" attr on PgSkill
            if "metadata" in data:
                skill.skill_metadata = data["metadata"]
            skill.updated_at = datetime.utcnow()
            db.flush()
            return self._skill_to_dict(skill)

    def delete_skill(self, skill_id: uuid.UUID) -> bool:
        """Delete a skill."""
        with self.get_db() as db:
            skill = db.get(PgSkill, skill_id)
            if skill is None:
                return False
            db.delete(skill)
            return True

    def toggle_skill(
        self, skill_id: uuid.UUID, is_enabled: bool
    ) -> Optional[Dict[str, Any]]:
        """Toggle a skill's enabled state."""
        return self.update_skill(skill_id, {"is_enabled": is_enabled})

    # ==================================================================
    # AGENT SESSION CRUD
    # ==================================================================
    def create_agent_session(
        self, agent_id: uuid.UUID, device_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Create a new conversation session for an agent."""
        with self.get_db() as db:
            session = PgAgentSession(
                agent_id=agent_id,
                device_id=device_id,
            )
            db.add(session)
            db.flush()
            return self._agent_session_to_dict(session)

    def get_agent_session(
        self, session_id: uuid.UUID
    ) -> Optional[Dict[str, Any]]:
        """Get a session by ID."""
        with self.get_db() as db:
            session = db.get(PgAgentSession, session_id)
            if session is None:
                return None
            return self._agent_session_to_dict(session)

    def list_sessions_by_agent(
        self, agent_id: uuid.UUID
    ) -> List[Dict[str, Any]]:
        """List all sessions for a given agent."""
        with self.get_db() as db:
            sessions = db.execute(
                select(PgAgentSession)
                .where(PgAgentSession.agent_id == agent_id)
                .order_by(PgAgentSession.created_at.desc())
            ).scalars().all()
            return [self._agent_session_to_dict(s) for s in sessions]

    # ==================================================================
    # WORKSPACE STATE TRACKING (ported from OpenClaw's workspace-state.json)
    # ==================================================================
    def update_session_workspace_state(
        self, session_id: uuid.UUID, state_patch: Dict[str, Any]
    ) -> None:
        """Merge a state patch into the session's workspace_state JSONB.

        Performs a shallow merge (top-level keys only).  If the session
        has no existing ``workspace_state``, the patch becomes the full
        state with ``version`` set to :data:`WORKSPACE_STATE_VERSION`.

        Args:
            session_id: Target session UUID.
            state_patch: Dict of keys to merge.
        """
        from src.ii_agent.db.pg_models import WORKSPACE_STATE_VERSION

        with self.get_db() as db:
            session = db.get(PgAgentSession, session_id)
            if session is None:
                return
            current = session.workspace_state or {}
            current.update(state_patch)
            current.setdefault("version", WORKSPACE_STATE_VERSION)
            session.workspace_state = current
            db.flush()

    def get_session_workspace_state(
        self, session_id: uuid.UUID
    ) -> Optional[Dict[str, Any]]:
        """Read workspace state from a session."""
        with self.get_db() as db:
            session = db.get(PgAgentSession, session_id)
            if session is None:
                return None
            return session.workspace_state

    def record_heartbeat(self, session_id: uuid.UUID) -> None:
        """Increment heartbeatCount and set lastHeartbeatAt in workspace state."""
        from datetime import datetime as dt

        with self.get_db() as db:
            session = db.get(PgAgentSession, session_id)
            if session is None:
                return
            current = session.workspace_state or {}
            current["lastHeartbeatAt"] = dt.utcnow().isoformat()
            current["heartbeatCount"] = current.get("heartbeatCount", 0) + 1
            current.setdefault("version", 1)
            session.workspace_state = current
            db.flush()

    def mark_onboarding_complete(self, agent_id: uuid.UUID) -> None:
        """Set onboarding_completed=True on the agent and record timestamp
        in the latest session's workspace state."""
        from datetime import datetime as dt

        with self.get_db() as db:
            agent = db.get(PgAgent, agent_id)
            if agent is None:
                return
            agent.onboarding_completed = True
            agent.updated_at = dt.utcnow()

            # Also record in the latest session's workspace state
            latest_session = db.execute(
                select(PgAgentSession)
                .where(PgAgentSession.agent_id == agent_id)
                .order_by(PgAgentSession.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()
            if latest_session is not None:
                ws = latest_session.workspace_state or {}
                ws["onboardingCompletedAt"] = dt.utcnow().isoformat()
                ws.setdefault("version", 1)
                latest_session.workspace_state = ws
            db.flush()

    # ==================================================================
    # AGENT MESSAGE CRUD
    # ==================================================================
    def save_agent_message(
        self,
        session_id: uuid.UUID,
        role: str,
        event_type: str,
        content: Optional[str] = None,
        event_payload: Optional[Dict[str, Any]] = None,
    ) -> uuid.UUID:
        """Persist a message within an agent session."""
        with self.get_db() as db:
            message = PgAgentMessage(
                session_id=session_id,
                role=role,
                content=content,
                event_type=event_type,
                event_payload=event_payload,
            )
            db.add(message)
            db.flush()
            return message.id

    def get_agent_messages(
        self, session_id: uuid.UUID
    ) -> List[Dict[str, Any]]:
        """Get all messages for a session, ordered by timestamp."""
        with self.get_db() as db:
            messages = db.execute(
                select(PgAgentMessage)
                .where(PgAgentMessage.session_id == session_id)
                .order_by(PgAgentMessage.timestamp)
            ).scalars().all()
            return [self._agent_message_to_dict(m) for m in messages]

    # ==================================================================
    # HELPER: Load agent with enabled skills for runtime
    # ==================================================================
    def get_agent_for_runtime(
        self, agent_id: uuid.UUID
    ) -> Optional[Dict[str, Any]]:
        """Load agent with only enabled skills — used by agent_builder.

        Returns a dict with 'skills' containing only enabled skill objects
        (PgSkill instances for build_system_prompt to read).
        """
        with self.get_db() as db:
            agent = db.execute(
                select(PgAgent)
                .options(joinedload(PgAgent.skills))
                .where(PgAgent.id == agent_id)
                .where(PgAgent.is_active == True)
            ).unique().scalar_one_or_none()

            if agent is None:
                return None

            result = self._agent_to_dict(agent, include_skills=False)
            # Include only enabled skills with full text + metadata for
            # runtime eligibility filtering (ported from OpenClaw config.ts)
            result["skills"] = [
                {
                    "name": s.name,
                    "description": s.description,
                    "skill_text": s.skill_text,
                    "is_enabled": s.is_enabled,
                    # OpenClaw-compatible columns for eligibility checks
                    "metadata": s.skill_metadata,
                    "invocation_policy": s.invocation_policy,
                }
                for s in agent.skills
                if s.is_enabled
            ]
            return result

    # ==================================================================
    # SCHEDULED TASK CRUD (cron-like recurring agent execution)
    # ==================================================================
    def create_scheduled_task(
        self, agent_id: uuid.UUID, data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Create a scheduled task for an agent.

        Validates the cron expression via ``croniter`` and computes the
        initial ``next_run_at`` timestamp.
        """
        from croniter import croniter

        cron_expr = data.get("cron_expression", "")
        if not croniter.is_valid(cron_expr):
            raise ValueError(f"Invalid cron expression: {cron_expr}")

        with self.get_db() as db:
            now = datetime.utcnow()
            cron = croniter(cron_expr, now)
            next_run = cron.get_next(datetime)

            task = PgScheduledTask(
                agent_id=agent_id,
                name=data["name"],
                description=data.get("description"),
                cron_expression=cron_expr,
                timezone=data.get("timezone", "UTC"),
                instruction=data["instruction"],
                is_enabled=data.get("is_enabled", True),
                delete_after_run=data.get("delete_after_run", False),
                next_run_at=next_run if data.get("is_enabled", True) else None,
                # Office context — when set, the daemon resolves OFFICE_DIR
                # and passes it to the headless factory so $OFFICE_DIR / cwd
                # work without depending on _session_device_map.
                office_device_id=(data.get("office_device_id") or None),
                office_slug=(data.get("office_slug") or None),
            )
            db.add(task)
            db.flush()
            return self._scheduled_task_to_dict(task)

    def get_scheduled_task(
        self, task_id: uuid.UUID
    ) -> Optional[Dict[str, Any]]:
        """Get a single scheduled task by ID."""
        with self.get_db() as db:
            task = db.get(PgScheduledTask, task_id)
            if task is None:
                return None
            return self._scheduled_task_to_dict(task)

    def list_scheduled_tasks_by_agent(
        self, agent_id: uuid.UUID, enabled_only: bool = False
    ) -> List[Dict[str, Any]]:
        """List all scheduled tasks for an agent."""
        with self.get_db() as db:
            stmt = (
                select(PgScheduledTask)
                .where(PgScheduledTask.agent_id == agent_id)
                .order_by(PgScheduledTask.created_at)
            )
            if enabled_only:
                stmt = stmt.where(PgScheduledTask.is_enabled == True)
            tasks = db.execute(stmt).scalars().all()
            return [self._scheduled_task_to_dict(t) for t in tasks]

    def update_scheduled_task(
        self, task_id: uuid.UUID, data: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """Partial update of a scheduled task.

        Automatically recomputes ``next_run_at`` when the cron expression
        or enabled state changes.
        """
        with self.get_db() as db:
            task = db.get(PgScheduledTask, task_id)
            if task is None:
                return None

            updatable = [
                "name", "description", "cron_expression", "timezone",
                "instruction", "is_enabled", "delete_after_run",
            ]
            for field in updatable:
                if field in data:
                    setattr(task, field, data[field])

            # Recompute next_run_at if schedule or enabled state changed
            if "cron_expression" in data or "is_enabled" in data:
                if task.is_enabled:
                    from croniter import croniter
                    if not croniter.is_valid(task.cron_expression):
                        raise ValueError(
                            f"Invalid cron expression: {task.cron_expression}"
                        )
                    cron = croniter(task.cron_expression, datetime.utcnow())
                    task.next_run_at = cron.get_next(datetime)
                else:
                    task.next_run_at = None

            task.updated_at = datetime.utcnow()
            db.flush()
            return self._scheduled_task_to_dict(task)

    def delete_scheduled_task(self, task_id: uuid.UUID) -> bool:
        """Delete a scheduled task (cascades to run history)."""
        with self.get_db() as db:
            task = db.get(PgScheduledTask, task_id)
            if task is None:
                return False
            db.delete(task)
            return True

    def get_due_tasks(
        self, now: Optional[datetime] = None
    ) -> List[Dict[str, Any]]:
        """Find all enabled tasks whose next_run_at <= now and not running.

        Used by the ScheduledTaskDaemon to discover work.
        """
        if now is None:
            now = datetime.utcnow()
        with self.get_db() as db:
            stmt = (
                select(PgScheduledTask)
                .where(PgScheduledTask.is_enabled == True)
                .where(PgScheduledTask.next_run_at <= now)
                .where(PgScheduledTask.running_since == None)
                .order_by(PgScheduledTask.next_run_at)
            )
            tasks = db.execute(stmt).scalars().all()
            return [self._scheduled_task_to_dict(t) for t in tasks]

    def mark_task_running(self, task_id: uuid.UUID) -> bool:
        """Mark a task as currently running (optimistic lock).

        Returns False if the task is already running or not found.
        """
        with self.get_db() as db:
            task = db.get(PgScheduledTask, task_id)
            if task is None or task.running_since is not None:
                return False
            task.running_since = datetime.utcnow()
            db.flush()
            return True

    def mark_task_completed(
        self,
        task_id: uuid.UUID,
        status: str,
        error: Optional[str] = None,
        duration_ms: Optional[int] = None,
        result_summary: Optional[str] = None,
        agent_session_id: Optional[uuid.UUID] = None,
    ) -> Optional[Dict[str, Any]]:
        """Record a task run result, update state, compute next run.

        Creates a ``PgScheduledTaskRun`` record, resets the running lock,
        and applies OpenClaw-inspired logic: consecutive error tracking,
        delete-after-run for one-shot tasks, and next-run computation.
        """
        with self.get_db() as db:
            task = db.get(PgScheduledTask, task_id)
            if task is None:
                return None

            now = datetime.utcnow()

            # Record run history
            run = PgScheduledTaskRun(
                task_id=task_id,
                started_at=task.running_since or now,
                completed_at=now,
                duration_ms=duration_ms,
                status=status,
                error_message=error,
                result_summary=result_summary,
                agent_session_id=agent_session_id,
            )
            db.add(run)

            # Update task state
            task.running_since = None
            task.last_run_at = now
            task.last_run_status = status
            task.last_error = error if status == "error" else None
            task.last_duration_ms = duration_ms

            if status == "ok":
                task.consecutive_errors = 0
            elif status == "error":
                task.consecutive_errors = (task.consecutive_errors or 0) + 1

            # Compute next run or disable if one-shot
            if task.delete_after_run:
                task.is_enabled = False
                task.next_run_at = None
            elif task.is_enabled:
                from croniter import croniter
                cron = croniter(task.cron_expression, now)
                task.next_run_at = cron.get_next(datetime)

            task.updated_at = now
            db.flush()
            return self._scheduled_task_to_dict(task)

    def get_task_run_history(
        self, task_id: uuid.UUID, limit: int = 20
    ) -> List[Dict[str, Any]]:
        """Get execution history for a task, most recent first."""
        with self.get_db() as db:
            runs = db.execute(
                select(PgScheduledTaskRun)
                .where(PgScheduledTaskRun.task_id == task_id)
                .order_by(PgScheduledTaskRun.started_at.desc())
                .limit(limit)
            ).scalars().all()
            return [self._task_run_to_dict(r) for r in runs]

    # ==================================================================
    # SERIALIZATION HELPERS
    # ==================================================================
    @staticmethod
    def _agent_to_dict(
        agent: PgAgent, include_skills: bool = False
    ) -> Dict[str, Any]:
        d = {
            "id": str(agent.id),
            "name": agent.name,
            "description": agent.description,
            "soul_text": agent.soul_text,
            "model_name": agent.model_name,
            "thinking_tokens": agent.thinking_tokens,
            "routing_config": agent.routing_config,
            "tool_config": agent.tool_config or {},
            "mcp_config": agent.mcp_config,
            # Identity metadata (from OpenClaw IDENTITY.md concept)
            "identity": {
                "name": agent.identity_name,
                "emoji": agent.identity_emoji,
                "avatar": agent.identity_avatar,
                "creature": agent.identity_creature,
                "vibe": agent.identity_vibe,
            },
            # Bootstrap context files
            "bootstrap_prompt_md": agent.bootstrap_prompt_md,
            "bootstrap_user_md": agent.bootstrap_user_md,
            "onboarding_completed": agent.onboarding_completed,
            # Additional bootstrap files (ported from OpenClaw's workspace.ts)
            "heartbeat_md": agent.heartbeat_md,
            "agents_md": agent.agents_md,
            "tools_md": agent.tools_md,
            # Headless wake instructions (OpenClaw BOOTSTRAP.md parity)
            "headless_wake_md": agent.headless_wake_md,
            # Ownership / lifecycle
            "owner_id": agent.owner_id,
            "is_active": agent.is_active,
            "created_at": agent.created_at.isoformat() if agent.created_at else None,
            "updated_at": agent.updated_at.isoformat() if agent.updated_at else None,
        }
        if include_skills:
            d["skills"] = [
                AgentManager._skill_to_dict(s) for s in (agent.skills or [])
            ]
        return d

    @staticmethod
    def _skill_to_dict(skill: PgSkill) -> Dict[str, Any]:
        return {
            "id": str(skill.id),
            "agent_id": str(skill.agent_id),
            "name": skill.name,
            "description": skill.description,
            "skill_text": skill.skill_text,
            "is_enabled": skill.is_enabled,
            # OpenClaw-compatible metadata (ported from types.ts)
            "metadata": skill.skill_metadata,
            "invocation_policy": skill.invocation_policy,
            "created_at": skill.created_at.isoformat() if skill.created_at else None,
            "updated_at": skill.updated_at.isoformat() if skill.updated_at else None,
        }

    @staticmethod
    def _agent_session_to_dict(session: PgAgentSession) -> Dict[str, Any]:
        return {
            "id": str(session.id),
            "agent_id": str(session.agent_id),
            "device_id": session.device_id,
            "workspace_dir": session.workspace_dir,
            "workspace_state": session.workspace_state,
            "created_at": session.created_at.isoformat() if session.created_at else None,
        }

    @staticmethod
    def _agent_message_to_dict(message: PgAgentMessage) -> Dict[str, Any]:
        return {
            "id": str(message.id),
            "session_id": str(message.session_id),
            "role": message.role,
            "content": message.content,
            "event_type": message.event_type,
            "event_payload": message.event_payload,
            "timestamp": message.timestamp.isoformat() if message.timestamp else None,
        }

    @staticmethod
    def _scheduled_task_to_dict(task: PgScheduledTask) -> Dict[str, Any]:
        return {
            "id": str(task.id),
            "agent_id": str(task.agent_id),
            "name": task.name,
            "description": task.description,
            "cron_expression": task.cron_expression,
            "timezone": task.timezone,
            "instruction": task.instruction,
            "is_enabled": task.is_enabled,
            "delete_after_run": task.delete_after_run,
            "next_run_at": task.next_run_at.isoformat() if task.next_run_at else None,
            "last_run_at": task.last_run_at.isoformat() if task.last_run_at else None,
            "last_run_status": task.last_run_status,
            "last_error": task.last_error,
            "last_duration_ms": task.last_duration_ms,
            "consecutive_errors": task.consecutive_errors,
            "running_since": task.running_since.isoformat() if task.running_since else None,
            "created_at": task.created_at.isoformat() if task.created_at else None,
            "updated_at": task.updated_at.isoformat() if task.updated_at else None,
            # Office context (optional; NULL on tasks created before this column landed)
            "office_device_id": task.office_device_id,
            "office_slug": task.office_slug,
        }

    @staticmethod
    def _task_run_to_dict(run: PgScheduledTaskRun) -> Dict[str, Any]:
        return {
            "id": str(run.id),
            "task_id": str(run.task_id),
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            "duration_ms": run.duration_ms,
            "status": run.status,
            "error_message": run.error_message,
            "result_summary": run.result_summary,
            "agent_session_id": str(run.agent_session_id) if run.agent_session_id else None,
        }

    # ── User Profile (Global USER.md — OpenClaw parity) ───────────────

    def get_user_profile(self, device_id: str) -> Optional[Dict[str, Any]]:
        """Get the global user profile for a device_id. Returns None if not found."""
        with self.get_db() as db:
            stmt = select(PgUserProfile).where(PgUserProfile.device_id == device_id)
            profile = db.execute(stmt).scalars().first()
            if profile is None:
                return None
            return self._user_profile_to_dict(profile)

    def upsert_user_profile(
        self, device_id: str, user_md: str, profile_data: Optional[Dict] = None,
        soul_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create or update the global user profile for a device_id."""
        with self.get_db() as db:
            stmt = select(PgUserProfile).where(PgUserProfile.device_id == device_id)
            profile = db.execute(stmt).scalars().first()
            if profile is None:
                profile = PgUserProfile(
                    device_id=device_id,
                    user_md=user_md,
                    soul_text=soul_text or "",
                    profile_data=profile_data or {},
                )
                db.add(profile)
            else:
                profile.user_md = user_md
                if soul_text is not None:
                    profile.soul_text = soul_text
                if profile_data is not None:
                    profile.profile_data = profile_data
                profile.updated_at = datetime.utcnow()
            db.flush()
            return self._user_profile_to_dict(profile)

    @staticmethod
    def _user_profile_to_dict(profile: PgUserProfile) -> Dict[str, Any]:
        return {
            "id": str(profile.id),
            "device_id": profile.device_id,
            "user_md": profile.user_md,
            "soul_text": profile.soul_text or "",
            "profile_data": profile.profile_data or {},
            "created_at": profile.created_at.isoformat() if profile.created_at else None,
            "updated_at": profile.updated_at.isoformat() if profile.updated_at else None,
        }

    # ==================================================================
    # WORKFLOW CRUD
    # ==================================================================
    def create_workflow(
        self,
        owner_id: str,
        name: str,
        definition: dict,
        description: Optional[str] = None,
        entry_point: Optional[str] = None,
        config: Optional[dict] = None,
        metadata: Optional[dict] = None,
    ) -> Dict[str, Any]:
        """Create a new workflow definition."""
        with self.get_db() as db:
            workflow = PgWorkflow(
                owner_id=owner_id,
                name=name,
                description=description,
                definition=definition,
                entry_point=entry_point,
                config=config,
                wf_metadata=metadata,
            )
            db.add(workflow)
            db.flush()
            return self._workflow_to_dict(workflow)

    def get_workflow(self, workflow_id) -> Optional[Dict[str, Any]]:
        """Get workflow by ID including execution count."""
        with self.get_db() as db:
            workflow = db.get(PgWorkflow, workflow_id)
            if workflow is None:
                return None
            d = self._workflow_to_dict(workflow)
            d["execution_count"] = db.execute(
                select(func.count(PgWorkflowExecution.id))
                .where(PgWorkflowExecution.workflow_id == workflow_id)
            ).scalar() or 0
            return d

    def list_workflows(self, owner_id: str) -> List[Dict[str, Any]]:
        """List all active workflows for an owner."""
        with self.get_db() as db:
            workflows = db.execute(
                select(PgWorkflow)
                .where(PgWorkflow.owner_id == owner_id)
                .where(PgWorkflow.is_active == True)
                .order_by(PgWorkflow.created_at.desc())
            ).scalars().all()
            return [self._workflow_to_dict(w) for w in workflows]

    def update_workflow(
        self, workflow_id, **updates
    ) -> Optional[Dict[str, Any]]:
        """Partial update of workflow fields (status, definition, config, etc.)."""
        with self.get_db() as db:
            workflow = db.get(PgWorkflow, workflow_id)
            if workflow is None:
                return None

            updatable = [
                "name", "description", "version", "definition",
                "entry_point", "status", "config", "is_active",
            ]
            for field in updatable:
                if field in updates:
                    setattr(workflow, field, updates[field])
            if "metadata" in updates:
                workflow.wf_metadata = updates["metadata"]

            workflow.updated_at = datetime.utcnow()
            db.flush()
            return self._workflow_to_dict(workflow)

    def delete_workflow(self, workflow_id) -> bool:
        """Soft delete (set is_active=False)."""
        with self.get_db() as db:
            workflow = db.get(PgWorkflow, workflow_id)
            if workflow is None:
                return False
            workflow.is_active = False
            workflow.updated_at = datetime.utcnow()
            db.flush()
            return True

    @staticmethod
    def _workflow_to_dict(workflow: PgWorkflow) -> Dict[str, Any]:
        return {
            "id": str(workflow.id),
            "owner_id": workflow.owner_id,
            "name": workflow.name,
            "description": workflow.description,
            "version": workflow.version,
            "definition": workflow.definition,
            "entry_point": workflow.entry_point,
            "status": workflow.status,
            "metadata": workflow.wf_metadata,
            "config": workflow.config,
            "is_active": workflow.is_active,
            "created_at": workflow.created_at.isoformat() if workflow.created_at else None,
            "updated_at": workflow.updated_at.isoformat() if workflow.updated_at else None,
        }

    # ==================================================================
    # WORKFLOW EXECUTION CRUD
    # ==================================================================
    def create_workflow_execution(
        self,
        workflow_id,
        execution_id: str,
        input_data: Optional[dict] = None,
        thread_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a new execution record."""
        with self.get_db() as db:
            execution = PgWorkflowExecution(
                workflow_id=workflow_id,
                execution_id=execution_id,
                input_data=input_data,
                thread_id=thread_id,
            )
            db.add(execution)
            db.flush()
            return self._workflow_execution_to_dict(execution)

    def update_workflow_execution(
        self, execution_id: str, **updates
    ) -> Optional[Dict[str, Any]]:
        """Update execution (status, output_data, metrics, current_agent, etc.)."""
        with self.get_db() as db:
            execution = db.execute(
                select(PgWorkflowExecution)
                .where(PgWorkflowExecution.execution_id == execution_id)
            ).scalar_one_or_none()
            if execution is None:
                return None

            updatable = [
                "status", "output_data", "current_agent", "agents_involved",
                "parent_stack", "metrics", "events", "error_message",
                "completed_at", "duration_ms",
            ]
            for field in updatable:
                if field in updates:
                    setattr(execution, field, updates[field])

            db.flush()
            return self._workflow_execution_to_dict(execution)

    def list_workflow_executions(
        self, workflow_id, limit: int = 20
    ) -> List[Dict[str, Any]]:
        """List executions for a workflow, most recent first."""
        with self.get_db() as db:
            executions = db.execute(
                select(PgWorkflowExecution)
                .where(PgWorkflowExecution.workflow_id == workflow_id)
                .order_by(PgWorkflowExecution.started_at.desc())
                .limit(limit)
            ).scalars().all()
            return [self._workflow_execution_to_dict(e) for e in executions]

    def get_workflow_execution(
        self, execution_id: str
    ) -> Optional[Dict[str, Any]]:
        """Get single execution by execution_id."""
        with self.get_db() as db:
            execution = db.execute(
                select(PgWorkflowExecution)
                .where(PgWorkflowExecution.execution_id == execution_id)
            ).scalar_one_or_none()
            if execution is None:
                return None
            return self._workflow_execution_to_dict(execution)

    @staticmethod
    def _workflow_execution_to_dict(
        execution: PgWorkflowExecution,
    ) -> Dict[str, Any]:
        return {
            "id": str(execution.id),
            "workflow_id": str(execution.workflow_id),
            "execution_id": execution.execution_id,
            "status": execution.status,
            "input_data": execution.input_data,
            "output_data": execution.output_data,
            "current_agent": execution.current_agent,
            "agents_involved": execution.agents_involved,
            "parent_stack": execution.parent_stack,
            "metrics": execution.metrics,
            "events": execution.events,
            "error_message": execution.error_message,
            "thread_id": execution.thread_id,
            "started_at": execution.started_at.isoformat() if execution.started_at else None,
            "completed_at": execution.completed_at.isoformat() if execution.completed_at else None,
            "duration_ms": execution.duration_ms,
        }

    # ==================================================================
    # SUBAGENT RUN CRUD
    # ==================================================================
    def create_subagent_run(
        self,
        run_id: str,
        parent_session_id: str,
        task: str,
        label: Optional[str] = None,
        mode: str = "run",
        spawn_depth: int = 0,
        cleanup_policy: str = "delete",
        agent_name: Optional[str] = None,
        agent_id=None,
        spawned_by: Optional[str] = None,
        run_timeout_seconds: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a new subagent run record."""
        with self.get_db() as db:
            run = PgSubagentRun(
                run_id=run_id,
                parent_session_id=parent_session_id,
                task=task,
                label=label,
                mode=mode,
                spawn_depth=spawn_depth,
                cleanup_policy=cleanup_policy,
                agent_name=agent_name,
                agent_id=agent_id,
                spawned_by=spawned_by,
                run_timeout_seconds=run_timeout_seconds,
            )
            db.add(run)
            db.flush()
            return self._subagent_run_to_dict(run)

    def update_subagent_run(
        self, run_id: str, **updates
    ) -> Optional[Dict[str, Any]]:
        """Update subagent run (status, result_summary, error_message, completed_at, duration_ms)."""
        with self.get_db() as db:
            run = db.execute(
                select(PgSubagentRun)
                .where(PgSubagentRun.run_id == run_id)
            ).scalar_one_or_none()
            if run is None:
                return None

            updatable = [
                "status", "result_summary", "error_message",
                "child_session_id", "started_at", "completed_at",
                "duration_ms", "run_metadata",
            ]
            for field in updatable:
                if field in updates:
                    setattr(run, field, updates[field])

            db.flush()
            return self._subagent_run_to_dict(run)

    def list_subagent_runs(
        self, parent_session_id: str
    ) -> List[Dict[str, Any]]:
        """List all subagent runs for a parent session."""
        with self.get_db() as db:
            runs = db.execute(
                select(PgSubagentRun)
                .where(PgSubagentRun.parent_session_id == parent_session_id)
                .order_by(PgSubagentRun.created_at.desc())
            ).scalars().all()
            return [self._subagent_run_to_dict(r) for r in runs]

    def get_subagent_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        """Get single run by run_id."""
        with self.get_db() as db:
            run = db.execute(
                select(PgSubagentRun)
                .where(PgSubagentRun.run_id == run_id)
            ).scalar_one_or_none()
            if run is None:
                return None
            return self._subagent_run_to_dict(run)

    @staticmethod
    def _subagent_run_to_dict(run: PgSubagentRun) -> Dict[str, Any]:
        return {
            "id": str(run.id),
            "run_id": run.run_id,
            "parent_session_id": run.parent_session_id,
            "child_session_id": run.child_session_id,
            "spawned_by": run.spawned_by,
            "spawn_depth": run.spawn_depth,
            "agent_name": run.agent_name,
            "agent_id": str(run.agent_id) if run.agent_id else None,
            "task": run.task,
            "label": run.label,
            "mode": run.mode,
            "cleanup_policy": run.cleanup_policy,
            "status": run.status,
            "result_summary": run.result_summary,
            "error_message": run.error_message,
            "run_timeout_seconds": run.run_timeout_seconds,
            "created_at": run.created_at.isoformat() if run.created_at else None,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            "duration_ms": run.duration_ms,
            "run_metadata": run.run_metadata,
        }
