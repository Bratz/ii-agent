"""Command Approval Tool — OpenClaw parity.

Three-tier approval system (matches OpenClaw):
  - **allow-once**: approve this specific request
  - **allow-always**: approve and remember the pattern for future requests
  - **deny**: reject the request

Two delivery modes:
  - **Bus mode** (SSE/Office): emits via RunEventBus, blocks on threading.Event
  - **WebSocket mode** (legacy): emits via message_queue, polls dict every 0.5s

Matches OpenClaw's ``exec.approval.request`` → ``exec.approval.waitDecision``
pattern.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from typing import Any, Dict, List, Optional, Set

from src.ii_agent.core.event import RealtimeEvent, EventType
from src.ii_agent.tools.base import LLMTool, ToolImplOutput

logger = logging.getLogger(__name__)

APPROVAL_TIMEOUT_SECONDS = 300  # 5-minute timeout (OpenClaw default is 30 min)


class ApprovalAllowlist:
    """Per-device allow-always patterns with DB-backed persistence.

    Used to be a process-global ``Set[str]`` that lost everything on
    restart. Now scoped per device_id with lazy DB loading:

      - First ``matches(device_id, command)`` for a device hydrates the
        cache from ``memory.approval_allowlist`` (active rows only).
      - ``add(device_id, command, ...)`` writes to DB AND the cache.
      - DB failures degrade to in-memory-only (warn + continue) — the
        runtime check must never block on Postgres.

    The cache keeps the hot path off the DB and matches the previous
    process-singleton semantics within a single ws_server process.

    Backwards-compat: ``add(command)`` and ``matches(command)`` without a
    device_id fall through to a sentinel ``"_global"`` device so legacy
    callers (e.g. WebSocket-mode ApprovalTool) keep working unchanged.
    """

    _LEGACY_DEVICE = "_global"

    def __init__(self) -> None:
        # device_id → set of normalised patterns
        self._patterns: Dict[str, Set[str]] = {}
        # Which devices have been hydrated from DB this session
        self._loaded: Set[str] = set()

    # ── public surface ────────────────────────────────────────────────

    def add(
        self,
        command: str,
        *,
        device_id: Optional[str] = None,
        added_by: Optional[str] = None,
        source: str = "ui",
        source_approval_id: Optional[str] = None,
    ) -> None:
        """Add a command pattern to the allowlist (memory + DB)."""
        key = self._normalize(command)
        if not key:
            return
        dev = device_id or self._LEGACY_DEVICE
        self._ensure_loaded(dev)
        self._patterns.setdefault(dev, set()).add(key)
        logger.info("Allowlist: added pattern '%s' for device=%s", key, dev)
        # Persist (best-effort).
        if device_id:
            try:
                self._persist(
                    device_id=device_id,
                    pattern=key,
                    original_command=command,
                    added_by=added_by,
                    source=source,
                    source_approval_id=source_approval_id,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Allowlist: DB persist failed for '%s': %s", key, exc)

    def matches(self, command: str, *, device_id: Optional[str] = None) -> bool:
        """Check if a command matches any allowlisted pattern for this device."""
        key = self._normalize(command)
        if not key:
            return False
        dev = device_id or self._LEGACY_DEVICE
        self._ensure_loaded(dev)
        patterns = self._patterns.get(dev, set())
        return any(key.startswith(p) for p in patterns)

    @staticmethod
    def _normalize(command: str) -> str:
        """Normalize command for matching: strip args, lowercase."""
        cmd = command.strip()
        first_line = cmd.split("\n")[0].strip()
        base = re.split(r'\s+--?\w', first_line)[0].strip().lower()
        return base[:200]

    @property
    def patterns(self) -> List[str]:
        """All patterns across all devices, sorted. Used by legacy callers /
        introspection — most code should ask via matches() instead."""
        out: Set[str] = set()
        for s in self._patterns.values():
            out |= s
        return sorted(out)

    # ── DB plumbing (best-effort) ─────────────────────────────────────

    def _ensure_loaded(self, device_id: str) -> None:
        """Lazy-load active patterns for a device on first touch."""
        if device_id in self._loaded:
            return
        # Mark loaded BEFORE the query so a DB failure doesn't cause us to
        # hammer Postgres on every matches() call for the same device.
        self._loaded.add(device_id)
        if device_id == self._LEGACY_DEVICE:
            return  # legacy sentinel has no DB rows
        try:
            from src.ii_agent.db.connection import get_session_factory
            from src.ii_agent.db.pg_models import PgApprovalAllowlist

            with get_session_factory()() as session:
                rows = (
                    session.query(PgApprovalAllowlist.pattern)
                    .filter(
                        PgApprovalAllowlist.device_id == device_id,
                        PgApprovalAllowlist.is_active == True,  # noqa: E712
                    )
                    .all()
                )
            bucket = self._patterns.setdefault(device_id, set())
            for (pat,) in rows:
                if pat:
                    bucket.add(pat)
            if rows:
                logger.info(
                    "Allowlist: hydrated %d patterns from DB for device=%s",
                    len(rows), device_id,
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Allowlist: DB load failed for device=%s: %s", device_id, exc)

    def _persist(
        self,
        *,
        device_id: str,
        pattern: str,
        original_command: Optional[str],
        added_by: Optional[str],
        source: str,
        source_approval_id: Optional[str],
    ) -> None:
        """INSERT a new row (or revive a soft-deleted one). Idempotent."""
        from src.ii_agent.db.connection import get_session_factory
        from src.ii_agent.db.pg_models import PgApprovalAllowlist

        with get_session_factory()() as session:
            existing = (
                session.query(PgApprovalAllowlist)
                .filter(
                    PgApprovalAllowlist.device_id == device_id,
                    PgApprovalAllowlist.pattern == pattern,
                )
                .first()
            )
            if existing is None:
                session.add(PgApprovalAllowlist(
                    device_id=device_id,
                    pattern=pattern,
                    original_command=original_command,
                    added_by=added_by,
                    source=source,
                    source_approval_id=source_approval_id,
                ))
            elif not existing.is_active:
                # Revive soft-deleted row so re-adding doesn't fail the
                # unique constraint AND we keep the original audit trail.
                existing.is_active = True
                existing.revoked_at = None
                existing.revoked_by = None
                existing.added_by = added_by or existing.added_by
                existing.source = source or existing.source
                existing.source_approval_id = source_approval_id or existing.source_approval_id
            # else: already active — no-op (idempotent)
            session.commit()


# Global allowlist instance — internally partitioned per device_id.
# Kept as a module-level singleton so all ApprovalTool instances in this
# process share the cache (matches the previous semantics).
_global_allowlist = ApprovalAllowlist()


class ApprovalTool(LLMTool):
    """Ask the human for approval before executing a sensitive action."""

    name = "request_approval"

    description = (
        "Request human approval before executing a sensitive or irreversible action. "
        "Use this before running shell commands, deleting files, modifying system "
        "config, or any operation the user might want to review first. "
        "The tool will pause execution until the user approves or denies."
    )

    input_schema = {
        "type": "object",
        "properties": {
            "action_description": {
                "type": "string",
                "description": "Clear description of what you want to do and why",
            },
            "command": {
                "type": "string",
                "description": "The exact command or action to execute (optional)",
            },
            "risk_level": {
                "type": "string",
                "enum": ["low", "medium", "high"],
                "description": "Risk level: low=reversible, medium=hard to undo, high=irreversible",
            },
        },
        "required": ["action_description"],
    }

    def __init__(self, message_queue: Optional[asyncio.Queue] = None):
        self._queue = message_queue
        # Approval responses are stored here by the WebSocket handler
        self._pending: Dict[str, Optional[bool]] = {}
        # RunEventBus — set by headless_factory wire_agent_tools when in SSE mode
        self._event_bus = None
        # askFallback policy (OpenClaw parity) — determines behavior when no
        # approver UI is connected or approval times out.
        #   "deny"      — block execution (default, safe)
        #   "full"      — auto-approve everything (for trusted background agents)
        #   "allowlist"  — auto-approve if command matches global allowlist
        self._ask_fallback: str = "deny"
        # Audit-trail context — wired by headless_factory at agent assembly
        # time. All optional; record_approval_request degrades gracefully if
        # any are missing.
        self._device_id: Optional[str] = None
        self._office_slug: Optional[str] = None
        self._agent_id: Optional[str] = None
        self._agent_name: Optional[str] = None
        self._session_id: Optional[str] = None

    def run_impl(
        self,
        tool_input: Dict[str, Any],
        message_history=None,
    ) -> ToolImplOutput:
        """Synchronous wrapper — emits approval event and waits for response.

        Two modes:
        - **Bus mode** (SSE/Office): emits via RunEventBus, blocks on
          ``bus.wait_approval()`` (threading.Event — no polling).
        - **WebSocket mode** (legacy): emits via message_queue, polls
          ``self._pending`` dict every 0.5s.
        """
        approval_id = str(uuid.uuid4())
        action_desc = tool_input.get("action_description", "")
        command = tool_input.get("command", "")
        risk_level = tool_input.get("risk_level", "medium")

        approval_content = {
            "approval_id": approval_id,
            "action_description": action_desc,
            "command": command,
            "risk_level": risk_level,
        }

        # Audit-trail helpers (best-effort, swallow DB errors).
        from src.ii_agent.db.approvals import (
            record_approval_request,
            record_approval_decision,
        )
        _audit_ctx = dict(
            approval_id=approval_id,
            device_id=self._device_id or "unknown",
            office_slug=self._office_slug,
            agent_id=self._agent_id,
            agent_name=self._agent_name,
            session_id=self._session_id,
            action_description=action_desc,
            command=command or None,
            risk_level=risk_level,
            bus_key=(
                f"{self._device_id}:{self._office_slug}"
                if self._device_id and self._office_slug else None
            ),
        )

        # ── Check allowlist first (allow-always patterns) ──
        if command and _global_allowlist.matches(command, device_id=self._device_id):
            logger.info("Approval auto-approved via allowlist: %s", command[:80])
            record_approval_request(
                **_audit_ctx,
                status="auto_allowlist",
                decision_source="allowlist",
                decided_by="system",
            )
            return ToolImplOutput(
                f"Approved (allowlisted): {action_desc}",
                "Auto-approved via allow-always",
                {"approved": True, "approval_id": approval_id, "allowlisted": True},
            )

        # ── askFallback policy — applies regardless of delivery mode ──
        # Previously these checks lived inside the `if self._event_bus is not
        # None:` branch, which meant a cron-fired or auto-waked agent with
        # ask_fallback="full" still hung on the legacy WebSocket-poll path.
        # Hoisting them here makes the policy authoritative: it fires whether
        # or not a human UI is connected.
        if self._ask_fallback == "full":
            logger.info("Approval auto-approved via askFallback=full: %s", action_desc[:80])
            record_approval_request(
                **_audit_ctx,
                status="auto_full",
                decision_source="ask_fallback",
                decided_by="system",
            )
            return ToolImplOutput(
                f"Approved (askFallback=full): {action_desc}",
                "Auto-approved by askFallback policy",
                {"approved": True, "approval_id": approval_id, "ask_fallback": True},
            )
        elif self._ask_fallback == "allowlist" and command and _global_allowlist.matches(command, device_id=self._device_id):
            logger.info("Approval auto-approved via askFallback=allowlist: %s", command[:80])
            record_approval_request(
                **_audit_ctx,
                status="auto_allowlist",
                decision_source="ask_fallback",
                decided_by="system",
            )
            return ToolImplOutput(
                f"Approved (allowlisted): {action_desc}",
                "Auto-approved via askFallback allowlist",
                {"approved": True, "approval_id": approval_id, "allowlisted": True, "ask_fallback": True},
            )

        # ── Bus mode (RunEventBus — SSE/Office path) ──
        if self._event_bus is not None:
            # Pending row — INSERT BEFORE the emit so the audit captures the
            # request even if the agent never gets a decision (crash, timeout).
            record_approval_request(**_audit_ctx)

            # Emit event through bus → SSE consumer yields it → frontend shows dialog
            self._event_bus.emit(RealtimeEvent(
                type=EventType.APPROVAL_REQUIRED,
                content=approval_content,
            ))
            # Block on threading.Event (no polling, instant wake on resolve)
            # Result can be: True (allow-once), False (deny), "always" (allow-always), None (timeout)
            result = self._event_bus.wait_approval(approval_id, timeout=APPROVAL_TIMEOUT_SECONDS)
            if result == "always" or result is True:
                if result == "always" and command:
                    # Persist to per-device allowlist. office_approval_response
                    # doesn't know the device when it sets the threading.Event
                    # result, so this is the canonical add site. decided_by is
                    # unknown here (the bus carries the decision, not the
                    # principal) — office_approval_response will UPDATE the
                    # related approvals row with the actual subject.
                    _global_allowlist.add(
                        command,
                        device_id=self._device_id,
                        added_by=None,
                        source="ui",
                        source_approval_id=approval_id,
                    )
                # Resolve the audit row. Note: office_approval_response also
                # writes this update from the POST handler with decided_by =
                # principal.subject — that path is the canonical one when a
                # human UI is connected. This fallback covers paths where the
                # tool resolved without going through the office endpoint
                # (e.g. WebSocket legacy mode, programmatic resolve).
                record_approval_decision(
                    approval_id=approval_id,
                    status="approved_always" if result == "always" else "approved",
                    decided_by=None,  # POST handler set it if it ran; otherwise unknown
                    decision_source="ui",
                )
                return ToolImplOutput(
                    f"Approved: {action_desc}",
                    "User approved the action" + (" (always)" if result == "always" else ""),
                    {"approved": True, "approval_id": approval_id, "allow_always": result == "always"},
                )
            elif result is False:
                record_approval_decision(
                    approval_id=approval_id,
                    status="denied",
                    decided_by=None,
                    decision_source="ui",
                )
                return ToolImplOutput(
                    f"Denied: {action_desc}. Do NOT proceed with this action.",
                    "User denied the action",
                    {"approved": False, "approval_id": approval_id},
                )
            else:
                record_approval_decision(
                    approval_id=approval_id,
                    status="timed_out",
                    decided_by=None,
                    decision_source="timeout",
                )
                return ToolImplOutput(
                    f"Approval timed out for: {action_desc}. Do NOT proceed.",
                    "Approval request timed out",
                    {"approved": False, "timed_out": True, "approval_id": approval_id},
                )

        # ── WebSocket mode (legacy — poll _pending dict) ──
        # INSERT pending audit row up-front so the request is visible to
        # operators (and to the dedup guard in sessions_send) even if this
        # path never resolves cleanly.  Previously the legacy branch wrote
        # nothing to memory.approvals, leaving cron-fired approvals with
        # no DB trace at all.
        record_approval_request(**_audit_ctx)

        self._pending[approval_id] = None

        if self._queue is not None:
            self._queue.put_nowait(RealtimeEvent(
                type=EventType.APPROVAL_REQUIRED,
                content=approval_content,
            ))

        start = time.time()
        while time.time() - start < APPROVAL_TIMEOUT_SECONDS:
            result = self._pending.get(approval_id)
            if result is not None:
                del self._pending[approval_id]
                if result:
                    record_approval_decision(
                        approval_id=approval_id,
                        status="approved",
                        decided_by=None,
                        decision_source="ui",
                    )
                    return ToolImplOutput(
                        f"Approved: {action_desc}",
                        "User approved the action",
                        {"approved": True, "approval_id": approval_id},
                    )
                else:
                    record_approval_decision(
                        approval_id=approval_id,
                        status="denied",
                        decided_by=None,
                        decision_source="ui",
                    )
                    return ToolImplOutput(
                        f"Denied: {action_desc}. Do NOT proceed with this action.",
                        "User denied the action",
                        {"approved": False, "approval_id": approval_id},
                    )
            time.sleep(0.5)

        self._pending.pop(approval_id, None)
        record_approval_decision(
            approval_id=approval_id,
            status="timed_out",
            decided_by=None,
            decision_source="timeout",
        )
        return ToolImplOutput(
            f"Approval timed out for: {action_desc}. Do NOT proceed.",
            "Approval request timed out",
            {"approved": False, "timed_out": True, "approval_id": approval_id},
        )
