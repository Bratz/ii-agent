"""PostgreSQL ORM models for the memory persistence layer.

All tables live in the ``memory`` schema inside ``spinedb``.
Uses PostgreSQL-native UUID, JSONB and pgvector Vector types.
"""

import os
import uuid
from datetime import datetime, timedelta
from sqlalchemy import (
    Column,
    String,
    Text,
    DateTime,
    Float,
    Boolean,
    Integer,
    ForeignKey,
    UniqueConstraint,
    Index,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship, declarative_base

# pgvector integration — graceful fallback if not installed
try:
    from pgvector.sqlalchemy import Vector

    PGVECTOR_AVAILABLE = True
except ImportError:
    Vector = None
    PGVECTOR_AVAILABLE = False

EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIMENSION", "1536"))

Base = declarative_base()

SCHEMA = "memory"
TABLE_ARGS = {"schema": SCHEMA}

# Agent definitions live in the ``spinedb`` schema
SPINEDB_SCHEMA = "spinedb"
SPINEDB_TABLE_ARGS = {"schema": SPINEDB_SCHEMA}

# Workspace state version (ported from OpenClaw's WORKSPACE_STATE_VERSION)
WORKSPACE_STATE_VERSION = 1


# ---------------------------------------------------------------------------
# 1. Sessions
# ---------------------------------------------------------------------------
class PgSession(Base):
    """Session lifecycle with TTL support."""

    __tablename__ = "sessions"
    __table_args__ = TABLE_ARGS

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_dir = Column(String(1024), nullable=True)
    device_id = Column(String(256), nullable=True, index=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    last_active_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at = Column(
        DateTime, nullable=False, default=lambda: datetime.utcnow() + timedelta(hours=24)
    )
    is_expired = Column(Boolean, nullable=False, default=False)
    metadata_json = Column(JSONB, nullable=False, server_default="{}")

    # relationships
    events = relationship("PgEvent", back_populates="session", cascade="all, delete-orphan")
    messages = relationship(
        "PgConversationMessage", back_populates="session", cascade="all, delete-orphan"
    )
    episodic_memories = relationship(
        "PgEpisodicMemory", back_populates="session", cascade="all, delete-orphan"
    )
    working_state = relationship(
        "PgWorkingSessionState", back_populates="session", cascade="all, delete-orphan", uselist=False
    )
    context_summaries = relationship(
        "PgContextSummary", back_populates="session", cascade="all, delete-orphan"
    )


# ---------------------------------------------------------------------------
# 2. Events (replaces SQLite event table)
# ---------------------------------------------------------------------------
class PgEvent(Base):
    """Persisted ii-agent RealtimeEvent with JSONB payload."""

    __tablename__ = "events"
    __table_args__ = TABLE_ARGS

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey(f"{SCHEMA}.sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    timestamp = Column(DateTime, nullable=False, default=datetime.utcnow)
    event_type = Column(String(128), nullable=False, index=True)
    event_payload = Column(JSONB, nullable=False, server_default="{}")

    session = relationship("PgSession", back_populates="events")


# ---------------------------------------------------------------------------
# 3. Conversation Messages
# ---------------------------------------------------------------------------
class PgConversationMessage(Base):
    """Short-term chat history per session."""

    __tablename__ = "conversation_messages"
    __table_args__ = (
        Index("idx_conv_msg_session_ts", "session_id", "timestamp"),
        TABLE_ARGS,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey(f"{SCHEMA}.sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    role = Column(String(32), nullable=False)  # user | assistant | system
    content = Column(Text, nullable=False)
    metadata_json = Column(JSONB, nullable=False, server_default="{}")
    timestamp = Column(DateTime, nullable=False, default=datetime.utcnow)

    session = relationship("PgSession", back_populates="messages")


# ---------------------------------------------------------------------------
# 4. Episodic Memories (pgvector embeddings)
# ---------------------------------------------------------------------------
class PgEpisodicMemory(Base):
    """Embedding-indexed episodic memories for similarity search."""

    __tablename__ = "episodic_memories"
    __table_args__ = TABLE_ARGS

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey(f"{SCHEMA}.sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    content = Column(Text, nullable=False)
    metadata_json = Column(JSONB, nullable=False, server_default="{}")
    timestamp = Column(DateTime, nullable=False, default=datetime.utcnow)

    # pgvector column — created only when the extension is available
    if PGVECTOR_AVAILABLE:
        embedding = Column(Vector(EMBEDDING_DIM), nullable=True)
    else:
        embedding = Column(Text, nullable=True)  # fallback: store as JSON string

    session = relationship("PgSession", back_populates="episodic_memories")


# ---------------------------------------------------------------------------
# 5. Working Session State (JSONB blob + scratchpad)
# ---------------------------------------------------------------------------
class PgWorkingSessionState(Base):
    """JSONB session state and SimpleMemoryTool scratchpad."""

    __tablename__ = "working_session_state"
    __table_args__ = TABLE_ARGS

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey(f"{SCHEMA}.sessions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    state_json = Column(JSONB, nullable=False, server_default="{}")
    scratchpad = Column(Text, nullable=False, server_default="")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    session = relationship("PgSession", back_populates="working_state")


# ---------------------------------------------------------------------------
# 6. Long-Term Memory (cross-session, keyed by device_id)
# ---------------------------------------------------------------------------
class PgLongTermMemory(Base):
    """Cross-session knowledge keyed by device_id + key."""

    __tablename__ = "long_term_memory"
    __table_args__ = (
        UniqueConstraint("device_id", "key", name="uq_ltm_device_key"),
        TABLE_ARGS,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    device_id = Column(String(256), nullable=False, index=True)
    key = Column(String(512), nullable=False)
    value = Column(JSONB, nullable=False, server_default="{}")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


# ---------------------------------------------------------------------------
# 7. Context Summaries
# ---------------------------------------------------------------------------
class PgContextSummary(Base):
    """Persisted LLM-generated conversation summaries for session resume."""

    __tablename__ = "context_summaries"
    __table_args__ = (
        Index("idx_ctx_summary_session_ts", "session_id", "timestamp"),
        TABLE_ARGS,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey(f"{SCHEMA}.sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    summary_text = Column(Text, nullable=False)
    event_count = Column(Integer, nullable=False, default=0)
    metadata_json = Column(JSONB, nullable=False, server_default="{}")
    timestamp = Column(DateTime, nullable=False, default=datetime.utcnow)

    session = relationship("PgSession", back_populates="context_summaries")


# ===========================================================================
# SPINEDB SCHEMA — Agent Definitions & Skills (OpenClaw-inspired)
# ===========================================================================

# ---------------------------------------------------------------------------
# 8. Agent Definitions (SOUL + model config + tool config)
# ---------------------------------------------------------------------------
class PgAgent(Base):
    """Persisted agent definition with SOUL personality and model configuration.

    Stores the agent's identity (SOUL markdown), model selection, tool
    category toggles, and optional MCP/banking configuration.  Skills
    (instruction playbooks matching OpenClaw's SKILL.md) are stored in
    :class:`PgSkill` with a foreign-key relationship.

    Identity fields (ported from OpenClaw's IDENTITY.md concept):
    - ``identity_name``: Display name (may differ from ``name``)
    - ``identity_emoji``: Signature emoji (e.g. 🏦, 🔬)
    - ``identity_avatar``: URL or data URI for avatar image
    - ``identity_creature``: What kind of entity (e.g. "Banking Specialist")
    - ``identity_vibe``: Communication style (e.g. "Professional", "Warm")

    Bootstrap context files (adapted from OpenClaw's 8-file hierarchy):
    - ``bootstrap_prompt_md``: BOOTSTRAP.md — ephemeral first-run onboarding script
    - ``bootstrap_user_md``: USER.md — information about the human user
    - ``onboarding_completed``: True after first conversation completes bootstrap
    """

    __tablename__ = "agent"
    __table_args__ = SPINEDB_TABLE_ARGS

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    soul_text = Column(Text, nullable=False, server_default="")

    # Model configuration
    model_name = Column(String(255), nullable=False)
    thinking_tokens = Column(Integer, nullable=False, default=0, server_default="0")

    # Intelligent routing (optional)
    routing_config = Column(JSONB, nullable=True)

    # Tool category toggles (which tool groups are enabled)
    tool_config = Column(JSONB, nullable=False, server_default="{}")

    # Banking / MCP configuration (when banking tool is enabled)
    mcp_config = Column(JSONB, nullable=True)

    # ── Identity metadata (ported from OpenClaw's IDENTITY.md) ──────────
    identity_name = Column(String(100), nullable=True)       # Display name
    identity_emoji = Column(String(10), nullable=True)       # Signature emoji
    identity_avatar = Column(Text, nullable=True)            # URL or data URI
    identity_creature = Column(String(100), nullable=True)   # "AI Assistant" / "Banking Specialist"
    identity_vibe = Column(String(100), nullable=True)       # "Professional" / "Warm" / "Sharp"

    # ── Bootstrap context files (adapted from OpenClaw's hierarchy) ─────
    bootstrap_prompt_md = Column(Text, nullable=True)        # BOOTSTRAP.md (ephemeral first-run)
    bootstrap_user_md = Column(Text, nullable=True)          # USER.md (human user info)
    onboarding_completed = Column(Boolean, nullable=False, default=False, server_default="false")

    # ── Additional bootstrap files (ported from OpenClaw's workspace.ts) ──
    # Matches DEFAULT_HEARTBEAT_FILENAME / DEFAULT_AGENTS_FILENAME /
    # DEFAULT_TOOLS_FILENAME from OpenClaw src/agents/workspace.ts:25-32
    heartbeat_md = Column(Text, nullable=True)               # HEARTBEAT.md — periodic check instructions
    agents_md = Column(Text, nullable=True)                  # AGENTS.md — available agents reference
    tools_md = Column(Text, nullable=True)                   # TOOLS.md — tool usage guidance

    # Custom per-agent headless wake instructions (OpenClaw BOOTSTRAP.md parity)
    headless_wake_md = Column(Text, nullable=True)

    # Owner (device_id for now)
    owner_id = Column(String(255), nullable=False, index=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    # relationships
    skills = relationship("PgSkill", back_populates="agent", cascade="all, delete-orphan")
    agent_sessions = relationship(
        "PgAgentSession", back_populates="agent", cascade="all, delete-orphan"
    )
    scheduled_tasks = relationship(
        "PgScheduledTask", back_populates="agent", cascade="all, delete-orphan"
    )


# ---------------------------------------------------------------------------
# 9. Skills — Instruction Playbooks (matches OpenClaw's SKILL.md)
# ---------------------------------------------------------------------------
class PgSkill(Base):
    """Instruction playbook for an agent, matching OpenClaw's SKILL.md pattern.

    Each skill contains markdown instructions that tell the agent HOW to
    perform a specific task (e.g. "how to use GitHub API", "how to query
    banking APIs").  Skills are injected into the system prompt at runtime.

    The ``skill_metadata`` (DB column: ``metadata``) JSONB stores OpenClaw-compatible metadata
    (ported from ``OpenClawSkillMetadata`` in types.ts):
    - ``always`` (bool): Always include this skill regardless of eligibility
    - ``skillKey`` (str): Unique identifier for config lookups
    - ``primaryEnv`` (str): Primary environment variable name
    - ``os`` (list[str]): Allowed OS platforms (darwin, linux, windows)
    - ``requires.bins`` (list[str]): Required binaries (ALL must be present)
    - ``requires.anyBins`` (list[str]): Required binaries (ANY must be present)
    - ``requires.env`` (list[str]): Required environment variables
    - ``requires.config`` (list[str]): Required config paths
    - ``install`` (list[dict]): Install specs (brew/node/go/uv/download)

    The ``invocation_policy`` JSONB column stores invocation control
    (ported from ``SkillInvocationPolicy`` in types.ts):
    - ``userInvocable`` (bool): Can user directly invoke this skill
    - ``disableModelInvocation`` (bool): Prevent model from auto-invoking
    """

    __tablename__ = "skill"
    __table_args__ = (
        Index("idx_skill_agent_id", "agent_id"),
        SPINEDB_TABLE_ARGS,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_id = Column(
        UUID(as_uuid=True),
        ForeignKey(f"{SPINEDB_SCHEMA}.agent.id", ondelete="CASCADE"),
        nullable=False,
    )
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    skill_text = Column(Text, nullable=False, server_default="")
    is_enabled = Column(Boolean, nullable=False, default=True, server_default="true")

    # OpenClaw-compatible metadata — ported from OpenClawSkillMetadata (types.ts)
    # Stores: always, skillKey, primaryEnv, os, requires, install
    # NOTE: Column name in DB is "metadata" but Python attr is "skill_metadata"
    # because "metadata" is reserved by SQLAlchemy Declarative API.
    skill_metadata = Column("metadata", JSONB, nullable=True)

    # Invocation policy — ported from SkillInvocationPolicy (types.ts)
    # Stores: userInvocable, disableModelInvocation
    invocation_policy = Column(JSONB, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    agent = relationship("PgAgent", back_populates="skills")


# ---------------------------------------------------------------------------
# 10. Agent Sessions (conversation sessions tied to an agent)
# ---------------------------------------------------------------------------
class PgAgentSession(Base):
    """Conversation session tied to a specific agent definition.

    Links a chat session to the agent config that was used, enabling
    session history per agent.
    """

    __tablename__ = "agent_session"
    __table_args__ = (
        Index("idx_agent_session_agent_id", "agent_id"),
        SPINEDB_TABLE_ARGS,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_id = Column(
        UUID(as_uuid=True),
        ForeignKey(f"{SPINEDB_SCHEMA}.agent.id", ondelete="CASCADE"),
        nullable=False,
    )
    device_id = Column(String(255), nullable=True)
    workspace_dir = Column(String(1024), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    # Workspace state tracking (ported from OpenClaw's .openclaw/workspace-state.json)
    # Structure: {
    #   "version": 1,
    #   "bootstrapSeededAt": "ISO-timestamp",
    #   "onboardingCompletedAt": "ISO-timestamp",
    #   "lastHeartbeatAt": "ISO-timestamp",
    #   "heartbeatCount": 0,
    #   "lastCronRunAt": "ISO-timestamp"
    # }
    workspace_state = Column(JSONB, nullable=True)

    agent = relationship("PgAgent", back_populates="agent_sessions")
    messages = relationship(
        "PgAgentMessage", back_populates="agent_session", cascade="all, delete-orphan"
    )


# ---------------------------------------------------------------------------
# 11. Agent Messages (individual messages within an agent session)
# ---------------------------------------------------------------------------
class PgAgentMessage(Base):
    """Individual message within an agent session."""

    __tablename__ = "agent_message"
    __table_args__ = (
        Index("idx_agent_msg_session_id", "session_id"),
        Index("idx_agent_msg_session_ts", "session_id", "timestamp"),
        SPINEDB_TABLE_ARGS,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey(f"{SPINEDB_SCHEMA}.agent_session.id", ondelete="CASCADE"),
        nullable=False,
    )
    role = Column(String(20), nullable=False)  # user, assistant, system, tool
    content = Column(Text, nullable=True)
    event_type = Column(String(50), nullable=False)
    event_payload = Column(JSONB, nullable=True)
    timestamp = Column(DateTime, nullable=False, default=datetime.utcnow)

    agent_session = relationship("PgAgentSession", back_populates="messages")


# ---------------------------------------------------------------------------
# 12. Scheduled Tasks — Cron-like recurring agent execution
# ---------------------------------------------------------------------------
class PgScheduledTask(Base):
    """Scheduled/cron task tied to an agent definition.

    Simplified adaptation of OpenClaw's CronJob (src/cron/types.ts),
    supporting cron-expression schedules for autonomous agent behaviors
    like compliance checks, report generation, and balance monitoring.

    Execution state columns (next_run_at, running_since, consecutive_errors)
    are denormalized for efficient polling by the ScheduledTaskDaemon.
    """

    __tablename__ = "scheduled_task"
    __table_args__ = (
        Index("idx_sched_task_agent_id", "agent_id"),
        Index("idx_sched_task_next_run", "next_run_at"),
        SPINEDB_TABLE_ARGS,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_id = Column(
        UUID(as_uuid=True),
        ForeignKey(f"{SPINEDB_SCHEMA}.agent.id", ondelete="CASCADE"),
        nullable=False,
    )
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)

    # Schedule configuration
    cron_expression = Column(String(100), nullable=False)  # "0 9 * * 1-5"
    timezone = Column(String(100), nullable=True, server_default="'UTC'")

    # Office context (optional). When set, the daemon resolves the office's
    # absolute path and passes it to the headless factory as `office_dir`,
    # which makes `$OFFICE_DIR` and bash `cwd` resolve correctly without
    # depending on `_session_device_map` (which is only populated by the
    # WebSocket handler). See ARCHITECTURE.md "scheduled-task office context"
    # and lessons.md #9. Following OpenClaw's pattern of carrying explicit
    # workspace identity on the cron-job row.
    office_device_id = Column(String(64), nullable=True)
    office_slug = Column(String(255), nullable=True)

    # Task payload — the instruction the agent will execute
    instruction = Column(Text, nullable=False)

    # Lifecycle
    is_enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    delete_after_run = Column(Boolean, nullable=False, default=False, server_default="false")

    # Execution state (denormalized for fast scheduling queries)
    next_run_at = Column(DateTime, nullable=True)
    last_run_at = Column(DateTime, nullable=True)
    last_run_status = Column(String(20), nullable=True)       # "ok" | "error" | "skipped"
    last_error = Column(Text, nullable=True)
    last_duration_ms = Column(Integer, nullable=True)
    consecutive_errors = Column(Integer, nullable=False, default=0, server_default="0")
    running_since = Column(DateTime, nullable=True)           # Non-null = currently running

    # Audit
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    agent = relationship("PgAgent", back_populates="scheduled_tasks")
    run_history = relationship(
        "PgScheduledTaskRun", back_populates="task", cascade="all, delete-orphan"
    )


# ---------------------------------------------------------------------------
# 13. Scheduled Task Runs — Execution history
# ---------------------------------------------------------------------------
class PgScheduledTaskRun(Base):
    """Individual execution record for a scheduled task.

    Stores the outcome of each cron run for audit and debugging.
    Matches OpenClaw's CronRunOutcome concept from src/cron/types.ts.
    """

    __tablename__ = "scheduled_task_run"
    __table_args__ = (
        Index("idx_sched_run_task_id", "task_id"),
        Index("idx_sched_run_started_at", "started_at"),
        SPINEDB_TABLE_ARGS,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id = Column(
        UUID(as_uuid=True),
        ForeignKey(f"{SPINEDB_SCHEMA}.scheduled_task.id", ondelete="CASCADE"),
        nullable=False,
    )

    started_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
    duration_ms = Column(Integer, nullable=True)

    status = Column(String(20), nullable=False)  # "ok" | "error" | "skipped"
    error_message = Column(Text, nullable=True)
    result_summary = Column(Text, nullable=True)  # Agent's output summary (truncated)

    # Link to the agent session created for this run
    agent_session_id = Column(UUID(as_uuid=True), nullable=True)

    task = relationship("PgScheduledTask", back_populates="run_history")


# ── Global User Profile (OpenClaw USER.md parity) ─────────────────────
# One row per device_id.  Shared across all agents owned by the user.
class PgUserProfile(Base):
    __tablename__ = "user_profile"
    __table_args__ = (
        UniqueConstraint("device_id", name="uq_user_profile_device_id"),
        {"schema": SPINEDB_SCHEMA},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    device_id = Column(String(255), nullable=False, index=True)
    user_md = Column(Text, nullable=True)           # Generated USER.md markdown
    soul_text = Column(Text, nullable=True)          # SOUL.md — workspace-level personality/tone (OpenClaw pattern)
    profile_data = Column(JSONB, server_default="{}")  # Structured form fields (JSON)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


# ---------------------------------------------------------------------------
# 16. Workflows — Persisted multi-agent workflow definitions
# ---------------------------------------------------------------------------
class PgWorkflow(Base):
    """Persisted workflow definition with runtime state.

    Matches OpenClaw's session persistence for multi-agent workflows.
    Stores the full WorkflowDefinition (agents, edges, entry_point) as JSONB
    so workflows survive server restarts.
    """

    __tablename__ = "workflow"
    __table_args__ = (
        Index("idx_workflow_owner_id", "owner_id"),
        SPINEDB_TABLE_ARGS,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id = Column(String(255), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    version = Column(String(50), nullable=True, server_default="'1.0'")

    # Full workflow definition (agents, edges, entry_point, metadata)
    definition = Column(JSONB, nullable=False, server_default="{}")
    entry_point = Column(String(255), nullable=True)

    # Runtime state
    status = Column(String(20), nullable=False, server_default="'initializing'")
    wf_metadata = Column(JSONB, nullable=True)
    config = Column(JSONB, nullable=True)

    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    executions = relationship(
        "PgWorkflowExecution", back_populates="workflow", cascade="all, delete-orphan"
    )


# ---------------------------------------------------------------------------
# 17. Workflow Executions — Individual execution records
# ---------------------------------------------------------------------------
class PgWorkflowExecution(Base):
    """Individual execution record for a workflow run."""

    __tablename__ = "workflow_execution"
    __table_args__ = (
        Index("idx_wf_exec_workflow_id", "workflow_id"),
        Index("idx_wf_exec_started_at", "started_at"),
        SPINEDB_TABLE_ARGS,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workflow_id = Column(
        UUID(as_uuid=True),
        ForeignKey(f"{SPINEDB_SCHEMA}.workflow.id", ondelete="CASCADE"),
        nullable=False,
    )
    execution_id = Column(String(255), nullable=False, unique=True)

    status = Column(String(20), nullable=False, server_default="'running'")
    input_data = Column(JSONB, nullable=True)
    output_data = Column(JSONB, nullable=True)
    current_agent = Column(String(255), nullable=True)
    agents_involved = Column(JSONB, nullable=True)
    parent_stack = Column(JSONB, nullable=True)
    metrics = Column(JSONB, nullable=True)
    events = Column(JSONB, nullable=True)
    error_message = Column(Text, nullable=True)
    thread_id = Column(String(255), nullable=True)

    started_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
    duration_ms = Column(Integer, nullable=True)

    workflow = relationship("PgWorkflow", back_populates="executions")


# ---------------------------------------------------------------------------
# 18. Subagent Runs — Execution tracking (matches OpenClaw's runs.json)
# ---------------------------------------------------------------------------
class PgSubagentRun(Base):
    """Subagent execution record matching OpenClaw's SubagentRunRecord."""

    __tablename__ = "subagent_run"
    __table_args__ = (
        Index("idx_subagent_run_parent", "parent_session_id"),
        Index("idx_subagent_run_status", "status"),
        SPINEDB_TABLE_ARGS,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id = Column(String(255), nullable=False, unique=True)
    parent_session_id = Column(String(255), nullable=False)
    child_session_id = Column(String(255), nullable=True)
    spawned_by = Column(String(255), nullable=True)
    spawn_depth = Column(Integer, nullable=False, default=0, server_default="0")

    agent_name = Column(String(255), nullable=True)
    agent_id = Column(UUID(as_uuid=True), nullable=True)
    task = Column(Text, nullable=False)
    label = Column(String(255), nullable=True)
    mode = Column(String(20), nullable=False, server_default="'run'")
    cleanup_policy = Column(String(20), nullable=False, server_default="'delete'")

    status = Column(String(20), nullable=False, server_default="'pending'")
    result_summary = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    run_timeout_seconds = Column(Integer, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    run_metadata = Column(JSONB, nullable=True)


# ---------------------------------------------------------------------------
# Approvals — banking-grade audit trail for request_approval invocations
# ---------------------------------------------------------------------------
class PgApproval(Base):
    """One row per request_approval invocation, lifecycle tracked.

    Captures both the request payload (action_description, command,
    risk_level) and the resolution (status, decided_by, decided_at).
    Best-effort writes — DB failures do not break the agent runtime path.
    """

    __tablename__ = "approvals"
    __table_args__ = (
        Index(
            "idx_approvals_device_office_requested",
            "device_id",
            "office_slug",
            "requested_at",
        ),
        Index("idx_approvals_status", "status"),
        TABLE_ARGS,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    approval_id = Column(String(64), nullable=False, unique=True)

    device_id = Column(String(256), nullable=False)
    office_slug = Column(String(255), nullable=True)
    agent_id = Column(UUID(as_uuid=True), nullable=True)
    agent_name = Column(String(255), nullable=True)
    session_id = Column(UUID(as_uuid=True), nullable=True)

    action_description = Column(Text, nullable=False)
    command = Column(Text, nullable=True)
    risk_level = Column(String(20), nullable=True)

    # pending / approved / approved_always / denied / timed_out / auto_allowlist / auto_full
    status = Column(String(20), nullable=False)
    decided_by = Column(String(255), nullable=True)
    # ui / allowlist / ask_fallback / timeout
    decision_source = Column(String(20), nullable=True)

    requested_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    decided_at = Column(DateTime, nullable=True)

    bus_key = Column(String(512), nullable=True)


# ---------------------------------------------------------------------------
# Approval allowlist — persisted allow-always patterns per device
# ---------------------------------------------------------------------------
class PgApprovalAllowlist(Base):
    """Per-device allow-always patterns. Loaded into ApprovalAllowlist at
    ws_server startup and on first cache miss for a device.

    Matches the in-memory contract: pattern is the normalised command
    prefix (lowercased, args stripped, capped at 200) and matches() checks
    startswith() against any active pattern for the same device.
    """

    __tablename__ = "approval_allowlist"
    __table_args__ = (
        UniqueConstraint("device_id", "pattern", name="uq_approval_allowlist_device_pattern"),
        Index("idx_approval_allowlist_device_active", "device_id", "is_active"),
        TABLE_ARGS,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    device_id = Column(String(256), nullable=False)
    pattern = Column(String(200), nullable=False)
    original_command = Column(Text, nullable=True)
    added_by = Column(String(255), nullable=True)
    # ui / ask_fallback / migration
    source = Column(String(20), nullable=False, default="ui")
    source_approval_id = Column(String(64), nullable=True)
    added_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    is_active = Column(Boolean, nullable=False, default=True)
    revoked_at = Column(DateTime, nullable=True)
    revoked_by = Column(String(255), nullable=True)
