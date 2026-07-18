"""
Office-chat router — extracted from ws_server.py during Phase 4.

Owns 3 routes (the office-chat triad — must extract together because they
share sticky-reply state via state._office_pending_reply and
state._active_office_buses):

  POST /api/office-chat              Synchronous group chat with chained @mention routing
  POST /api/office-approval-response Resume an awaiting-approval chain
  GET  /api/office-chat-stream       SSE streaming variant of office-chat

The triad reaches into multiple shared subsystems:
  * state._office_pending_reply       Sticky-reply target per office
  * state._active_office_buses        Per-office RunEventBus instances
  * state.session_to_agent (via session_registry)
  * deps._pending_reply_get/set/clear Sticky-reply lifecycle
  * deps._looks_like_awaiting_reply   Heuristic for end-of-turn approval ask
  * deps._chunk_text                  Word-boundary chunking for SSE deltas
  * deps._markdown_to_blocks          Markdown → PDF block parser (for drops)
  * deps._office_path                 Filesystem helper

Source line refs in pre-Phase-4 ws_server.py: 3791 (chat), 4084 (approval),
4120 (stream).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid

from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

# BFF spec P1 (C4/C9): Principal seam. NON-ENFORCING in P1 — with
# AUTH_LEGACY_FALLBACK on, an absent token yields a legacy_operator
# principal so the operator UI is byte-identical. P4 flips this strict.
from ..auth import require_principal as _resolve_principal, legacy_operator
from ..auth.principal import Principal, AuthError

from .. import state
# Mutable container — re-import by name; mutation reaches the same dict.
# Same pattern as Phase 1 module-level state (lessons.md #2).
from ..state import _active_office_buses
from ..deps import (
    _chunk_text,
    _get_agent_manager,
    _looks_like_awaiting_reply,
    _markdown_to_blocks,
    _office_path,
    _pending_reply_clear,
    _pending_reply_get,
    _pending_reply_set,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _has_bearer(request: Request) -> bool:
    """True iff the request carries an Authorization: Bearer ... header.

    Starlette's `Headers.get` is case-insensitive, so this works for
    `Authorization` and `authorization` alike.
    """
    return (request.headers.get("authorization") or "").strip().lower().startswith(
        "bearer "
    )


def _enforce_on_bearer() -> bool:
    """Hot-flippable: P2.c enforces on bearer by default; set
    AUTH_ENFORCE_ON_BEARER=false to revert to P1 silent-fallback
    behaviour without a code change."""
    import os as _os
    return _os.getenv("AUTH_ENFORCE_ON_BEARER", "true").strip().lower() in (
        "1", "true", "yes", "on",
    )


async def _principal_dep(request: Request) -> Principal:
    """BFF spec P2.c — conditional-enforce.

    Two-shape behaviour:
      * **No Authorization header**     → `legacy_operator` (operator UI
        unchanged; AUTH_LEGACY_FALLBACK default keeps this working).
      * **Bearer present and invalid**  → HTTP 401. No silent downgrade
        — this is the actual security property the boundary promises.
      * **Bearer present and valid**    → the verified `Principal`.

    Reversal: `AUTH_ENFORCE_ON_BEARER=false` flips this back to the P1
    behaviour (any failure → legacy_operator). Useful for emergency
    rollback; ws_server must be restarted for env to take effect.

    Defensive on unexpected (non-AuthError) exceptions: still 401's on
    bearer-present (the bug is in our auth code, not the customer's
    fault) but logs at ERROR so it's noisy. P4 removes the fallback
    branches entirely.
    """
    has_bearer = _has_bearer(request)
    try:
        return await _resolve_principal(request)
    except AuthError as _e:
        if has_bearer and _enforce_on_bearer():
            logger.warning("require_principal 401 (bearer invalid): %s", _e)
            raise HTTPException(status_code=401, detail="invalid token")
        # No bearer (operator UI) — legacy fallback is the documented seam.
        logger.warning("require_principal fell back (no bearer): %s", _e)
        return legacy_operator(None)
    except Exception as _e:
        # Unexpected — our bug. Still don't silently downgrade an
        # authenticated request to operator; surface as 401 with a noisy
        # ERROR log so it gets caught in observability.
        logger.error("require_principal unexpected error: %s", _e, exc_info=True)
        if has_bearer and _enforce_on_bearer():
            raise HTTPException(status_code=401, detail="auth error")
        return legacy_operator(None)



@router.post("/api/office-chat")
async def office_chat(request: Request, principal: Principal = Depends(_principal_dep)):
    """Office group chat with chained @mention routing between agents.

    When an agent's reply contains @agentname, the backend automatically
    routes to that agent and chains the replies — like a Telegram group
    where agents @mention each other.

    Returns a thread of messages, not a single reply.
    Max 5 chained turns to prevent runaway loops.
    """
    import asyncio
    import re as _re_mod
    from datetime import datetime as _dt_mod

    MAX_CHAIN = 8  # Max agent-to-agent @mention hops (6 agents + 2 buffer)

    try:
        body = await request.json()
        device_id = body.get("device_id", "")
        office_slug = body.get("office_slug", "")
        agent_name = body.get("agent_name", "")
        message = body.get("message", "")

        if not device_id or not agent_name or not message:
            raise HTTPException(status_code=400, detail="device_id, agent_name, and message required")

        # Load all agents for name resolution
        mgr = _get_agent_manager()
        db_agents = mgr.list_agents_by_owner(device_id)

        # Build name→agent lookup (both agent.name and identity.name)
        agent_lookup = {}
        for a in db_agents:
            name_lower = a.get("name", "").lower()
            identity_name = a.get("identity", {}).get("name", "")
            identity_lower = identity_name.lower() if identity_name else ""
            slug = name_lower.replace(" ", "")
            identity_slug = identity_lower.replace(" ", "")
            agent_lookup[name_lower] = a
            agent_lookup[slug] = a
            if identity_lower:
                agent_lookup[identity_lower] = a
                agent_lookup[identity_slug] = a

        def resolve_agent(name: str):
            """Resolve agent name to agent definition."""
            key = name.lower().strip()
            return agent_lookup.get(key)

        def detect_all_mentions(text: str):
            """Find ALL @agentname mentions in text.
            Returns list of (agent_def, mention_text) for each resolved agent.
            Strips trailing punctuation from mention tokens (e.g. @arjun, → arjun).
            """
            results = []
            seen_ids = set()
            for match in _re_mod.finditer(r'@([a-zA-Z][a-zA-Z0-9_-]*)', text):
                mention_token = match.group(1).lower().rstrip(".,;:!?)")
                agent_def = resolve_agent(mention_token)
                if agent_def and agent_def["id"] not in seen_ids:
                    seen_ids.add(agent_def["id"])
                    results.append((agent_def, match.group(0)))
            return results

        # Resolve first target agent
        target_def = resolve_agent(agent_name)
        if not target_def:
            raise HTTPException(status_code=404, detail=f"Agent '{agent_name}' not found")

        # Office context — DO NOT set os.environ["OFFICE_DIR"] here.
        # That mutation is process-wide and leaks to subsequent requests
        # (notably, scheduled-task runs that fire after this office-chat
        # completes inherit the stale OFFICE_DIR). Instead, the factory
        # writes device_id into _session_device_map below, and the bash
        # bridge sets `cwd` from there. See lessons.md #9 / #10.
        office_dir = _office_path(device_id, office_slug) if office_slug else None
        charter_text = ""
        board_text = ""
        if office_dir and office_dir.exists():
            charter_file = office_dir / "charter.md"
            if charter_file.exists():
                charter_text = charter_file.read_text(encoding="utf-8")[:3000]
            board_file = office_dir / "board.md"
            if board_file.exists():
                board_text = board_file.read_text(encoding="utf-8")[:2000]

        # Import factory
        from src.ii_agent.agents.headless_factory import HeadlessAgentFactory, run_agent_step
        factory = HeadlessAgentFactory(mgr)

        # Thread of messages (returned to frontend)
        thread = []

        # Track conversation context for chained agents
        conversation_so_far = f"User: {message}"

        # --- Chain loop: agent responds, if reply has @mention, route to next agent ---
        current_agent_def = target_def
        current_message = message
        agents_seen = set()  # prevent loops
        pending_mentions = []  # queued @mentions for subsequent chain turns

        for turn in range(MAX_CHAIN):
            agent_id = current_agent_def["id"]
            agent_display = current_agent_def.get("identity", {}).get("name", "") or current_agent_def.get("name", "")
            agent_emoji = current_agent_def.get("identity", {}).get("emoji", "🤖")

            # Prevent same agent responding twice in a chain
            if agent_id in agents_seen and turn > 0:
                logger.info("Office chat: breaking chain — %s already responded", agent_display)
                break
            agents_seen.add(agent_id)

            # Create headless agent with stable session ID for persistence
            import hashlib as _hashlib
            _stable_sid = _hashlib.sha256(f"{office_slug}:{agent_id}".encode()).hexdigest()[:8]
            agent, session_uuid = factory.create_headless_agent(
                agent_id=agent_id,
                run_kind="office_chat",
                context_mode="full",
                stable_session_id=_stable_sid,
                office_dir=office_dir,
                office_slug=office_slug,
                device_id=device_id,
            )

            # Set bash tool cwd to office directory so relative paths
            # like "log.md", "board.md" resolve correctly (matches
            # WebSocket path line 5396 behavior).
            if office_dir and office_dir.exists():
                for _t in getattr(agent, 'tools', []):
                    if hasattr(_t, 'workspace_root') and hasattr(_t, 'name') and _t.name == 'bash':
                        _t.workspace_root = office_dir.resolve()
                        logger.info("Office chat: set bash cwd to %s for %s", office_dir, agent_display)
                        break

            # OpenClaw-faithful: minimal instruction. See SSE branch comment.
            if turn == 0:
                instruction = (
                    f"[Office: {office_slug}]\n"
                    f"{current_message}"
                )
            else:
                _sender_name_2 = (target_def.get("identity", {}).get("name")
                                  or target_def.get("name", "the initiator"))
                instruction = (
                    f"[Office: {office_slug}] [From {_sender_name_2}]\n"
                    f"{current_message}"
                )

            # Run agent step
            _loop = asyncio.get_event_loop()
            logger.info("Office chat turn %d: %s processing (%d chars)", turn + 1, agent_display, len(current_message))

            reply = await _loop.run_in_executor(
                None,
                lambda a=agent, i=instruction: run_agent_step(a, i, timeout_seconds=300),
            )

            # Add to thread
            thread.append({
                "agent_name": agent_display,
                "agent_emoji": agent_emoji,
                "agent_id": agent_id,
                "text": reply,
                "turn": turn + 1,
            })

            # Log to office
            if office_dir and office_dir.exists():
                log_file = office_dir / "log.md"
                timestamp = _dt_mod.now().strftime("%H:%M")
                # Write a RICH log entry — this is the OpenClaw pattern:
                # downstream agents discover upstream work by reading log.md.
                # First line: timestamped header. Body: first ~1500 chars of reply.
                _reply_body = reply[:1500].rstrip()
                if len(reply) > 1500:
                    _reply_body += "\n... [truncated — see drops/ or office_memory/ for full details]"
                with open(log_file, "a", encoding="utf-8") as f:
                    f.write(f"\n[{timestamp}] **{agent_display}** (turn {turn + 1}):\n{_reply_body}\n")

            # Track chain progress minimally — only agent names + short summary.
            # OpenClaw pattern: full reply lives in log.md, not in conversation_so_far.
            conversation_so_far += f"\n{agent_display}: {reply[:200]}"

            # Check if reply contains @mentions for other agents
            mentioned_agents = detect_all_mentions(reply)
            # Filter out self-mentions and already-seen agents
            new_mentions = [
                (adef, mtxt) for adef, mtxt in mentioned_agents
                if adef["id"] != agent_id and adef["id"] not in agents_seen
            ]
            if new_mentions:
                # Chain to the FIRST new mention; remaining will be chained in subsequent turns
                next_agent_def, mention_text = new_mentions[0]
                _ident = (next_agent_def.get("identity") or {}).get("name")
                if _ident in (None, "None", ""):
                    _ident = next_agent_def.get("name") or "agent"
                next_name = _ident
                logger.info("Office chat: %s mentioned %s (and %d others), chaining to %s...",
                            agent_display, mention_text,
                            len(new_mentions) - 1, next_name)

                # Queue remaining mentions for future turns
                for remaining_def, remaining_txt in new_mentions[1:]:
                    r_name = remaining_def.get("identity", {}).get("name", remaining_def.get("name", ""))
                    logger.info("Office chat: queuing %s for next chain turn", r_name)

                current_agent_def = next_agent_def
                current_message = f"{agent_display} said: {reply}"

                # Store remaining mentions to chain after the first one completes
                pending_mentions = new_mentions[1:]
            elif pending_mentions:
                # No new mentions in reply, but we have queued mentions from a previous turn
                # Skip agents we've already seen (prevents duplicates)
                while pending_mentions:
                    next_agent_def, mention_text = pending_mentions.pop(0)
                    if next_agent_def["id"] not in agents_seen:
                        break
                    skip_name = next_agent_def.get("identity", {}).get("name", next_agent_def.get("name", ""))
                    logger.info("Office chat: skipping queued %s (already responded)", skip_name)
                else:
                    # All queued mentions were already seen — chain ends
                    break
                _ident = (next_agent_def.get("identity") or {}).get("name")
                if _ident in (None, "None", ""):
                    _ident = next_agent_def.get("name") or "agent"
                next_name = _ident
                logger.info("Office chat: chaining to queued mention %s", next_name)
                current_agent_def = next_agent_def
                current_message = f"The team is doing a health check. {conversation_so_far}\n\nPlease provide your status update."
            else:
                # No @mentions and no queued mentions — chain ends
                break

        return {
            "thread": thread,
            "reply": thread[-1]["text"] if thread else "No response",
            "agent_name": thread[-1]["agent_name"] if thread else agent_name,
            "turns": len(thread),
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Office chat error: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# ======================================================================
# OFFICE CHAT — JARVIS Streaming Mode (SSE)
# Each agent's response streams to the frontend as it completes.
# ======================================================================

from starlette.responses import StreamingResponse


@router.post("/api/office-approval-response")
async def office_approval_response(request: Request, principal: Principal = Depends(_principal_dep)):
    """Receive approval/denial from the Office chat frontend.

    The Office SSE path emits ``approval_required`` events via RunEventBus.
    The frontend shows a dialog and POSTs the user's decision here.
    We resolve the approval on the bus so the blocked tool call can continue.
    """
    body = await request.json()
    approval_id = body.get("approval_id", "")
    decision_raw = body.get("decision", body.get("approved", False))
    device_id = body.get("device_id", "")
    office_slug = body.get("office_slug", "")

    # Normalize decision: True | False | "always"
    if decision_raw == "always":
        decision = "always"
    elif decision_raw in (True, "true", "allow-once", "allow_once"):
        decision = True
    else:
        decision = False

    _bus_key = f"{device_id}:{office_slug}"
    _bus = _active_office_buses.get(_bus_key)

    resolved = _bus.resolve_approval(approval_id, decision) if _bus is not None else False
    if not resolved:
        # No live bus (headless/scheduled run) or the waiter already expired.
        # Fall back to the persisted pending row so headless approvals recorded
        # by the bridge can still be resolved from /api/approvals. Audit-only:
        # the agent's run has already ended without performing the action.
        _has_pending = False
        try:
            from src.ii_agent.db.connection import get_session_factory
            from src.ii_agent.db.pg_models import PgApproval
            with get_session_factory()() as _s:
                _has_pending = (
                    _s.query(PgApproval)
                    .filter(
                        PgApproval.approval_id == approval_id,
                        PgApproval.status == "pending",
                    )
                    .first()
                ) is not None
        except Exception as exc:  # noqa: BLE001
            logger.warning("Office approval: pending-row lookup failed (%s): %s", approval_id, exc)
        if not _has_pending:
            logger.warning("Office approval: no active bus or pending row for %s (%s)", approval_id, _bus_key)
            return JSONResponse({"status": "not_found", "approval_id": approval_id}, status_code=404)

    # Audit-trail write — UPDATE the pending row with the decision. This is
    # the canonical decided_by/decided_at write path; the ApprovalTool's
    # post-resolve UPDATE in approval_tool.py is a fallback for non-office
    # callers. Best-effort: failures here must not affect the agent's
    # continuation (the threading.Event has already been set above).
    try:
        from src.ii_agent.db.approvals import record_approval_decision
        _status = (
            "approved_always" if decision == "always"
            else "approved" if decision is True
            else "denied"
        )
        record_approval_decision(
            approval_id=approval_id,
            status=_status,
            decided_by=str(getattr(principal, "subject", "") or "legacy_operator"),
            decision_source="ui",
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Office approval audit write failed (approval_id=%s): %s", approval_id, exc)

    return JSONResponse({
        "status": "ok" if resolved else "recorded",
        "approval_id": approval_id,
        "decision": str(decision),
    })


# ── Approvals audit-trail read API ──────────────────────────────────
#
# Returns the most-recent approval rows for a (device_id, office_slug)
# scope. Backs the Workbench "Approvals" tab. Filters on `status` are
# optional and accept the same vocabulary that the writer uses:
#   pending / approved / approved_always / denied / timed_out /
#   auto_allowlist / auto_full
#
# Auth: same `_principal_dep` as the rest of office_chat.py.

@router.get("/api/offices/{device_id}/{office_slug}/approvals")
async def office_approvals_list(
    device_id: str,
    office_slug: str,
    request: Request,
    principal: Principal = Depends(_principal_dep),
):
    """Return recent approval audit rows for this office, newest first."""
    limit_raw = request.query_params.get("limit", "50")
    try:
        limit = max(1, min(500, int(limit_raw)))
    except (TypeError, ValueError):
        limit = 50
    status_filter = request.query_params.get("status") or None

    try:
        from src.ii_agent.db.connection import get_session_factory
        from src.ii_agent.db.pg_models import PgApproval

        with get_session_factory()() as session:
            q = (
                session.query(PgApproval)
                .filter(
                    PgApproval.device_id == device_id,
                    PgApproval.office_slug == office_slug,
                )
            )
            if status_filter:
                q = q.filter(PgApproval.status == status_filter)
            rows = q.order_by(PgApproval.requested_at.desc()).limit(limit).all()

            def _row(r):
                return {
                    "id": str(r.id),
                    "approval_id": r.approval_id,
                    "agent_name": r.agent_name,
                    "agent_id": str(r.agent_id) if r.agent_id else None,
                    "session_id": str(r.session_id) if r.session_id else None,
                    "action_description": r.action_description,
                    "command": r.command,
                    "risk_level": r.risk_level,
                    "status": r.status,
                    "decided_by": r.decided_by,
                    "decision_source": r.decision_source,
                    "requested_at": r.requested_at.isoformat() if r.requested_at else None,
                    "decided_at": r.decided_at.isoformat() if r.decided_at else None,
                }

            return JSONResponse({
                "approvals": [_row(r) for r in rows],
                "count": len(rows),
                "limit": limit,
                "status_filter": status_filter,
            })
    except Exception as exc:  # noqa: BLE001
        # Audit reads must degrade gracefully — return empty list with a
        # warning rather than 500ing the Workbench tab.
        logger.warning("office_approvals_list failed (%s/%s): %s", device_id, office_slug, exc)
        return JSONResponse({
            "approvals": [],
            "count": 0,
            "limit": limit,
            "status_filter": status_filter,
            "error": "audit_read_failed",
        })


# Operator-driven "new session" reset for one office.
#
# What it does (both layers):
#   1. Drops the office bus's backfill ring buffer so future /live
#      subscribers don't replay this turn's events. Returns the bus' next
#      event id as a floor; the frontend uses it to ignore any historical
#      event whose id is <= floor.
#   2. Deletes the .pi-session directory inside each agent's stable
#      workspace_dir so the NEXT spawn of that agent's pi-runner starts
#      a fresh Pi conversation (no continueRecent). Best-effort per
#      agent — locked files / missing dirs are logged and skipped.
#
# Idempotent: calling twice in a row is fine. Does NOT delete the agent's
# memory.md, drops/, charter, board, decisions, or any office artifacts.
# Only the per-turn conversation state and the in-memory event backfill.

@router.post("/api/offices/{device_id}/{office_slug}/new-session")
async def office_new_session(
    device_id: str,
    office_slug: str,
    request: Request,
    principal: Principal = Depends(_principal_dep),
):
    """Reset the chat surface + Pi conversation memory for this office."""
    from pathlib import Path
    from src.ii_agent.server.event_bus import get_office_bus

    # ── Layer 1: drop the bus backfill, capture floor event id ──
    floor_event_id = 0
    try:
        bus = get_office_bus()
        if hasattr(bus, "clear_office_buffer"):
            floor_event_id = bus.clear_office_buffer(device_id, office_slug)
    except Exception as exc:  # noqa: BLE001
        logger.warning("new-session: bus clear failed (%s/%s): %s", device_id, office_slug, exc)

    # ── Layer 2: walk each agent's stable workspace_dir and drop pi-session ──
    # Roster comes from office.json; agent_ids are UUIDs.
    agents_reset: list[str] = []
    agent_errors: list[dict] = []
    try:
        office_dir = _office_path(device_id, office_slug)
        meta_file = office_dir / "office.json"
        if meta_file.exists():
            with open(meta_file, "r", encoding="utf-8") as fp:
                meta = json.load(fp)
            roster = meta.get("agents") or []
        else:
            roster = []
    except Exception as exc:  # noqa: BLE001
        logger.warning("new-session: failed to read office.json (%s/%s): %s", device_id, office_slug, exc)
        roster = []

    # HEADLESS_WORKSPACE_ROOT lives in headless_factory; reproduce the
    # path here rather than importing the module (avoids circular import
    # surface). The constant is documented to be ~/.ii-agent/headless/.
    headless_root = Path.home() / ".ii-agent" / "headless"
    for agent_id in roster:
        agent_root = headless_root / str(agent_id)
        if not agent_root.exists():
            continue
        # Each stable session lives in a short-hash subdirectory.
        # Delete .pi-session inside each — pi-runner will mkdir a fresh
        # one on the next spawn and start a new conversation.
        try:
            session_subdirs = [d for d in agent_root.iterdir() if d.is_dir()]
        except Exception as exc:  # noqa: BLE001
            agent_errors.append({"agent_id": str(agent_id), "error": f"iterdir failed: {exc}"})
            continue
        for sess_dir in session_subdirs:
            pi_dir = sess_dir / ".pi-session"
            if not pi_dir.exists():
                continue
            try:
                import shutil
                shutil.rmtree(pi_dir, ignore_errors=False)
                logger.info("new-session: cleared %s", pi_dir)
            except Exception as exc:  # noqa: BLE001
                # Locked files on Windows when a pi-runner is mid-turn
                # would land here. We swallow and move on — the agent
                # just keeps its memory for that one stuck dir.
                agent_errors.append({
                    "agent_id": str(agent_id),
                    "session_dir": sess_dir.name,
                    "error": str(exc),
                })
                continue
        if not any(e.get("agent_id") == str(agent_id) for e in agent_errors):
            agents_reset.append(str(agent_id))

    return JSONResponse({
        "status": "ok",
        "floor_event_id": floor_event_id,
        "agents_reset": agents_reset,
        "agents_errors": agent_errors,
        "office_slug": office_slug,
    })


# Device-scoped variant of the approvals read API. Powers the home sidebar
# "Approvals" view (cross-office, agent-wise rollup). Returns one flat list;
# the frontend groups by agent_name for the rendered layout.
@router.get("/api/approvals")
async def device_approvals_list(
    request: Request,
    principal: Principal = Depends(_principal_dep),
):
    """Return recent approval audit rows for this device across every office."""
    device_id = request.query_params.get("device_id", "")
    if not device_id:
        return JSONResponse({"detail": "device_id required"}, status_code=400)

    limit_raw = request.query_params.get("limit", "200")
    try:
        limit = max(1, min(1000, int(limit_raw)))
    except (TypeError, ValueError):
        limit = 200
    status_filter = request.query_params.get("status") or None
    # `count_only=1` — skip the row serialisation and return just the count.
    # Used by the home sidebar to surface a pending-approvals badge without
    # pulling 200 rows of payload per poll.
    count_only = request.query_params.get("count_only") in ("1", "true", "yes")

    try:
        from src.ii_agent.db.connection import get_session_factory
        from src.ii_agent.db.pg_models import PgApproval

        with get_session_factory()() as session:
            q = session.query(PgApproval).filter(PgApproval.device_id == device_id)
            if status_filter:
                q = q.filter(PgApproval.status == status_filter)
            if count_only:
                total = q.count()
                return JSONResponse({
                    "count": total,
                    "status_filter": status_filter,
                })
            rows = q.order_by(PgApproval.requested_at.desc()).limit(limit).all()

            def _row(r):
                return {
                    "id": str(r.id),
                    "approval_id": r.approval_id,
                    "office_slug": r.office_slug,
                    "agent_name": r.agent_name,
                    "agent_id": str(r.agent_id) if r.agent_id else None,
                    "session_id": str(r.session_id) if r.session_id else None,
                    "action_description": r.action_description,
                    "command": r.command,
                    "risk_level": r.risk_level,
                    "status": r.status,
                    "decided_by": r.decided_by,
                    "decision_source": r.decision_source,
                    "requested_at": r.requested_at.isoformat() if r.requested_at else None,
                    "decided_at": r.decided_at.isoformat() if r.decided_at else None,
                }

            return JSONResponse({
                "approvals": [_row(r) for r in rows],
                "count": len(rows),
                "limit": limit,
                "status_filter": status_filter,
            })
    except Exception as exc:  # noqa: BLE001
        logger.warning("device_approvals_list failed (%s): %s", device_id, exc)
        return JSONResponse({
            "approvals": [],
            "count": 0,
            "limit": limit,
            "status_filter": status_filter,
            "error": "audit_read_failed",
        })


@router.get("/api/office-chat-stream")
async def office_chat_stream(request: Request, principal: Principal = Depends(_principal_dep)):
    """SSE streaming version of office-chat.

    Frontend opens EventSource to this endpoint. Each agent's response
    is streamed as an SSE event the moment it completes — JARVIS style.

    Query params: device_id, office_slug, agent_name, message
    """
    import asyncio
    import re as _re_mod
    from datetime import datetime as _dt_mod

    MAX_CHAIN = 8  # Max agent-to-agent @mention hops (6 agents + 2 buffer)

    device_id = request.query_params.get("device_id", "")
    office_slug = request.query_params.get("office_slug", "")
    agent_name = request.query_params.get("agent_name", "")
    message = request.query_params.get("message", "")

    if not device_id or not agent_name or not message:
        async def error_stream():
            yield f"data: {json.dumps({'event': 'error', 'detail': 'device_id, agent_name, and message required'})}\n\n"
        return StreamingResponse(error_stream(), media_type="text/event-stream")

    mgr = _get_agent_manager()
    db_agents = mgr.list_agents_by_owner(device_id)

    # Build name→agent lookup AND id→agent lookup. office.json stores
    # agent UUIDs in its roster; resolve_agent must accept either a name,
    # an identity name, or a raw UUID so that office_agent_ids gets
    # populated correctly downstream.
    agent_lookup = {}
    for a in db_agents:
        name_lower = a.get("name", "").lower()
        identity_name = a.get("identity", {}).get("name", "")
        # identity.name may be the literal string "None" if persisted from
        # a Python None upstream — treat that as absent.
        if identity_name in (None, "None", ""):
            identity_name = ""
        identity_lower = identity_name.lower()
        slug = name_lower.replace(" ", "")
        identity_slug = identity_lower.replace(" ", "")
        agent_lookup[name_lower] = a
        agent_lookup[slug] = a
        if identity_lower:
            agent_lookup[identity_lower] = a
            agent_lookup[identity_slug] = a
        # Also key by raw UUID so office.json roster lookups work.
        _aid = str(a.get("id") or "").lower()
        if _aid:
            agent_lookup[_aid] = a

    def resolve_agent(name: str):
        key = (name or "").lower().strip()
        return agent_lookup.get(key)

    def detect_all_mentions(text: str):
        results = []
        seen_ids = set()
        for match in _re_mod.finditer(r'@([a-zA-Z][a-zA-Z0-9_-]*)', text):
            mention_token = match.group(1).lower().rstrip(".,;:!?)")
            agent_def = resolve_agent(mention_token)
            if agent_def and agent_def["id"] not in seen_ids:
                seen_ids.add(agent_def["id"])
                results.append((agent_def, match.group(0)))
        return results

    target_def = resolve_agent(agent_name)
    if not target_def:
        async def not_found_stream():
            yield f"data: {json.dumps({'event': 'error', 'detail': f'Agent {agent_name} not found'})}\n\n"
        return StreamingResponse(not_found_stream(), media_type="text/event-stream")

    # ── Sticky reply target override ────────────────────────────────────
    # If the previous chain ended with an agent awaiting user reply (e.g.
    # Repair Specialist proposing a patch), route this message to that
    # agent — UNLESS the user explicitly @mentioned someone else, in which
    # case treat the @mention as an override and clear the sticky target.
    _sticky = _pending_reply_get(device_id, office_slug) if office_slug else None
    _user_explicit_mention = bool(_re_mod.search(r"@([a-zA-Z][a-zA-Z0-9_-]*)", message or ""))
    if _sticky and _user_explicit_mention:
        # User typed an @ — they're overriding. Drop sticky.
        _pending_reply_clear(device_id, office_slug, reason="user @mention override")
        _sticky = None
    if _sticky:
        _sticky_def = next(
            (a for a in db_agents if str(a.get("id")) == str(_sticky["agent_id"])),
            None,
        )
        if _sticky_def and str(_sticky_def["id"]) != str(target_def.get("id")):
            logger.info(
                "Sticky reply: routing user message to %s (was URL=%s)",
                _sticky.get("agent_name"), agent_name,
            )
            target_def = _sticky_def
            agent_name = _sticky.get("agent_name") or _sticky_def.get("name", "")
        # Sticky is single-shot — clear regardless of whether it changed
        # the target (consumed when user replies).
        _pending_reply_clear(device_id, office_slug, reason="consumed")

    # Office context — DO NOT mutate os.environ["OFFICE_DIR"] (process-wide
    # leak, see comment in office_chat handler above + lessons.md #9/#10).
    # bash `cwd` is resolved by the bridge via _session_device_map, which
    # the headless factory populates from the `device_id` we pass below.
    office_dir = _office_path(device_id, office_slug) if office_slug else None
    charter_text = ""
    board_text = ""
    # Office agent ID set — sessions_send `list` will scope its DB roster to
    # only these agents, so an agent in office A doesn't see agents from
    # offices B/C/D.
    office_agent_ids: set = set()
    if office_dir and office_dir.exists():
        charter_file = office_dir / "charter.md"
        if charter_file.exists():
            charter_text = charter_file.read_text(encoding="utf-8")[:3000]
        board_file = office_dir / "board.md"
        if board_file.exists():
            board_text = board_file.read_text(encoding="utf-8")[:2000]
        # Read office.json to get the roster, then resolve each entry to an
        # agent definition's UUID via the lookup we built above.
        office_meta_file = office_dir / "office.json"
        if office_meta_file.exists():
            try:
                _ometa = json.loads(office_meta_file.read_text(encoding="utf-8"))
                _roster_raw = _ometa.get("agents") or []
                for _aid in _roster_raw:
                    _resolved = resolve_agent(str(_aid)) if _aid else None
                    if _resolved and _resolved.get("id"):
                        office_agent_ids.add(str(_resolved["id"]))
                if _roster_raw and not office_agent_ids:
                    logger.warning(
                        "Office %s roster has %d entries but NONE resolved "
                        "(agent_lookup may be missing UUID keys, or roster "
                        "stores stale IDs). office_agents will be empty.",
                        office_slug, len(_roster_raw),
                    )
                else:
                    logger.info(
                        "Office %s: roster size=%d resolved=%d",
                        office_slug, len(_roster_raw), len(office_agent_ids),
                    )
            except Exception as _office_meta_err:
                logger.warning("Failed to read office.json roster for %s: %s",
                               office_slug, _office_meta_err)

    from src.ii_agent.agents.headless_factory import HeadlessAgentFactory, run_agent_step
    factory = HeadlessAgentFactory(mgr)

    async def event_stream():
        """Generator that yields SSE events as each agent completes."""
        _loop = asyncio.get_event_loop()
        conversation_so_far = f"User: {message}"
        current_agent_def = target_def
        current_message = message
        agents_seen = set()
        pending_mentions = []
        # Track the last agent + their FULL reply so we can decide whether
        # to set a sticky-reply target after the chain ends.
        _last_agent_def: Optional[Dict[str, Any]] = None
        _last_agent_text: str = ""
        # Full per-agent replies (NOT truncated). conversation_so_far stores
        # only a 200-char preview per turn, which is too short for the
        # compilation summarizer — earlier compilation turns hallucinated
        # "team failure" because they only saw each agent's opening 200
        # chars (just "Let me check..." preambles). _full_replies preserves
        # the actual content so compilation can summarize meaningfully.
        # Insertion-ordered: compilation iterates in chain order.
        _full_replies: Dict[str, str] = {}

        # ── Durable per-chain JSONL transcript (OpenClaw-style) ────────
        # Each chain run creates one file at:
        #   workspace/offices/<device_id>/<slug>/chains/<chain_id>.jsonl
        # Each line is one event: user prompt, agent reply, or compilation.
        # Schema: {"ts": ISO8601, "role": "user|agent|compilation",
        #          "name": str, "agent_id": str|null,
        #          "text": str (untruncated), "turn": int|null}
        # Lets users replay/inspect past chains; fixes the request-scoped
        # ephemerality of _full_replies (gone the moment SSE closes).
        import uuid as _uuid_mod
        from datetime import datetime as _dt_chain
        _chain_id = f"{_dt_chain.utcnow().strftime('%Y%m%d-%H%M%S')}-{_uuid_mod.uuid4().hex[:6]}"
        _chains_dir = (office_dir / "chains") if office_dir else None
        if _chains_dir:
            try:
                _chains_dir.mkdir(parents=True, exist_ok=True)
            except Exception as _e:
                logger.warning("Could not create chains dir %s: %s", _chains_dir, _e)
                _chains_dir = None
        _chain_jsonl_path = (_chains_dir / f"{_chain_id}.jsonl") if _chains_dir else None

        def _append_chain_jsonl(role: str, name: str, agent_id: Optional[str], text: str, turn: Optional[int] = None) -> None:
            """Append one event to this chain's JSONL transcript. No-op if
            office_dir was unavailable. Failures are logged but never raise
            — chain transcripts are observability, not correctness."""
            if not _chain_jsonl_path:
                return
            try:
                entry = {
                    "ts": _dt_chain.utcnow().isoformat() + "Z",
                    "role": role,
                    "name": name or "",
                    "agent_id": agent_id,
                    "text": text or "",
                    "turn": turn,
                }
                with open(_chain_jsonl_path, "a", encoding="utf-8") as _f:
                    _f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            except Exception as _e:
                logger.warning("Chain JSONL write failed (%s): %s", _chain_jsonl_path.name, _e)

        # First entry: the user's prompt that started this chain
        _append_chain_jsonl(
            role="user", name="user", agent_id=None,
            text=message or "", turn=0,
        )

        # Files older than this request are prior-session leftovers in the
        # agent's persistent reports/ dir — copying them re-floods drops/
        # with months-old PDFs and re-fires file_generated for each.
        _request_started_ts = time.time()

        for turn in range(MAX_CHAIN):
            agent_id = current_agent_def["id"]
            agent_display = current_agent_def.get("identity", {}).get("name", "") or current_agent_def.get("name", "")
            agent_emoji = current_agent_def.get("identity", {}).get("emoji", "🤖")

            if agent_id in agents_seen and turn > 0:
                break
            agents_seen.add(agent_id)

            # Send "agent_start" event — frontend shows typing indicator + orb thinking
            yield f"data: {json.dumps({'event': 'agent_start', 'agent_name': agent_display, 'agent_emoji': agent_emoji, 'turn': turn + 1})}\n\n"

            # Thought stream: emit reasoning events for JARVIS thought console
            yield f"data: {json.dumps({'event': 'thought', 'text': f'ROUTING TO {agent_display.upper()}', 'type': 'info', 'turn': turn + 1})}\n\n"
            yield f"data: {json.dumps({'event': 'thought', 'text': 'LOADING AGENT CONTEXT AND SKILLS', 'type': 'tool', 'turn': turn + 1})}\n\n"

            # Create headless agent with stable session ID for persistence
            try:
                import hashlib as _hashlib
                _stable_sid = _hashlib.sha256(f"{office_slug}:{agent_id}".encode()).hexdigest()[:8]
                agent, session_uuid = factory.create_headless_agent(
                    agent_id=agent_id,
                    run_kind="office_chat",
                    context_mode="full",
                    stable_session_id=_stable_sid,
                    office_dir=office_dir,
                    office_slug=office_slug,
                    office_agent_ids=office_agent_ids if office_agent_ids else None,
                    device_id=device_id,
                )
            except Exception as e:
                yield f"data: {json.dumps({'event': 'agent_error', 'agent_name': agent_display, 'error': str(e), 'turn': turn + 1})}\n\n"
                break

            # Set bash tool cwd to office directory so relative paths
            # like "log.md", "board.md" resolve correctly.
            if office_dir and office_dir.exists():
                for _t in getattr(agent, 'tools', []):
                    if hasattr(_t, 'workspace_root') and hasattr(_t, 'name') and _t.name == 'bash':
                        _t.workspace_root = office_dir.resolve()
                        break

            yield f"data: {json.dumps({'event': 'thought', 'text': f'SESSION {str(session_uuid)[:8]} INITIALIZED', 'type': 'info', 'turn': turn + 1})}\n\n"

            # Build instruction — OpenClaw pattern: each agent has its own session
            # and discovers context from shared office state (log.md, drops/, office_memory/)
            # instead of receiving a pre-packaged conversation blob.
            # OpenClaw-faithful: minimal instruction. Charter, board, and
            # workspace tutorial are accessible via the office-ops skill
            # (read_skill('office-ops')) or `cat $OFFICE_DIR/charter.md`.
            # Prompt-caching wins from holding system prompt + first-turn
            # state stable; not from re-injecting them per turn.
            if turn == 0:
                instruction = (
                    f"[Office: {office_slug}]\n"
                    f"{current_message}"
                )
            else:
                _sender_name = (target_def.get("identity", {}).get("name")
                                or target_def.get("name", "the initiator"))
                instruction = (
                    f"[Office: {office_slug}] [From {_sender_name}]\n"
                    f"{current_message}"
                )

            logger.info("Office chat stream turn %d: %s processing (%d chars)", turn + 1, agent_display, len(current_message))

            yield f"data: {json.dumps({'event': 'thought', 'text': f'EXECUTING LLM TURN — {len(current_message)} CHARS INPUT', 'type': 'thinking', 'turn': turn + 1})}\n\n"

            # ── RunEventBus: cross-thread event bridge ──
            from src.ii_agent.core.run_event_bus import RunEventBus
            _bus = RunEventBus(loop=_loop, run_id=f"{office_slug}:{turn}")
            _bus_key = f"{device_id}:{office_slug}"
            _active_office_buses[_bus_key] = _bus
            # P6.d — register the bus under the current agent's session_uuid
            # so the Pi-bridge can look it up by sender_session_id when
            # `sessions_send` is called, and wire it onto the bridge-created
            # SessionsSendTool instance. Without this, the bridge has no way
            # to know which bus owns the calling turn.
            from ..state import _active_session_buses
            _session_key = str(session_uuid)
            _active_session_buses[_session_key] = _bus

            # Run agent step in executor with event bus
            agent_future = _loop.run_in_executor(
                None,
                lambda a=agent, i=instruction, b=_bus: run_agent_step(a, i, timeout_seconds=300, event_bus=b),
            )

            # ── Subscribe to bus events while agent executes ──
            _keepalive_count = 0
            _got_realtime_deltas = False
            # P6.c — sequence counter for sub-agent (sessions_send) replies
            # within this turn, so each inter-agent message gets a unique
            # synthetic turn id and renders as its own bubble on the
            # operator panel. Aura's chain itself never reaches turn 1000,
            # so this range is safe.
            _sub_agent_seq = 0
            async for _evt in _bus.subscribe(poll_interval=0.3):
                # Check if agent finished
                if agent_future.done():
                    break

                if _evt is None:
                    # Timeout slot — emit keepalive
                    _keepalive_count += 1
                    if _keepalive_count % 5 == 0:
                        yield f": keepalive {_keepalive_count}\n\n"
                    if _keepalive_count % 17 == 0:
                        yield f"data: {json.dumps({'event': 'thought', 'text': f'AGENT WORKING... ({_keepalive_count * 0.3:.0f}s elapsed)', 'type': 'thinking', 'turn': turn + 1})}\n\n"
                    continue

                # Real event — forward to SSE
                _evt_type = getattr(_evt, 'type', None)
                _evt_content = getattr(_evt, 'content', {}) if hasattr(_evt, 'content') else {}
                _type_name = _evt_type.value if hasattr(_evt_type, 'value') else str(_evt_type)

                if _type_name in ("TEXT_DELTA", "text_delta"):
                    # Real-time progressive text streaming (like Claude chat)
                    _delta = _evt_content.get("delta", "")
                    if _delta:
                        if not _got_realtime_deltas:
                            # First delta — emit agent_response_start so frontend creates bubble
                            _got_realtime_deltas = True
                            yield f"data: {json.dumps({'event': 'agent_response_start', 'agent_name': agent_display, 'agent_emoji': agent_emoji, 'turn': turn + 1})}\n\n"
                        yield f"data: {json.dumps({'event': 'text_delta', 'delta': _delta, 'turn': turn + 1})}\n\n"
                elif _type_name in ("TOOL_CALL", "tool_call"):
                    yield f"data: {json.dumps({'event': 'tool_call', 'tool_name': _evt_content.get('tool_name', ''), 'input_preview': str(_evt_content.get('tool_input', _evt_content.get('input', '')))[:200], 'turn': turn + 1})}\n\n"
                elif _type_name in ("TOOL_RESULT", "tool_result"):
                    yield f"data: {json.dumps({'event': 'tool_result', 'tool_name': _evt_content.get('tool_name', ''), 'output_preview': str(_evt_content.get('output', ''))[:200], 'turn': turn + 1})}\n\n"
                elif _type_name in ("A2UI_SURFACE", "a2ui_surface"):
                    # Forward A2UI dashboard to frontend via SSE
                    _a2ui_msgs = _evt_content.get("messages", [])
                    _a2ui_sid = _evt_content.get("surface_id", "")
                    _a2ui_update = _evt_content.get("is_update", False)
                    if _a2ui_msgs:
                        yield f"data: {json.dumps({'event': 'a2ui_surface', 'surface_id': _a2ui_sid, 'messages': _a2ui_msgs, 'is_update': _a2ui_update, 'agent_name': agent_display, 'turn': turn + 1})}\n\n"
                        logger.info("SSE: forwarded A2UI_SURFACE surface_id=%s (%d messages) from %s", _a2ui_sid, len(_a2ui_msgs), agent_display)
                elif _type_name in ("APPROVAL_REQUIRED", "approval_required"):
                    yield f"data: {json.dumps({'event': 'approval_required', 'approval_id': _evt_content.get('approval_id', ''), 'action_description': _evt_content.get('action_description', ''), 'command': _evt_content.get('command', ''), 'risk_level': _evt_content.get('risk_level', 'medium'), 'turn': turn + 1})}\n\n"
                elif _type_name in ("AGENT_RESPONSE", "agent_response"):
                    _text = _evt_content.get("text", "")
                    if _text:
                        yield f"data: {json.dumps({'event': 'thought', 'text': _text[:100], 'type': 'info', 'turn': turn + 1})}\n\n"
                elif _type_name in ("INTER_AGENT_MESSAGE", "inter_agent_message"):
                    # P6.c — Aura uses sessions_send to call Intake Concierge
                    # / Escalator. The recipient's reply lands here as an
                    # inter_agent_message on Aura's bus. Surface it as its
                    # own bubble on the operator panel so the operator sees
                    # the actual collaborating agent, not just Aura.
                    #
                    # Customer SSE is unaffected: the BFF filter
                    # (customer-channel/aura/bff/server.mjs) drops
                    # agent_response_start/end frames that don't belong
                    # to the customer's primary agent? — actually it
                    # forwards them. If the customer should NOT see these
                    # sub-agent bubbles, add 'inter_agent_*' to the BFF
                    # DROP set; for now operator visibility takes priority.
                    _sender = _evt_content.get("sender_label") or "Agent"
                    _msg = _evt_content.get("message") or ""
                    if _sender and _msg:
                        _sub_agent_seq += 1
                        # Synthetic turn id: keep well above MAX_CHAIN (8)
                        # so it never collides with a real chain turn, and
                        # unique per sub-reply so each gets its own bubble.
                        _sub_turn = 1000 + (turn * 100) + _sub_agent_seq
                        _sender_def = agent_lookup.get(_sender.lower())
                        _sender_emoji = (
                            (_sender_def.get("identity") or {}).get("emoji")
                            if _sender_def else None
                        )
                        # Emit start + end (no streaming — the message
                        # arrives whole via the injection queue).
                        # `_sub_agent: true` is a marker the customer-side
                        # BFF uses to drop these frames (customer should
                        # only hear Aura's voice; operator hears all).
                        yield f"data: {json.dumps({'event': 'agent_response_start', 'agent_name': _sender, 'agent_emoji': _sender_emoji, 'turn': _sub_turn, '_sub_agent': True})}\n\n"
                        yield f"data: {json.dumps({'event': 'agent_response_end', 'agent_name': _sender, 'agent_emoji': _sender_emoji, 'text': _msg, 'turn': _sub_turn, '_sub_agent': True})}\n\n"
                else:
                    yield f"data: {json.dumps({'event': 'thought', 'text': f'{_type_name}: {str(_evt_content)[:80]}', 'type': 'tool', 'turn': turn + 1})}\n\n"

            # Don't close bus yet — keep alive for late approval responses (grace period)
            try:
                reply = agent_future.result()
            except Exception as e:
                reply = f"Error: {e}"

            yield f"data: {json.dumps({'event': 'thought', 'text': f'RESPONSE RECEIVED — {len(reply)} CHARS', 'type': 'complete', 'turn': turn + 1})}\n\n"

            # ── Streaming: either real-time deltas already sent, or fallback typewriter ──
            if _got_realtime_deltas:
                # Real-time deltas were streamed via RunEventBus — just finalize
                yield f"data: {json.dumps({'event': 'agent_response_end', 'agent_name': agent_display, 'agent_emoji': agent_emoji, 'text': reply, 'turn': turn + 1})}\n\n"
            else:
                # No real-time deltas — fallback to typewriter animation
                yield f"data: {json.dumps({'event': 'agent_response_start', 'agent_name': agent_display, 'agent_emoji': agent_emoji, 'turn': turn + 1})}\n\n"
                for _chunk in _chunk_text(reply, chunk_size=30):
                    yield f"data: {json.dumps({'event': 'text_delta', 'delta': _chunk, 'turn': turn + 1})}\n\n"
                    await asyncio.sleep(0.018)
                yield f"data: {json.dumps({'event': 'agent_response_end', 'agent_name': agent_display, 'agent_emoji': agent_emoji, 'text': reply, 'turn': turn + 1})}\n\n"

            # Emit token usage summary for this turn
            _agent_usage = getattr(agent, '_usage', None)
            if _agent_usage and hasattr(_agent_usage, 'summary'):
                _usage_data = _agent_usage.summary()
                if _usage_data.get("total", 0) > 0 or _usage_data.get("api_calls", 0) > 0:
                    yield f"data: {json.dumps({'event': 'usage_summary', 'agent_name': agent_display, 'usage': _usage_data, 'turn': turn + 1})}\n\n"

            # ── Cleanup: close MCP wrapper + kill Pi process to free resources ──
            try:
                _pi = getattr(agent, 'pi_session', None)
                if _pi and hasattr(_pi, '_process') and _pi._process and _pi._process.poll() is None:
                    _pi._write_command({"type": "abort"})
                    import time as _time_mod
                    _time_mod.sleep(0.3)
                    if _pi._process.poll() is None:
                        _pi._process.kill()
                    logger.info("Cleaned up Pi process for %s", agent_display)
            except Exception:
                pass
            try:
                _mcp = getattr(agent, '_mcp_wrapper', None) or getattr(agent, 'mcp_wrapper', None)
                if _mcp and hasattr(_mcp, '_client'):
                    # Close the httpx client to release connections
                    if hasattr(_mcp._client, 'close'):
                        _mcp._client.close()
                    logger.info("Closed MCP wrapper for %s", agent_display)
            except Exception:
                pass

            # Copy any NEW generated files (PDFs, reports) to office drops/ folder
            if office_dir and office_dir.exists():
                try:
                    import shutil as _shutil
                    from src.ii_agent.agents.headless_factory import HEADLESS_WORKSPACE_ROOT
                    # Check BOTH workspace locations: headless (~/.ii-agent/headless) and main (./workspace)
                    _headless_dir = HEADLESS_WORKSPACE_ROOT / str(agent_id) / str(session_uuid)[:8] / "reports"
                    _main_dir = Path("workspace") / str(session_uuid) / "reports"
                    _reports_dirs = [d for d in [_headless_dir, _main_dir] if d.exists()]

                    if _reports_dirs:
                        _drops_dir = office_dir / "drops"
                        _drops_dir.mkdir(parents=True, exist_ok=True)
                        for _reports_dir in _reports_dirs:
                            for _file in _reports_dir.glob("*.*"):
                                if _file.stat().st_mtime < _request_started_ts - 1:
                                    continue  # pre-existing file, not this run's output
                                _dst = _drops_dir / _file.name
                                if _dst.exists() and _dst.stat().st_size == _file.stat().st_size:
                                    continue  # Already copied — skip duplicates
                                _shutil.copy2(str(_file), str(_dst))
                                logger.info("Copied agent file to office drops: %s → %s", _file.name, _dst)
                                yield f"data: {json.dumps({'event': 'thought', 'text': f'FILE GENERATED: {_file.name}', 'type': 'complete', 'turn': turn + 1})}\n\n"
                                # Serve from drops (not workspace — headless PDFs aren't in /workspace/)
                                _drops_url = f"/api/offices/{device_id}/{office_slug}/drops/{_file.name}"
                                yield f"data: {json.dumps({'event': 'file_generated', 'filename': _file.name, 'path': _drops_url, 'agent_name': agent_display, 'turn': turn + 1})}\n\n"
                except Exception as _file_err:
                    logger.warning("Failed to copy files to office drops: %s", _file_err)

            # Log to office
            if office_dir and office_dir.exists():
                log_file = office_dir / "log.md"
                timestamp = _dt_mod.now().strftime("%H:%M")
                # OpenClaw pattern: log.md is how downstream agents discover upstream work.
                # Write a rich entry (~1500 chars) instead of a 100-char preview.
                try:
                    _reply_body = reply[:1500].rstrip()
                    if len(reply) > 1500:
                        _reply_body += "\n... [truncated — see drops/ or office_memory/ for full details]"
                    with open(log_file, "a", encoding="utf-8") as f:
                        f.write(f"\n[{timestamp}] **{agent_display}** (turn {turn + 1}):\n{_reply_body}\n")
                except Exception:
                    pass

            # Track chain progress minimally — full replies live in log.md (OpenClaw pattern).
            conversation_so_far += f"\n{agent_display}: {reply[:200]}"

            # Capture FULL reply per agent for compilation context. Keyed by
            # display name so multiple turns from the same agent collapse
            # (compilation only needs the latest contribution).
            if reply and agent_display:
                _full_replies[agent_display] = reply

            # Durable transcript: write this agent's full reply to chain JSONL
            _append_chain_jsonl(
                role="agent", name=agent_display, agent_id=agent_id,
                text=reply or "", turn=turn + 1,
            )

            # Track for sticky-reply-target heuristic (uses FULL reply).
            _last_agent_def = current_agent_def
            _last_agent_text = reply or ""

            # Check for @mentions
            mentioned_agents = detect_all_mentions(reply)
            new_mentions = [
                (adef, mtxt) for adef, mtxt in mentioned_agents
                if adef["id"] != agent_id and adef["id"] not in agents_seen
            ]

            if new_mentions:
                next_agent_def, mention_text = new_mentions[0]
                # identity.name is sometimes the literal string 'None' or
                # actually-None; fall back to top-level name, then to a
                # safe placeholder so we never call .upper() on None.
                _identity_name = (next_agent_def.get("identity") or {}).get("name")
                if _identity_name in (None, "None", ""):
                    _identity_name = next_agent_def.get("name") or "agent"
                next_name = _identity_name
                # Office membership warning: log/emit a thought when the
                # mentioned agent isn't a member of the current office's
                # roster. Doesn't block (cross-office chaining is sometimes
                # legitimate, e.g. Origination -> Operations Status Agent),
                # but makes the boundary crossing visible. Drift detection.
                _next_id = str(next_agent_def.get("id") or "")
                _is_member = (
                    not office_agent_ids  # no roster known -> can't warn
                    or _next_id in office_agent_ids
                )
                if not _is_member:
                    logger.warning(
                        "Office chat stream: cross-office @mention from "
                        "office=%s -- %s mentioned %s (id=%s) which is NOT "
                        "in this office's roster (%d members). Add to "
                        "office membership if intentional.",
                        office_slug, agent_display, next_name,
                        _next_id[:8], len(office_agent_ids),
                    )
                    yield f"data: {json.dumps({'event': 'thought', 'text': f'⚠ CROSS-OFFICE @MENTION — {next_name.upper()} is not a member of {office_slug}', 'type': 'warn', 'turn': turn + 1})}\n\n"
                logger.info("Office chat stream: %s mentioned %s, chaining...", agent_display, next_name)
                yield f"data: {json.dumps({'event': 'thought', 'text': f'DETECTED @MENTION → CHAINING TO {next_name.upper()}', 'type': 'info', 'turn': turn + 1})}\n\n"

                # Auto-create handoff file for the chain transition
                if office_dir and office_dir.exists():
                    try:
                        _handoffs_dir = office_dir / "handoffs"
                        _handoffs_dir.mkdir(exist_ok=True)
                        _handoff_ts = _dt_mod.now().strftime("%Y%m%d_%H%M")
                        _handoff_file = _handoffs_dir / f"{_handoff_ts}_{agent_display.lower().replace(' ', '_')}_to_{next_name.lower().replace(' ', '_')}.json"
                        _handoff_data = {
                            "from": agent_display,
                            "to": next_name,
                            "task": reply[:300],
                            "timestamp": _dt_mod.now().isoformat(),
                            "turn": turn + 1,
                        }
                        _handoff_file.write_text(json.dumps(_handoff_data, indent=2), encoding="utf-8")
                        logger.info("Auto-created handoff: %s → %s", agent_display, next_name)
                    except Exception as _ho_err:
                        logger.warning("Failed to create handoff: %s", _ho_err)

                pending_mentions.extend(new_mentions[1:])
                current_agent_def = next_agent_def
                current_message = f"{agent_display} said: {reply}"
            elif pending_mentions:
                # Skip agents already seen (prevents duplicate turns)
                while pending_mentions:
                    next_agent_def, mention_text = pending_mentions.pop(0)
                    if next_agent_def["id"] not in agents_seen:
                        break
                    skip_name = next_agent_def.get("identity", {}).get("name", next_agent_def.get("name", ""))
                    logger.info("Office chat stream: skipping queued %s (already responded)", skip_name)
                else:
                    break
                next_name = next_agent_def.get("identity", {}).get("name", next_agent_def.get("name", ""))
                logger.info("Office chat stream: chaining to queued %s", next_name)
                current_agent_def = next_agent_def
                # Build the handoff context from FULL replies (not the
                # 200-char-truncated conversation_so_far). Same fix as the
                # compilation block — without this, queued agents in a
                # health-check fan-out would see only their predecessors'
                # opening preambles. Per-agent budget keeps the prompt
                # bounded; structured signals (status, payment IDs, errors)
                # are preserved.
                _handoff_PER_AGENT = 800   # tighter than compilation's 1200 to leave room for the new prompt
                def _handoff_summarise(seg: str) -> str:
                    seg = (seg or "").strip()
                    if len(seg) <= _handoff_PER_AGENT:
                        return seg
                    head = seg[: _handoff_PER_AGENT - 80].rstrip()
                    return head + "\n[... truncated to fit handoff budget ...]"
                _handoff_lines = [f"User: {message}"]
                for _label, _txt in _full_replies.items():
                    if _txt and _txt.strip():
                        _handoff_lines.append(f"{_label}:\n{_handoff_summarise(_txt)}")
                _handoff_context = "\n\n".join(_handoff_lines)
                current_message = (
                    f"The team is doing a health check. Prior team replies "
                    f"(full text, summarised per-agent for budget):\n\n"
                    f"{_handoff_context}\n\n"
                    f"Please provide your status update."
                )
            else:
                break

        # ── Return-to-initiator: give the lead agent a final compilation turn ──
        # OpenClaw pattern: relinquish_to_parent + extraSystemPrompt injection.
        # After all chained agents respond, the initiator (team lead) gets one
        # more turn to compile results, generate final PDF, etc.
        _initiator_def = target_def
        _initiator_id = _initiator_def["id"]
        # identity.name can be None or the literal string "None"; fall back
        # to top-level name then a safe placeholder so .upper()/.lower()
        # never blow up.
        _init_identity_name = (_initiator_def.get("identity") or {}).get("name")
        if _init_identity_name in (None, "None", ""):
            _init_identity_name = _initiator_def.get("name") or "agent"
        _initiator_name = _init_identity_name
        _init_emoji = _initiator_def.get("identity", {}).get("emoji", "\U0001f4bc")
        if len(agents_seen) > 1 and turn > 0:
            try:
                yield f"data: {json.dumps({'event': 'thought', 'text': f'CHAIN COMPLETE — RETURNING TO {_initiator_name.upper()} FOR COMPILATION', 'type': 'info', 'turn': turn + 2})}\n\n"
                yield f"data: {json.dumps({'event': 'agent_start', 'agent_name': _initiator_name, 'agent_emoji': _init_emoji, 'turn': turn + 2})}\n\n"

                import hashlib as _hashlib
                _stable_sid = _hashlib.sha256(f"{office_slug}:{_initiator_id}".encode()).hexdigest()[:8]
                _init_agent, _init_session = factory.create_headless_agent(
                    agent_id=_initiator_id,
                    run_kind="office_chat",
                    context_mode="full",
                    stable_session_id=_stable_sid,
                    office_dir=office_dir,
                    office_slug=office_slug,
                    device_id=device_id,
                )

                # Set bash cwd to office directory
                if office_dir and office_dir.exists():
                    for _t in getattr(_init_agent, 'tools', []):
                        if hasattr(_t, 'workspace_root') and hasattr(_t, 'name') and _t.name == 'bash':
                            _t.workspace_root = office_dir.resolve()
                            break

                # Build compilation instruction — adapt to agent's actual toolbelt.
                # If the agent has bash + office_memory (OpenClaw-style office tools),
                # tell it to read shared office state. Otherwise (e.g. payments agents
                # whose enabled_tools is a tight whitelist), inline the conversation
                # so they don't waste tool calls reaching for tools they don't have.
                _agents_summary = ", ".join([a for a in agents_seen if a != _initiator_id][:10])
                _init_tool_cfg = _initiator_def.get("tool_config") or {}
                _init_enabled = _init_tool_cfg.get("enabled_tools")
                # When enabled_tools is a list, treat it as a strict whitelist.
                # When it's None/missing, assume full toolbelt (bash + office_memory available).
                if isinstance(_init_enabled, list):
                    _has_bash = "bash" in _init_enabled
                    _has_office_memory = "office_memory" in _init_enabled
                else:
                    _has_bash = True
                    _has_office_memory = True

                if _has_bash or _has_office_memory:
                    _read_lines = []
                    if _has_bash:
                        _read_lines.append("- `bash: tail -200 $OFFICE_DIR/log.md` → ALL agent responses from this chain")
                        _read_lines.append("- `bash: ls -la $OFFICE_DIR/drops/` → files generated by agents (PDFs, reports)")
                    if _has_office_memory:
                        _read_lines.append("- `office_memory(action=\"list\")` → shared findings")
                    _compilation_instruction = (
                        f"[Office: {office_slug}] [COMPILATION TURN]\n\n"
                        f"## You are getting a second turn to compile results\n\n"
                        f"The team chain has completed. {len(agents_seen) - 1} agents responded.\n\n"
                        f"## How to See What They Did (OpenClaw pattern)\n"
                        f"Each agent's full response is in the office log. Read it first:\n"
                        + "\n".join(_read_lines) + "\n\n"
                        f"## Your Task\n"
                        f"You are {_initiator_name}, the team lead. After reading the log:\n"
                        f"1. Compile the team's deliverables into a final summary\n"
                        f"2. If the user requested a PDF, generate it with generate_pdf_report using "
                        f"the REAL data from the log (not fabricated numbers)\n"
                        f"3. Confirm any spreadsheet or dashboard links from the log\n"
                        f"4. Be concise — the user has already seen each agent's response\n\n"
                        f"Original user request: {message[:300]}"
                    )
                else:
                    # Tight-whitelist agents (e.g. payments): inline the chain transcript
                    # so they can compile without tool calls. Truncate to keep the
                    # compilation prompt under control.
                    _full_chain = (conversation_so_far or "").strip()
                    _full_chain_len = len(_full_chain)
                    # ── Per-agent extractive summary ──────────────────────
                    # Old design just took the last 6KB of conversation_so_far.
                    # With 5+ agents at ~2-3KB each, only the tail of the
                    # chain survived → initiator hallucinated a "team failure"
                    # because earlier agents' deliverables got cut.
                    # New design: parse per-agent segments, give each agent
                    # a fair budget, prioritise structured signals.
                    _PER_AGENT_BUDGET = 1200   # chars per agent in the inlined preview
                    _STRUCTURED_PATTERNS = (
                        # In-skill structured-output markers, valuable telemetry.
                        "[OK]", "[ERR]", "[ERROR]", "[PROPOSE]", "[STATUS]",
                        "[WARN]", "[BLOCKED]",
                    )
                    _IMPORTANT_KEYS = (
                        # Substrings worth surfacing intact in the summary.
                        "payment_id=", "PMT-", "state=", "error", "failed",
                        "✅", "❌", "⚠️", "🔴", "🟢",
                    )

                    def _summarise_agent_segment(seg: str) -> str:
                        """Compress one agent's reply to <=_PER_AGENT_BUDGET chars
                        while preserving structured signals + important lines.
                        """
                        seg = seg.strip()
                        if len(seg) <= _PER_AGENT_BUDGET:
                            return seg
                        lines = seg.splitlines()
                        kept: list = []
                        kept_len = 0
                        # Pass 1: always keep header + structured + important lines
                        for ln in lines:
                            ls = ln.strip()
                            if not ls:
                                continue
                            is_signal = (
                                any(p in ls for p in _STRUCTURED_PATTERNS)
                                or any(k in ls for k in _IMPORTANT_KEYS)
                                or ls.endswith(":")  # section headers
                            )
                            if is_signal and kept_len + len(ln) + 1 < _PER_AGENT_BUDGET:
                                kept.append(ln)
                                kept_len += len(ln) + 1
                        # Pass 2: greedy fill with remaining lines from the top
                        if kept_len < _PER_AGENT_BUDGET // 2:
                            for ln in lines:
                                if ln in kept:
                                    continue
                                if kept_len + len(ln) + 1 >= _PER_AGENT_BUDGET:
                                    break
                                kept.append(ln)
                                kept_len += len(ln) + 1
                        out = "\n".join(kept)
                        if len(out) < len(seg) - 50:
                            out += f"\n[... {len(seg) - len(out)} more chars truncated ...]"
                        return out

                    # Build segments from `_full_replies` (full, untruncated
                    # text per agent) — NOT from `conversation_so_far`, whose
                    # per-turn 200-char preview was the root cause of the
                    # earlier "TEAM RESPONSE FAILURE" hallucination. Each
                    # agent there only had their opening preamble visible.
                    _segments: list = [("User", message or "")]
                    for _agent_label, _reply in _full_replies.items():
                        if _reply and _reply.strip():
                            _segments.append((_agent_label, _reply.strip()))

                    # Build inlined chain with per-agent budget. Always include
                    # the original User prompt verbatim.
                    _inlined_parts: list = []
                    for label, body in _segments:
                        if not body:
                            continue
                        if label == "User":
                            _inlined_parts.append(f"**User:** {body}")
                        else:
                            summary = _summarise_agent_segment(body)
                            _inlined_parts.append(f"**{label}:**\n{summary}")
                    _inlined_chain = "\n\n".join(_inlined_parts)

                    logger.info(
                        "Compilation inline: full_chain=%d chars, segments=%d "
                        "(per-agent budget=%d), inlined=%d chars",
                        _full_chain_len, len(_segments), _PER_AGENT_BUDGET,
                        len(_inlined_chain),
                    )

                    # Did the initiator already speak in this chain? If so,
                    # hand them their own prior turn so they reconcile rather
                    # than contradict.
                    _initiator_prior = next(
                        (body for label, body in _segments
                         if label.lower() == _initiator_name.lower()),
                        None,
                    )
                    _reconcile_block = (
                        f"\n## Your prior message in this chain (reconcile, do not contradict)\n"
                        f"{_summarise_agent_segment(_initiator_prior)}\n"
                        if _initiator_prior else ""
                    )

                    _compilation_instruction = (
                        f"[Office: {office_slug}] [COMPILATION TURN]\n\n"
                        f"## You are getting a second turn to compile results\n\n"
                        f"The team chain has completed. {len(agents_seen) - 1} agents responded. "
                        f"Their replies are inlined below — do NOT call any tool to look them up.\n\n"
                        f"## Team chain so far\n{_inlined_chain}\n"
                        f"{_reconcile_block}\n"
                        f"## Your Task\n"
                        f"You are {_initiator_name}, the team lead. Using ONLY the inlined replies above:\n"
                        f"1. Write a concise final summary for the user (3–8 lines).\n"
                        f"2. Echo any payment IDs / status / amounts exactly as returned.\n"
                        f"3. **Reconcile with your prior message in this chain** (above) "
                        f"— update or confirm it; do NOT contradict it without new evidence "
                        f"from the team replies.\n"
                        f"4. If you previously said something succeeded, do NOT now claim "
                        f"the team failed — every agent below DID respond. Their text is "
                        f"summarised but their work is real.\n"
                        f"5. Do NOT fabricate values. Do NOT call invoke_banking_api again.\n"
                        f"6. Do NOT call bash, office_memory, or any tool — just reply in plain text.\n\n"
                        f"Original user request: {message[:300]}"
                    )

                # Run the compilation turn
                from src.ii_agent.core.run_event_bus import RunEventBus
                _comp_bus = RunEventBus(loop=_loop, run_id=f"{office_slug}:compilation")
                _comp_bus_key = f"{device_id}:{office_slug}"
                _active_office_buses[_comp_bus_key] = _comp_bus

                _comp_future = _loop.run_in_executor(
                    None,
                    lambda a=_init_agent, i=_compilation_instruction, b=_comp_bus: run_agent_step(a, i, timeout_seconds=120, event_bus=b),
                )

                # Drain bus events while compilation runs
                _comp_got_deltas = False
                async for _evt in _comp_bus.subscribe(poll_interval=0.3):
                    if _evt is None:
                        if _comp_future.done():
                            break
                        continue
                    _evt_type = getattr(_evt, 'type', None)
                    _evt_content = getattr(_evt, 'content', {})
                    _type_name = _evt_type.value if hasattr(_evt_type, 'value') else str(_evt_type)

                    if _type_name in ("TEXT_DELTA", "text_delta"):
                        _delta = _evt_content.get("delta", "")
                        if _delta:
                            if not _comp_got_deltas:
                                _comp_got_deltas = True
                                yield f"data: {json.dumps({'event': 'agent_response_start', 'agent_name': _initiator_name, 'agent_emoji': _init_emoji, 'turn': turn + 2})}\n\n"
                            yield f"data: {json.dumps({'event': 'text_delta', 'delta': _delta, 'turn': turn + 2})}\n\n"
                    elif _type_name in ("A2UI_SURFACE", "a2ui_surface"):
                        _a2ui_msgs = _evt_content.get("messages", [])
                        _a2ui_sid = _evt_content.get("surface_id", "")
                        if _a2ui_msgs:
                            yield f"data: {json.dumps({'event': 'a2ui_surface', 'surface_id': _a2ui_sid, 'messages': _a2ui_msgs, 'agent_name': _initiator_name, 'turn': turn + 2})}\n\n"

                _comp_reply = ""
                try:
                    _comp_reply = _comp_future.result()
                except Exception as _comp_err:
                    _comp_reply = f"Compilation error: {_comp_err}"

                # Finalize the compilation response
                if _comp_got_deltas:
                    yield f"data: {json.dumps({'event': 'agent_response_end', 'agent_name': _initiator_name, 'agent_emoji': _init_emoji, 'text': _comp_reply, 'turn': turn + 2})}\n\n"
                else:
                    yield f"data: {json.dumps({'event': 'agent_response_start', 'agent_name': _initiator_name, 'agent_emoji': _init_emoji, 'turn': turn + 2})}\n\n"
                    for _chunk in _chunk_text(_comp_reply, chunk_size=30):
                        yield f"data: {json.dumps({'event': 'text_delta', 'delta': _chunk, 'turn': turn + 2})}\n\n"
                        await asyncio.sleep(0.018)
                    yield f"data: {json.dumps({'event': 'agent_response_end', 'agent_name': _initiator_name, 'agent_emoji': _init_emoji, 'text': _comp_reply, 'turn': turn + 2})}\n\n"

                # Copy any generated files to drops
                if office_dir and office_dir.exists():
                    try:
                        import shutil as _shutil
                        from src.ii_agent.agents.headless_factory import HEADLESS_WORKSPACE_ROOT
                        _headless_dir = HEADLESS_WORKSPACE_ROOT / str(_initiator_id) / str(_init_session)[:8] / "reports"
                        if _headless_dir.exists():
                            _drops_dir = office_dir / "drops"
                            _drops_dir.mkdir(parents=True, exist_ok=True)
                            for _file in _headless_dir.glob("*.*"):
                                if _file.stat().st_mtime < _request_started_ts - 1:
                                    continue  # pre-existing file, not this run's output
                                _dst = _drops_dir / _file.name
                                if not (_dst.exists() and _dst.stat().st_size == _file.stat().st_size):
                                    _shutil.copy2(str(_file), str(_dst))
                                    _drops_url = f"/api/offices/{device_id}/{office_slug}/drops/{_file.name}"
                                    yield f"data: {json.dumps({'event': 'file_generated', 'filename': _file.name, 'path': _drops_url, 'agent_name': _initiator_name, 'turn': turn + 2})}\n\n"
                    except Exception:
                        pass

                # Cleanup
                try:
                    _pi = getattr(_init_agent, 'pi_session', None)
                    if _pi and hasattr(_pi, '_process') and _pi._process and _pi._process.poll() is None:
                        _pi._write_command({"type": "abort"})
                        import time as _time_mod
                        _time_mod.sleep(0.3)
                        if _pi._process.poll() is None:
                            _pi._process.kill()
                        logger.info("Cleaned up Pi process for %s (compilation turn)", _initiator_name)
                except Exception:
                    pass

                conversation_so_far += f"\n\n{_initiator_name} (compilation):\n{_comp_reply[:3000]}"
                # Persist compilation reply to durable transcript
                _append_chain_jsonl(
                    role="compilation",
                    name=_initiator_name,
                    agent_id=str(_initiator_def.get("id") or ""),
                    text=_comp_reply or "",
                    turn=turn + 2,
                )
                logger.info("Compilation turn complete: %s produced %d chars", _initiator_name, len(_comp_reply))
                # Compilation reply takes precedence for the sticky-target
                # heuristic, since it's literally the last thing the user
                # sees from this exchange.
                _last_agent_def = _initiator_def
                _last_agent_text = _comp_reply or ""

            except Exception as _comp_err:
                logger.warning("Compilation turn failed: %s", _comp_err)

        # Auto-log decision entry summarizing the chain execution
        if office_dir and office_dir.exists() and turn > 0:
            try:
                _decisions_file = office_dir / "decisions.md"
                _dec_ts = _dt_mod.now().strftime("%Y-%m-%d %H:%M")
                _agents_involved = ", ".join(agents_seen_names) if 'agents_seen_names' in dir() else "team"
                # Build list of agent names that responded
                _responding_names = [t.get("agent_name", "?") for t in _thread_log] if '_thread_log' in dir() else []
                if not _responding_names:
                    _responding_names = list(agents_seen)[:5]
                _user_msg_preview = message[:80] if len(message) > 80 else message
                _dec_entry = (
                    f"[{_dec_ts}] [Office Chain] "
                    f"User asked: \"{_user_msg_preview}\" → "
                    f"{turn + 1} agents responded in chain. "
                )
                with open(_decisions_file, "a", encoding="utf-8") as _df:
                    _df.write(_dec_entry + "\n")
                logger.info("Auto-logged decision entry for %d-turn chain", turn + 1)
            except Exception as _dec_err:
                logger.warning("Failed to log decision: %s", _dec_err)

        # ── Sticky reply target: if the last agent's reply looks like
        # it's awaiting a user response (contains [PROPOSE], ends with
        # a question, etc), set them as the sticky target so the user's
        # next message routes to them — not the office's default agent.
        try:
            if (
                office_slug and _last_agent_def
                and _looks_like_awaiting_reply(_last_agent_text)
            ):
                _laid = str(_last_agent_def.get("id") or "")
                _lname = (
                    (_last_agent_def.get("identity") or {}).get("name")
                    or _last_agent_def.get("name")
                    or "agent"
                )
                if _laid:
                    _pending_reply_set(device_id, office_slug, _laid, _lname)
        except Exception as _sticky_err:
            logger.warning("Sticky reply target set failed: %s", _sticky_err)

        # Send completion event
        yield f"data: {json.dumps({'event': 'thread_complete', 'turns': turn + 1})}\n\n"

        # Grace period: keep bus alive for 30s so late approval responses still land
        # (the approval POST endpoint looks up _active_office_buses by key)
        async def _delayed_bus_cleanup():
            await asyncio.sleep(30)
            _active_office_buses.pop(_bus_key, None)
            # P6.d — clean up session-keyed bus too
            try:
                from ..state import _active_session_buses as _asb
                _asb.pop(_session_key, None)
            except Exception:
                pass
            if _bus and not _bus.is_closed:
                _bus.close()
        asyncio.get_event_loop().create_task(_delayed_bus_cleanup())

    # P6.a — tee every SSE frame into the per-office event bus so that
    # /api/offices/{device}/{slug}/live subscribers (operator browser
    # tabs) see every event from every turn, regardless of which
    # surface initiated it. Zero changes inside event_stream() — the
    # tee is a transparent pass-through wrapper.
    from src.ii_agent.server.event_bus import tee_to_office_bus
    return StreamingResponse(
        tee_to_office_bus(event_stream(), device_id, office_slug),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Access-Control-Allow-Origin": "*",
        },
    )


# ── P6.a-3: Office live-monitor endpoint ────────────────────────────
#
# Read-only SSE stream that broadcasts every agent event for the office
# to any connected tab. Used by the operator console (page.tsx P6.b
# subscribe-on-mount) to see customer-initiated turns live, without
# typing into the chat.
#
# Auth: same `_principal_dep` as `/api/office-chat-stream`. The legacy
# operator fallback (no bearer) is intentional — the operator console
# doesn't carry a JWT today.

@router.get("/api/offices/{device_id}/{office_slug}/live")
async def office_live(
    device_id: str,
    office_slug: str,
    request: Request,
    principal: Principal = Depends(_principal_dep),
):
    """SSE feed of every event published for (device_id, office_slug)."""
    from src.ii_agent.server.event_bus import get_office_bus

    bus = get_office_bus()

    async def stream():
        # Send a tiny prelude so the client knows the connection is alive.
        yield f"data: {json.dumps({'event': 'live_subscribed', 'office_slug': office_slug, 'device_id': device_id})}\n\n"
        try:
            async for evt in bus.subscribe(device_id, office_slug, poll_interval=15.0):
                # Detect client disconnect proactively to free the subscriber slot.
                if await request.is_disconnected():
                    break
                if evt is None:
                    # heartbeat
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {json.dumps(evt)}\n\n"
        except asyncio.CancelledError:
            # client disconnected — async generator cleanup happens via
            # the `finally` inside bus.subscribe()
            raise

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Access-Control-Allow-Origin": "*",
        },
    )


# ── P10 — per-agent + per-customer live SSE feeds (operator-only) ────


def _require_operator(principal: Principal) -> None:
    """Raise 403 if the principal is not an operator.

    P10 endpoints expose events across customer device_ids — only the
    operator role is authorised to see other customers' activity.
    Customer-facing 'see my own session timeline' would be a separate,
    scoped endpoint (out of scope).
    """
    if not getattr(principal, "is_operator", False):
        raise HTTPException(status_code=403, detail="operator_only")


@router.get("/api/offices/{office_slug}/agents/{agent_name}/live")
async def office_agent_live(
    office_slug: str,
    agent_name: str,
    request: Request,
    principal: Principal = Depends(_principal_dep),
):
    """P10 — Per-agent SSE feed.

    Every event for ``agent_name`` in ``office_slug`` across all
    customers currently using this office. Operator-only. The path
    parameter ``agent_name`` is the exact display name the agent
    publishes (FastAPI handles URL-decoding for path params).
    """
    _require_operator(principal)

    from src.ii_agent.server.event_bus import get_office_bus
    bus = get_office_bus()

    async def stream():
        yield (
            f"data: {json.dumps({'event': 'live_subscribed', 'office_slug': office_slug, 'agent_name': agent_name, 'view': 'agent'})}\n\n"
        )
        try:
            async for evt in bus.subscribe_agent(office_slug, agent_name, poll_interval=15.0):
                if await request.is_disconnected():
                    break
                if evt is None:
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {json.dumps(evt)}\n\n"
        except asyncio.CancelledError:
            raise

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Access-Control-Allow-Origin": "*",
        },
    )


@router.get("/api/offices/{office_slug}/sessions/{customer_device_id}/live")
async def office_session_live(
    office_slug: str,
    customer_device_id: str,
    request: Request,
    principal: Principal = Depends(_principal_dep),
):
    """P10 — Per-customer SSE feed.

    Every event for one customer's session in ``office_slug`` across
    all agents. Operator-only.
    """
    _require_operator(principal)

    from src.ii_agent.server.event_bus import get_office_bus
    bus = get_office_bus()

    async def stream():
        yield (
            f"data: {json.dumps({'event': 'live_subscribed', 'office_slug': office_slug, 'customer_device_id': customer_device_id, 'view': 'session'})}\n\n"
        )
        try:
            async for evt in bus.subscribe_customer(office_slug, customer_device_id, poll_interval=15.0):
                if await request.is_disconnected():
                    break
                if evt is None:
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {json.dumps(evt)}\n\n"
        except asyncio.CancelledError:
            raise

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Access-Control-Allow-Origin": "*",
        },
    )


