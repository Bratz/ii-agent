from pydantic import BaseModel, Field
from typing import Any, Literal, Optional
import enum


class EventStream(str, enum.Enum):
    """Event stream categories — matches OpenClaw's 4-stream model.

    Consumers can filter by stream to only receive events they care about.
    """
    LIFECYCLE = "lifecycle"   # agent start/end, connection, initialization
    ASSISTANT = "assistant"   # text output (full + delta)
    TOOL = "tool"             # tool_call, tool_result, approval
    ERROR = "error"           # errors and warnings


class EventType(str, enum.Enum):
    CONNECTION_ESTABLISHED = "connection_established"
    AGENT_INITIALIZED = "agent_initialized"
    WORKSPACE_INFO = "workspace_info"
    PROCESSING = "processing"
    AGENT_THINKING = "agent_thinking"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    AGENT_RESPONSE = "agent_response"
    AGENT_RESPONSE_INTERRUPTED = "agent_response_interrupted"
    STREAM_COMPLETE = "stream_complete"
    ERROR = "error"
    SYSTEM = "system"
    PONG = "pong"
    UPLOAD_SUCCESS = "upload_success"
    BROWSER_USE = "browser_use"
    FILE_EDIT = "file_edit"
    USER_MESSAGE = "user_message"
    PROMPT_GENERATED = "prompt_generated"
    # ── A2UI v0.9 ────────────────────────────────────────────────────────────
    A2UI_SURFACE = "a2ui_surface"
    A2UI_ACTION = "a2ui_action"
    # ── Command Approval (OpenClaw Gap 2) ────────────────────────────────
    APPROVAL_REQUIRED = "approval_required"
    APPROVAL_RESPONSE = "approval_response"
    # ── Sub-Agent Spawning (OpenClaw sessions_spawn) ──────────────────
    SUBAGENT_SPAWNED = "subagent_spawned"
    SUBAGENT_COMPLETED = "subagent_completed"
    # ── Inter-Agent Messaging (OpenClaw sessions_send) ──────────────
    INTER_AGENT_MESSAGE = "inter_agent_message"
    # ── Cron / Scheduled Tasks (OpenClaw cron equivalent) ────────────
    CRON_TASK_FIRED = "cron_task_fired"
    # ── Canvas / A2UI Extended (eval, snapshot) ────────────────────
    A2UI_EVAL = "a2ui_eval"
    A2UI_SNAPSHOT_REQUEST = "a2ui_snapshot_request"
    A2UI_SNAPSHOT_RESPONSE = "a2ui_snapshot_response"
    # ── @mention agent discovery ───────────────────────────────────────
    ACTIVE_SESSIONS = "active_sessions"
    # ── Text streaming (progressive assistant output) ──────────────
    TEXT_DELTA = "text_delta"


# Map each EventType to its stream category
_EVENT_STREAM_MAP: dict[EventType, EventStream] = {
    # Lifecycle
    EventType.CONNECTION_ESTABLISHED: EventStream.LIFECYCLE,
    EventType.AGENT_INITIALIZED: EventStream.LIFECYCLE,
    EventType.PROCESSING: EventStream.LIFECYCLE,
    EventType.STREAM_COMPLETE: EventStream.LIFECYCLE,
    EventType.SUBAGENT_SPAWNED: EventStream.LIFECYCLE,
    EventType.SUBAGENT_COMPLETED: EventStream.LIFECYCLE,
    EventType.ACTIVE_SESSIONS: EventStream.LIFECYCLE,
    EventType.CRON_TASK_FIRED: EventStream.LIFECYCLE,
    EventType.PONG: EventStream.LIFECYCLE,
    # Assistant
    EventType.AGENT_THINKING: EventStream.ASSISTANT,
    EventType.AGENT_RESPONSE: EventStream.ASSISTANT,
    EventType.AGENT_RESPONSE_INTERRUPTED: EventStream.ASSISTANT,
    EventType.TEXT_DELTA: EventStream.ASSISTANT,
    EventType.USER_MESSAGE: EventStream.ASSISTANT,
    EventType.INTER_AGENT_MESSAGE: EventStream.ASSISTANT,
    # Tool
    EventType.TOOL_CALL: EventStream.TOOL,
    EventType.TOOL_RESULT: EventStream.TOOL,
    EventType.APPROVAL_REQUIRED: EventStream.TOOL,
    EventType.APPROVAL_RESPONSE: EventStream.TOOL,
    EventType.BROWSER_USE: EventStream.TOOL,
    EventType.FILE_EDIT: EventStream.TOOL,
    EventType.A2UI_SURFACE: EventStream.TOOL,
    EventType.A2UI_ACTION: EventStream.TOOL,
    EventType.A2UI_EVAL: EventStream.TOOL,
    EventType.A2UI_SNAPSHOT_REQUEST: EventStream.TOOL,
    EventType.A2UI_SNAPSHOT_RESPONSE: EventStream.TOOL,
    # Error
    EventType.ERROR: EventStream.ERROR,
}


def get_event_stream(event_type: EventType) -> EventStream:
    """Return the stream category for a given event type."""
    return _EVENT_STREAM_MAP.get(event_type, EventStream.LIFECYCLE)


class RealtimeEvent(BaseModel):
    type: EventType
    content: dict[str, Any]
    stream: Optional[EventStream] = None
    seq: Optional[int] = None

    def model_post_init(self, __context: Any) -> None:
        """Auto-populate stream from type if not explicitly set."""
        if self.stream is None:
            self.stream = get_event_stream(self.type)
