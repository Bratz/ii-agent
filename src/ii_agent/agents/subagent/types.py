"""Sub-agent data types — matches OpenClaw's sub-agent lifecycle model.

OpenClaw equivalent: subagent-registry.ts SubagentRunRecord
"""

from __future__ import annotations

import enum
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# ── Depth & concurrency limits (matching OpenClaw defaults) ──────────
MAX_SPAWN_DEPTH = 8
MAX_CHILDREN_PER_PARENT = 5


class SubagentStatus(str, enum.Enum):
    """Lifecycle states for a sub-agent run.

    OpenClaw equivalent: SubagentRunState
    """
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class SubagentRun:
    """Tracks a single sub-agent execution.

    OpenClaw equivalent: SubagentRunRecord in subagent-registry.ts
    """
    id: str                                  # uuid4 string (run ID)
    parent_session_id: str                   # parent's session UUID
    task: str                                # task instruction
    status: SubagentStatus = SubagentStatus.PENDING
    depth: int = 0                           # spawn depth (0 = top-level)
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    result: Optional[str] = None             # final output from child
    error: Optional[str] = None              # error message if failed
    cleanup_policy: str = "delete"           # "delete" or "keep"
    label: Optional[str] = None              # optional label
    run_timeout_seconds: Optional[float] = None  # max runtime before auto-abort
    mode: str = "run"                            # "run" (one-shot) or "session" (persistent)
    stream_to: str = "none"                      # "none" or "parent" (real-time event streaming)
    # Runtime reference (not serialized) — used for cancellation
    _agent_ref: Optional[Any] = field(default=None, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for LLM tool output / frontend display."""
        return {
            "id": self.id,
            "parent_session_id": self.parent_session_id,
            "task": self.task[:200] + ("..." if len(self.task) > 200 else ""),
            "status": self.status.value,
            "depth": self.depth,
            "label": self.label,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "has_result": self.result is not None,
            "has_error": self.error is not None,
            "cleanup_policy": self.cleanup_policy,
            "run_timeout_seconds": self.run_timeout_seconds,
            "mode": self.mode,
            "stream_to": self.stream_to,
        }
