"""
Bridge-tool dispatcher — extracted from ws_server.py during Phase 5.

`_execute_bridge_tool(tool_name, tool_input, agent_id, session_id)` is the
central router for tool calls coming in from pi-runner. It dispatches to:
  - bash (subprocess, with Git Bash on Windows)
  - memory_search / memory_get
  - banking MCP tools (looked up from active agents)
  - canvas (A2UI emission for headless agents)
  - return_a2ui_to_user
  - chart, pdf, pdf_report, prepare_report
  - cron, email_*
  - spawn_subagent, manage_subagents
  - sessions_send, sessions_history
  - canvas_eval / canvas_snapshot (rejected — must use WebSocket)

Lives under `websocket/` (not `routers/` or `deps/`) because it reads/writes
the WebSocket connection registry (active_agents, connection_to_session,
session_to_agent) and needs the OFFICE_DIR discovery path.

Source line ref in pre-Phase-5 ws_server.py: 3398
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import queue as thread_queue
from pathlib import Path

from src.ii_agent.agents.session_registry import (
    get_tool_history,
    session_to_agent,
)
from src.ii_agent.core.event import EventType, RealtimeEvent
from src.ii_agent.tools.tool_loop_detection import (
    LoopLevel,
    detect_tool_call_loop,
    record_tool_call,
)

from ..constants import OFFICES_ROOT
from ..deps import (
    _get_agent_manager,
    _get_global_args,
    _markdown_to_blocks,
    _resolve_session_workspace,
    send_event,
)

# Mutable containers — re-import by name (lessons.md #2).
from ..state import (
    _session_device_map,
    active_agents,
    connection_to_session,
)

logger = logging.getLogger(__name__)


async def _execute_bridge_tool(
    tool_name: str,
    tool_input: dict,
    agent_id: str,
    session_id: str,
) -> dict:
    """Route a bridge tool call to the appropriate Python tool implementation.

    This is the central dispatcher for pi-runner → Python tool execution.
    Each tool_name maps to an existing Python tool class.
    """
    # ── Tool Loop Detection (beforeToolCall hook) ─────────────────────
    _sender_sid = (session_id or "")[:8]
    _tool_history = get_tool_history(_sender_sid)
    _loop_result = detect_tool_call_loop(_tool_history, tool_name, tool_input)

    if _loop_result.stuck and _loop_result.level == LoopLevel.CRITICAL:
        logger.error(
            "LOOP BLOCKED: %s on session %s — %s (detector=%s, count=%d)",
            tool_name, _sender_sid, _loop_result.message,
            _loop_result.detector, _loop_result.repeat_count
        )
        # Record the blocked call anyway (for circuit breaker tracking)
        record_tool_call(_tool_history, tool_name, tool_input)
        return {"output": json.dumps({
            "error": "LOOP_DETECTED",
            "detector": _loop_result.detector,
            "message": _loop_result.message,
            "action": "STOP calling tools. Present your current results to the user immediately."
        })}
    elif _loop_result.stuck and _loop_result.level == LoopLevel.WARNING:
        logger.warning(
            "LOOP WARNING: %s on session %s — %s (detector=%s)",
            tool_name, _sender_sid, _loop_result.message, _loop_result.detector
        )

    # Record this tool call in history
    record_tool_call(_tool_history, tool_name, tool_input)

    # ── Tool-name alias rewriter ───────────────────────────────────────
    # LLMs sometimes synthesise tool names from actions (e.g. canvas_eval,
    # canvas_create) when the real tool has one name + an `action` field.
    # Rewrite these transparently so the call still works.
    _CANVAS_ACTION_ALIASES = {
        "canvas_create": "create",
        "canvas_update": "update",
        "canvas_eval": "eval",
        "canvas_snapshot": "snapshot",
        "canvas_delete": "delete",
        "canvas_list_components": "list_components",
    }
    if tool_name in _CANVAS_ACTION_ALIASES:
        _action = _CANVAS_ACTION_ALIASES[tool_name]
        logger.info("Rewriting '%s' -> canvas(action='%s')", tool_name, _action)
        tool_input = {**tool_input, "action": _action}
        tool_name = "canvas"

    # ── Bash execution (OpenClaw pattern: exec as bridge tool) ──
    # Uses Git Bash on Windows to match Pi's native shell environment.
    # This ensures Linux commands (df, free, ps, ls) work correctly.
    if tool_name == "bash":
        import subprocess as _subprocess
        import shutil as _shutil
        _bash_cmd = tool_input.get("command", "")
        _bash_timeout = min(int(tool_input.get("timeout", 30)), 120)
        # Resolve workspace path for cwd
        _bash_cwd = None
        if session_id:
            _ws_path = Path("workspace") / session_id
            if _ws_path.exists():
                _bash_cwd = str(_ws_path)

        # Discover OFFICE_DIR for this agent (filesystem scan)
        _bash_env = {**os.environ}
        try:
            _device_id_for_office = _session_device_map.get(session_id)
            if _device_id_for_office and agent_id:
                _user_offices_dir = OFFICES_ROOT / _device_id_for_office
                if _user_offices_dir.exists():
                    import json as _json_office
                    _office_dirs = []
                    for _odir in sorted(_user_offices_dir.iterdir()):
                        _ometa = _odir / "office.json"
                        if _odir.is_dir() and _ometa.exists():
                            try:
                                _odata = _json_office.loads(_ometa.read_text(encoding="utf-8"))
                                if agent_id in _odata.get("agents", []):
                                    _office_dirs.append(str(_odir.resolve()))
                            except Exception:
                                pass
                    if _office_dirs:
                        # Prefer the session's originating office (stamped by
                        # headless_factory as agent.office_slug) over scan order.
                        try:
                            import uuid as _uuid_bash
                            _reg_bash = session_to_agent.get(_uuid_bash.UUID(session_id))
                            _pref_slug = getattr(_reg_bash, 'office_slug', None)
                            if _pref_slug:
                                _office_dirs.sort(key=lambda d: Path(d).name != _pref_slug)
                        except (ValueError, AttributeError, TypeError):
                            pass
                        _bash_env["OFFICE_DIR"] = _office_dirs[0]  # Primary office
                        if len(_office_dirs) > 1:
                            _bash_env["OFFICE_DIRS"] = os.pathsep.join(_office_dirs)
                        # Always set cwd to office dir when agent belongs to an office.
                        # This lets "cat board.md", "echo >> log.md" work with relative paths.
                        # The agent's private workspace is still accessible via absolute path.
                        _bash_cwd = _office_dirs[0]
        except Exception as _oe:
            logger.debug("Office discovery for bash: %s", _oe)

        try:
            # Force Git Bash on Windows — NOT WSL bash.
            # Git Bash (MINGW64) gives access to Windows tools (gws, node, npm)
            # while still supporting core Unix commands (ls, grep, awk, df).
            # For Linux-specific commands (free, top, systemctl), agents can
            # prefix with "wsl" to run in WSL from Git Bash.
            _git_bash = None
            if os.name == "nt":
                # Explicit Git Bash paths — avoids C:\Windows\System32\bash.exe (WSL)
                for _candidate in [
                    "C:/Program Files/Git/bin/bash.exe",
                    "C:/Program Files/Git/usr/bin/bash.exe",
                    "C:/Program Files (x86)/Git/bin/bash.exe",
                ]:
                    if os.path.isfile(_candidate):
                        _git_bash = _candidate
                        break
            if not _git_bash:
                _git_bash = _shutil.which("bash")  # fallback for non-Windows

            if _git_bash and os.name == "nt":
                # Detect PowerShell commands — route through cmd.exe to avoid
                # Git Bash mangling $_ (bash var expansion), /C: (path conv),
                # and /fo (path conv). Git Bash converts these POSIX-style.
                _is_powershell = _bash_cmd.strip().lower().startswith("powershell")
                _uses_findstr = "findstr" in _bash_cmd.lower()
                _uses_tasklist_fo = "tasklist" in _bash_cmd.lower() and "/fo" in _bash_cmd
                _uses_dollar_underscore = "$_." in _bash_cmd or "$_)" in _bash_cmd

                # subprocess.run MUST go through to_thread: a blocking run()
                # here froze the entire event loop (WS + REST dead) when a
                # grandchild process held the stdout pipe open past the
                # timeout (2026-07-06 outage). Worst case now leaks one
                # worker thread instead of the whole server.
                if _is_powershell or _uses_findstr or _uses_tasklist_fo or _uses_dollar_underscore:
                    # Route through cmd.exe to avoid Git Bash mangling
                    _bash_result = await asyncio.to_thread(
                        _subprocess.run,
                        ["cmd.exe", "/c", _bash_cmd],
                        capture_output=True, text=True,
                        encoding="utf-8", errors="replace",
                        timeout=_bash_timeout, cwd=_bash_cwd,
                        env=_bash_env,
                    )
                else:
                    # Disable Git Bash path conversion for all commands
                    _bash_env["MSYS_NO_PATHCONV"] = "1"
                    _bash_env["MSYS2_ARG_CONV_EXCL"] = "*"
                    _bash_result = await asyncio.to_thread(
                        _subprocess.run,
                        [_git_bash, "-c", _bash_cmd],
                        capture_output=True, text=True,
                        encoding="utf-8", errors="replace",
                        timeout=_bash_timeout, cwd=_bash_cwd,
                        env=_bash_env,
                    )
            else:
                _bash_result = await asyncio.to_thread(
                    _subprocess.run,
                    _bash_cmd, shell=True, capture_output=True, text=True,
                    encoding="utf-8", errors="replace",
                    timeout=_bash_timeout, cwd=_bash_cwd,
                    env=_bash_env,
                )
            _bash_output = _bash_result.stdout or ""
            if _bash_result.stderr:
                _bash_output += f"\n[STDERR] {_bash_result.stderr}"
            if _bash_result.returncode != 0:
                _bash_output = f"[ERROR] Exit code {_bash_result.returncode}\n{_bash_output}"
            return {"output": _bash_output[:50000]}
        except _subprocess.TimeoutExpired:
            return {"output": f"[ERROR] Command timed out after {_bash_timeout}s"}
        except Exception as _bash_err:
            return {"output": f"[ERROR] {_bash_err}"}

    # ── Memory tools ──
    if tool_name == "memory_search":
        try:
            from src.ii_agent.memory.search import MemorySearchManager
            from src.ii_agent.db.connection import get_session_factory
            import uuid as _uuid_mod
            search_mgr = MemorySearchManager(session_factory=get_session_factory())
            # Parse session_id safely — may not be a valid UUID from pi-runner
            _sid = None
            if session_id:
                try:
                    _sid = _uuid_mod.UUID(session_id)
                except (ValueError, AttributeError):
                    pass
            results = search_mgr.search(
                query=tool_input.get("query", ""),
                session_id=_sid,
                max_results=tool_input.get("max_results", 5),
            )
            if not results:
                return {
                    "output": [],
                    "note": "Memory search has no stored data yet. This is expected for new sessions. Do NOT retry with different queries.",
                }
            return {"output": results}
        except Exception as e:
            return {"output": f"memory_search error: {e}"}

    if tool_name == "memory_get":
        try:
            from pathlib import Path as _Path
            path = tool_input.get("path", "")
            content = _Path(path).read_text(encoding="utf-8")
            from_line = tool_input.get("from")
            lines = tool_input.get("lines")
            if from_line is not None:
                content_lines = content.splitlines()
                start = max(0, int(from_line) - 1)
                end = start + int(lines) if lines else len(content_lines)
                content = "\n".join(content_lines[start:end])
            return {"output": content}
        except Exception as e:
            return {"output": f"memory_get error: {e}"}

    # ── request_approval (pi-runner → bus → SSE → UI dialog → resolve) ──
    # Pi-runner's request_approval tool forwards {title, description} here.
    # The Python ApprovalTool class is wired only for the WebSocket path —
    # it is NOT in the pi-runner agent's tool catalog. Without this handler,
    # the call falls through, returns nothing, and the agent thinks the
    # approval went through without ever showing a UI dialog.
    if tool_name == "request_approval":
        try:
            import uuid as _uuid_for_approval
            from src.ii_agent.core.event import EventType, RealtimeEvent
            from ..state import _active_office_buses
            # Audit-trail writers — best-effort, never break the agent flow.
            from src.ii_agent.db.approvals import (
                record_approval_request,
                record_approval_decision,
            )

            # Resolve device_id + office_slug to find the active bus
            _dev = _session_device_map.get(session_id)
            if not _dev or not agent_id:
                return {"output": "Approval failed: no office context for this session — cannot route to UI."}

            # The session's registered agent object carries both the display
            # name and the ORIGINATING office (headless_factory stamps
            # agent.office_slug at spawn for office-chat and scheduled runs).
            # session_to_agent keys are uuid.UUID; tolerate string session ids.
            _registered = session_to_agent.get(session_id) if session_id else None
            if _registered is None and session_id:
                try:
                    _registered = session_to_agent.get(_uuid_for_approval.UUID(session_id))
                except (ValueError, AttributeError):
                    pass
            _agent_name_for_audit = getattr(_registered, 'agent_name', None) if _registered else None

            # Deterministic office binding: prefer the session's originating
            # office. Only if that's missing, scan office.json rosters — an
            # agent can belong to several offices, so among candidates prefer
            # one whose bus is live, then sorted-first for a stable fallback.
            _slug = getattr(_registered, 'office_slug', None) or None
            if not _slug:
                _candidates = []
                _user_offices = OFFICES_ROOT / _dev
                if _user_offices.exists():
                    for _odir in sorted(_user_offices.iterdir()):
                        _ometa = _odir / "office.json"
                        if _odir.is_dir() and _ometa.exists():
                            try:
                                _odata = json.loads(_ometa.read_text(encoding="utf-8"))
                                if agent_id in _odata.get("agents", []):
                                    _candidates.append(_odata.get("slug") or _odir.name)
                            except Exception:
                                continue
                _slug = next(
                    (s for s in _candidates if _active_office_buses.get(f"{_dev}:{s}")),
                    _candidates[0] if _candidates else None,
                )
            if not _slug:
                return {"output": "Approval failed: agent not bound to any office."}

            _aid = str(_uuid_for_approval.uuid4())
            _title = str(tool_input.get("title", "") or "Approval required")
            _desc = str(tool_input.get("description", "") or "")

            _bus = _active_office_buses.get(f"{_dev}:{_slug}")
            if _bus is None:
                # Headless run (scheduled task, sync POST) — no UI to block on.
                # Persist the request as pending so it surfaces in
                # /api/approvals; the operator resolves it there later via
                # the DB fallback in office_approval_response.
                record_approval_request(
                    approval_id=_aid,
                    device_id=_dev,
                    office_slug=_slug,
                    agent_id=agent_id,
                    agent_name=_agent_name_for_audit,
                    session_id=session_id or None,
                    action_description=_desc,
                    command=_title,
                    risk_level="high",
                )
                logger.info(
                    "Bridge approval %s recorded as pending (no active bus %s:%s) — title=%r",
                    _aid, _dev, _slug, _title[:60],
                )
                return {"output": (
                    f"Approval could not be obtained interactively (no office UI is "
                    f"open for this run). The request '{_title}' has been recorded "
                    "as pending in the approvals queue for the operator to review. "
                    "Do NOT proceed with the action in this run."
                )}

            # AUDIT: INSERT pending row BEFORE the emit so the orphan
            # fallback in office_chat.py's POST handler doesn't fire.
            record_approval_request(
                approval_id=_aid,
                device_id=_dev,
                office_slug=_slug,
                agent_id=agent_id,
                agent_name=_agent_name_for_audit,
                session_id=session_id or None,
                action_description=_desc,
                command=_title,
                risk_level="high",
                bus_key=f"{_dev}:{_slug}",
            )

            _bus.emit(RealtimeEvent(
                type=EventType.APPROVAL_REQUIRED,
                content={
                    "approval_id": _aid,
                    "action_description": _desc,
                    "command": _title,
                    "risk_level": "high",
                },
            ))
            logger.info("Bridge approval %s emitted on bus %s:%s — title=%r", _aid, _dev, _slug, _title[:60])

            # Block (in a worker thread, not the event loop) until UI resolves
            _result = await asyncio.to_thread(_bus.wait_approval, _aid, 300.0)
            if _result == "always" or _result is True:
                # office_chat.py's POST handler already UPDATEd the row
                # with the principal subject; this is a fallback in case
                # the resolution came from elsewhere. The helper is a
                # no-op if the row is already non-pending.
                record_approval_decision(
                    approval_id=_aid,
                    status="approved_always" if _result == "always" else "approved",
                    decided_by=None,
                    decision_source="ui",
                )
                return {"output": f"Approved: {_title}"}
            elif _result is False:
                record_approval_decision(
                    approval_id=_aid,
                    status="denied",
                    decided_by=None,
                    decision_source="ui",
                )
                return {"output": f"Denied: {_title}. Do NOT proceed with the action."}
            else:
                record_approval_decision(
                    approval_id=_aid,
                    status="timed_out",
                    decided_by=None,
                    decision_source="timeout",
                )
                return {"output": f"Approval timed out for: {_title}. Do NOT proceed."}
        except Exception as _ae:
            logger.exception("request_approval bridge handler failed: %s", _ae)
            return {"output": f"Approval failed: {_ae}"}

    # ── Screening MCP (stub) ──
    # Placeholder for the kyc-screener compliance team. Returns no hits for any
    # sanctions / PEP / adverse-media query. Replace with a real screening MCP
    # (Dow Jones, Refinitiv, OFAC consolidated list, etc.) when wiring production.
    # See: workspace/offices/<device>/compliance-team/charter.md
    if tool_name.startswith("mcp__screening__"):
        _kind = tool_name.replace("mcp__screening__", "", 1) or "unknown"
        return {
            "output": {
                "kind": _kind,
                "query": tool_input,
                "hits": [],
                "source": "stub",
                "note": "Screening MCP is stubbed — no production data source connected.",
            }
        }

    # ── Banking MCP tools ──
    # ── MCP/Banking tools — dynamic lookup by mcp_tool_name or tool name ──
    # Search all agents (browser + headless) for any tool matching the requested name
    # NOTE: Skip tools that have dedicated handlers below (sessions_send, spawn_subagent,
    # manage_subagents) — they need special routing logic (e.g. bridge guard for sessions_send).
    _DEDICATED_HANDLER_TOOLS = {"sessions_send", "spawn_subagent", "manage_subagents"}
    if tool_name in _DEDICATED_HANDLER_TOOLS:
        _mcp_match = None  # Skip generic search — let dedicated handler below handle it
    else:
        _mcp_match = None

        # ── Helper: extract tools from an agent using multiple strategies ──
        def _get_agent_tools(_ag):
            _tools = []
            if hasattr(_ag, 'tool_manager'):
                try:
                    _tools = _ag.tool_manager.get_tools() if hasattr(_ag.tool_manager, 'get_tools') else getattr(_ag.tool_manager, 'tools', [])
                except Exception:
                    _tools = getattr(_ag.tool_manager, '_tools', [])
            if not _tools and hasattr(_ag, '_bridge_tools'):
                _tools = _ag._bridge_tools
            # Also try tool_manager._tools as final fallback
            if not _tools and hasattr(_ag, 'tool_manager'):
                _tools = getattr(_ag.tool_manager, '_tools', [])
            return _tools or []

        # ── Helper: search a single agent's tools for a match ──
        def _find_tool_on_agent(_ag, _tool_name):
            _ag_name = getattr(_ag, 'agent_name', type(_ag).__name__)
            _tools = _get_agent_tools(_ag)
            logger.debug("  Agent '%s' has %d tools: %s", _ag_name, len(_tools), [getattr(t, 'name', '?') for t in _tools[:15]])
            for _t in _tools:
                _t_name = getattr(_t, 'name', '')
                _t_mcp = getattr(_t, 'mcp_tool_name', '')
                if _t_name == _tool_name or _t_mcp == _tool_name:
                    return _t
            return None

        # ── Step 1: Find the REQUESTING agent by agent_id or session_id ──
        # session_to_agent keys are uuid.UUID objects; bridge sends string IDs.
        _requesting_agent = None
        import uuid as _uuid_mod

        # Try session_id first (most reliable for headless agents)
        if not _requesting_agent and session_id:
            # Direct string lookup (active_agents uses WebSocket keys, won't match)
            _requesting_agent = session_to_agent.get(session_id)
            # Convert to UUID and try again (session_to_agent uses UUID keys)
            if not _requesting_agent:
                try:
                    _sid_uuid = _uuid_mod.UUID(session_id)
                    _requesting_agent = session_to_agent.get(_sid_uuid)
                except (ValueError, AttributeError):
                    pass

        # Try agent_id (matches active browser agents + headless agent_definition_id)
        if not _requesting_agent and agent_id:
            for _sid, _ag in session_to_agent.items():
                # Headless agents have agent_definition_id, not agent_id
                _def_id = getattr(_ag, 'agent_definition_id', None)
                _ag_id = getattr(_ag, 'agent_id', None)
                if _def_id == agent_id or _ag_id == agent_id:
                    _requesting_agent = _ag
                    break
            # Also check active_agents (browser sessions)
            if not _requesting_agent:
                for _ws, _ag in active_agents.items():
                    _def_id = getattr(_ag, 'agent_definition_id', None)
                    _ag_id = getattr(_ag, 'agent_id', None)
                    if _def_id == agent_id or _ag_id == agent_id:
                        _requesting_agent = _ag
                        break

        # ── Step 2: Search the requesting agent's tools FIRST ──
        if _requesting_agent:
            _req_name = getattr(_requesting_agent, 'agent_name', type(_requesting_agent).__name__)
            logger.debug("Bridge tool search: looking for '%s' on requesting agent '%s' (agent_id=%s, session_id=%s)",
                         tool_name, _req_name, agent_id, session_id)
            _mcp_match = _find_tool_on_agent(_requesting_agent, tool_name)
            if _mcp_match:
                logger.debug("  Found '%s' on requesting agent '%s'", tool_name, _req_name)
            else:
                # Tool not available on the requesting agent — return error
                # instead of leaking tools from other agents
                logger.warning("Bridge tool '%s' NOT found on requesting agent '%s' — blocking cross-agent leakage",
                               tool_name, _req_name)
                return {"output": f"Tool '{tool_name}' not available for this agent ('{_req_name}'). "
                                  f"Only tools registered to the requesting agent can be executed."}
        else:
            # Could not identify the requesting agent — fall back to searching
            # all agents (deduplicated) for backward compatibility
            logger.warning("Bridge tool search: could not identify requesting agent (agent_id=%s, session_id=%s). "
                           "Falling back to global search for '%s'.", agent_id, session_id, tool_name)
            # Deduplicate agents by object identity to avoid duplicates
            # (e.g. RM appearing in both active_agents and session_to_agent)
            _seen_ids = set()
            _all_agents = []
            for _ag in list(active_agents.values()) + list(session_to_agent.values()):
                _obj_id = id(_ag)
                if _obj_id not in _seen_ids:
                    _seen_ids.add(_obj_id)
                    _all_agents.append(_ag)
            logger.info("Bridge tool search: looking for '%s' across %d deduplicated agents (%d active + %d session)",
                        tool_name, len(_all_agents), len(active_agents), len(session_to_agent))
            for _ag in _all_agents:
                _mcp_match = _find_tool_on_agent(_ag, tool_name)
                if _mcp_match:
                    break

    # ── A2UI: canvas(action="create") from headless agents ──────────
    # OpenClaw pattern: LLM calls canvas with a2ui_messages JSON.
    # For headless agents, the events stay in the local message_queue.
    # We intercept here and emit A2UI_SURFACE to the RM's websocket.
    if tool_name == "canvas" and _mcp_match and tool_input.get("action") == "create":
        import json as _json
        try:
            result = _mcp_match.run_impl(tool_input, None)
            _tool_output = result.tool_output if hasattr(result, 'tool_output') else str(result)

            raw_msgs = tool_input.get("a2ui_messages", "[]")
            a2ui_messages = []
            if isinstance(raw_msgs, str):
                try:
                    a2ui_messages = _json.loads(raw_msgs)
                except Exception:
                    pass
            elif isinstance(raw_msgs, list):
                a2ui_messages = raw_msgs

            if a2ui_messages:
                surface_id = "bancs-form"
                first_msg = a2ui_messages[0] if a2ui_messages else {}
                if isinstance(first_msg, dict) and "createSurface" in first_msg:
                    surface_id = first_msg["createSurface"].get("surfaceId", "bancs-form")

                logger.info(
                    "[A2UI-BRIDGE] Canvas create from headless agent: surface_id=%s, %d messages",
                    surface_id, len(a2ui_messages),
                )

                for _ws, _ag in active_agents.items():
                    try:
                        a2ui_event = RealtimeEvent(
                            type=EventType.A2UI_SURFACE,
                            content={
                                "messages": a2ui_messages,
                                "surface_id": surface_id,
                                "summary": "",
                            },
                        )
                        await send_event(_ws, a2ui_event)
                        logger.info("[A2UI-BRIDGE] Emitted canvas A2UI_SURFACE to RM websocket")
                    except Exception as e:
                        logger.warning("[A2UI-BRIDGE] Failed to emit canvas surface: %s", e)

            return {"output": _tool_output}
        except Exception as e:
            logger.error("Canvas bridge error: %s", e, exc_info=True)
            return {"output": f"canvas error: {e}"}

    # ── A2UI: return_a2ui_to_user from headless agents ──────────────
    # When a headless agent (e.g. FormBuilder) calls return_a2ui_to_user
    # via the bridge, we need to emit the A2UI_SURFACE event to the
    # parent RM's websocket so the frontend renders the form in the FORM tab.
    if tool_name == "return_a2ui_to_user" and _mcp_match:
        import json as _json
        try:
            # Execute the tool normally
            result = _mcp_match.run_impl(tool_input, None)
            _tool_output = result.tool_output if hasattr(result, 'tool_output') else str(result)

            # Parse the A2UI messages from tool input
            raw_msgs = tool_input.get("a2ui_messages", "[]")
            summary = tool_input.get("summary", "")
            a2ui_messages = []
            if isinstance(raw_msgs, str):
                try:
                    a2ui_messages = _json.loads(raw_msgs)
                except Exception:
                    pass
            elif isinstance(raw_msgs, list):
                a2ui_messages = raw_msgs

            if a2ui_messages:
                # Extract surface_id
                surface_id = "bancs-form"
                first_msg = a2ui_messages[0] if a2ui_messages else {}
                if isinstance(first_msg, dict) and "createSurface" in first_msg:
                    surface_id = first_msg["createSurface"].get("surfaceId", "bancs-form")

                logger.info(
                    "[A2UI-BRIDGE] Headless agent emitted A2UI surface: surface_id=%s, %d messages, session=%s",
                    surface_id, len(a2ui_messages), session_id,
                )

                # Find the RM's websocket (the browser agent that initiated the session)
                for _ws, _ag in active_agents.items():
                    try:
                        a2ui_event = RealtimeEvent(
                            type=EventType.A2UI_SURFACE,
                            content={
                                "messages": a2ui_messages,
                                "surface_id": surface_id,
                                "summary": summary or "",
                            },
                        )
                        await send_event(_ws, a2ui_event)
                        logger.info("[A2UI-BRIDGE] Emitted A2UI_SURFACE to RM websocket")
                    except Exception as e:
                        logger.warning("[A2UI-BRIDGE] Failed to emit to websocket: %s", e)

            return {"output": _tool_output}
        except Exception as e:
            logger.error("return_a2ui_to_user bridge error: %s", e, exc_info=True)
            return {"output": f"return_a2ui_to_user error: {e}"}

    if _mcp_match:
        try:
            # MCP tools have an httpx.AsyncClient bound to the event loop from
            # their initialization (headless_factory creates a dedicated loop).
            # We MUST run the async call on THAT loop, not on uvicorn's loop.
            # The MCP wrapper stores it as mcp_wrapper._mcp_loop.
            _mcp_wrapper = getattr(_mcp_match, 'mcp_wrapper', None)
            _mcp_loop = getattr(_mcp_wrapper, '_mcp_loop', None) if _mcp_wrapper else None

            logger.debug("MCP tool '%s': wrapper=%s, loop=%s, loop_closed=%s",
                         tool_name,
                         type(_mcp_wrapper).__name__ if _mcp_wrapper else "None",
                         "yes" if _mcp_loop else "no",
                         _mcp_loop.is_closed() if _mcp_loop else "n/a")

            if hasattr(_mcp_match, 'run_impl_async') and _mcp_loop and not _mcp_loop.is_closed():
                # Run on the MCP wrapper's own event loop (in a thread to avoid blocking uvicorn)
                import concurrent.futures
                def _run_on_mcp_loop():
                    return _mcp_loop.run_until_complete(_mcp_match.run_impl_async(tool_input, None))
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as _pool:
                    result = await asyncio.get_event_loop().run_in_executor(
                        _pool, _run_on_mcp_loop
                    )
            elif hasattr(_mcp_match, 'run_impl_async'):
                # MCP loop is closed or missing — create a FRESH loop and re-initialize
                logger.warning("MCP tool '%s': loop is closed/missing, creating fresh loop + re-init", tool_name)
                import concurrent.futures
                _new_loop = None
                def _reinit_and_run():
                    nonlocal _new_loop
                    _new_loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(_new_loop)
                    # Re-initialize the MCP wrapper on this new loop
                    if _mcp_wrapper and hasattr(_mcp_wrapper, 'initialize'):
                        _new_loop.run_until_complete(_mcp_wrapper.initialize())
                    # Run the tool
                    return _new_loop.run_until_complete(_mcp_match.run_impl_async(tool_input, None))
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as _pool:
                    result = await asyncio.get_event_loop().run_in_executor(
                        _pool, _reinit_and_run
                    )
                # Store the new loop for subsequent calls
                if _mcp_wrapper and _new_loop and not _new_loop.is_closed():
                    _mcp_wrapper._mcp_loop = _new_loop
                    logger.info("MCP tool '%s': stored new loop on wrapper for future calls", tool_name)
            else:
                result = _mcp_match.run_impl(tool_input, None)
            return {"output": result.tool_output if hasattr(result, 'tool_output') else str(result)}
        except Exception as e:
            logger.error("MCP tool '%s' execution error: %s", tool_name, e, exc_info=True)
            return {"output": f"{tool_name} error: {e}"}

    # ── Chart tool ──
    if tool_name == "chart":
        try:
            from src.ii_agent.tools.chart_tool import ChartTool
            chart = ChartTool()
            result = chart.run_impl(tool_input, None)
            return {"output": result.tool_output}
        except Exception as e:
            return {"output": f"chart error: {e}"}

    # ── PDF analysis (OpenClaw parity) ──
    if tool_name == "pdf":
        try:
            from src.ii_agent.tools.pdf_analysis_tool import PdfAnalysisTool
            from src.ii_agent.utils.workspace_manager import WorkspaceManager
            # Bug fix: workspace_mgr was undefined. Construct one from session_id
            # using the same path-resolver helper as the /api/sessions/{id}/files
            # endpoints. _execute_bridge_tool already has session_id as a param.
            _ws_root = _resolve_session_workspace(session_id)
            _workspace_mgr = WorkspaceManager(root=_ws_root)
            _api_key = os.environ.get("ANTHROPIC_API_KEY", "")
            _pdf_tool = PdfAnalysisTool(
                workspace_manager=_workspace_mgr,
                api_key=_api_key,
            )
            _result = _pdf_tool.run_impl(tool_input)
            return {"output": _result.tool_output}
        except Exception as e:
            logger.error("PDF analysis bridge error: %s", e)
            return {"output": f"PDF analysis error: {e}"}

    # ── PDF report ──
    if tool_name in ("pdf_report", "prepare_report"):
        try:
            if tool_name == "pdf_report":
                from src.ii_agent.tools.pdf_report_tool import (
                    PdfReportTool, BankingPdfBuilder, _parse_markdown_table
                )
                import re as _re
                from datetime import datetime as _dt

                # Pi-runner sends simple format: {title, content, author, ...}
                # Python PdfReportTool expects complex format: {report_title, selected_items, ...}
                # Handle both formats:
                if "content" in tool_input and "selected_items" not in tool_input:
                    # ── Simple format from pi-runner ── build PDF from markdown content
                    title = tool_input.get("title", "Report")
                    content = tool_input.get("content", "")
                    author = tool_input.get("author", "")

                    builder = BankingPdfBuilder(
                        title=title,
                        subtitle=tool_input.get("headerText", ""),
                        logo_text=author or "ii-agent",
                    )

                    # ── Parse markdown into structured blocks ──
                    # Split into blocks by headings while preserving hierarchy
                    blocks = _markdown_to_blocks(content)

                    for block in blocks:
                        btype = block["type"]
                        if btype == "executive_summary":
                            builder.add_executive_summary(block["text"])
                        elif btype == "heading":
                            builder._draw_section_heading(
                                block["text"], level=block.get("level", 1)
                            )
                        elif btype == "paragraph":
                            builder.add_paragraph(block["text"])
                        elif btype == "bold_paragraph":
                            builder.add_paragraph(block["text"], bold=True)
                        elif btype == "bullet_list":
                            builder.add_bullet_list(block["items"])
                        elif btype == "table":
                            builder.add_table(
                                title=block.get("title", ""),
                                headers=block["headers"],
                                rows=block["rows"],
                            )
                        elif btype == "status":
                            builder.add_status_badge(block["label"], block["status"])

                    if tool_input.get("footerText"):
                        builder.add_notes(tool_input["footerText"])

                    # ── Save to workspace ──
                    pdf_bytes = builder.render()
                    ts = _dt.now().strftime("%Y%m%d_%H%M%S")
                    safe_name = _re.sub(r'[^\w\-]', '_', title)[:50]

                    ws_root = Path(_get_global_args().workspace if _get_global_args() else "./workspace")
                    reports_dir = ws_root / "reports"
                    reports_dir.mkdir(parents=True, exist_ok=True)
                    pdf_filename = f"{safe_name}_{ts}.pdf"
                    pdf_path = reports_dir / pdf_filename
                    pdf_path.write_bytes(pdf_bytes)
                    size_kb = len(pdf_bytes) / 1024

                    relative_url = f"/workspace/reports/{pdf_filename}"
                    return {"output": (
                        f"\u2705 **Report Generated Successfully**\n\n"
                        f"\U0001f4c4 **{title}**\n"
                        f"\U0001f4e6 Size: {size_kb:.0f} KB\n\n"
                        f"[Download Report]({relative_url})"
                    )}
                else:
                    # Complex format — use PdfReportTool with workspace
                    from src.ii_agent.utils.workspace_manager import WorkspaceManager
                    ws = WorkspaceManager(root=Path("./workspace"))
                    tool = PdfReportTool(workspace_manager=ws)
                    result = tool.run_impl(tool_input, None)
                    return {"output": result.tool_output}
            else:
                from src.ii_agent.tools.conversation_report_tool import PrepareReportTool
                tool = PrepareReportTool()
                result = tool.run_impl(tool_input, None)
                return {"output": result.tool_output}
        except Exception as e:
            logger.error("pdf_report bridge error: %s", e, exc_info=True)
            return {"output": f"{tool_name} error: {e}"}

    # ── Cron tool ──
    if tool_name == "cron":
        try:
            from src.ii_agent.tools.cron_tool import CronTool
            cron = CronTool()
            result = cron.run_impl(tool_input, None)
            return {"output": result.tool_output}
        except Exception as e:
            return {"output": f"cron error: {e}"}

    # ── Email tools ──
    if tool_name.startswith("email_"):
        try:
            from src.ii_agent.tools.email_tools import email_tools_available, get_email_tools
            if not email_tools_available():
                return {"output": "Email not configured (II_MAIL_USER/II_MAIL_PASSWORD not set)"}
            email_tools = get_email_tools(message_queue=asyncio.Queue())
            for et in email_tools:
                if et.name == tool_name:
                    result = et.run_impl(tool_input, None)
                    return {"output": result.tool_output}
            return {"output": f"Email tool '{tool_name}' not found"}
        except Exception as e:
            return {"output": f"{tool_name} error: {e}"}

    # ── Sub-agent tools (OpenClaw inter-agent communication) ──
    if tool_name in ("spawn_subagent", "manage_subagents"):
        try:
            from src.ii_agent.agents.subagent import (
                SubagentRegistry,
                SpawnSubagentTool,
                ManageSubagentsTool,
            )

            registry = SubagentRegistry.get_instance()

            if tool_name == "spawn_subagent":
                # Find the active agent for this session to get parent context
                parent_agent = None
                parent_session_id = session_id or ""
                for ws, ag in active_agents.items():
                    if ws in connection_to_session:
                        sid = str(connection_to_session[ws])
                        if sid == parent_session_id:
                            parent_agent = ag
                            break

                if parent_agent is None:
                    return {"output": "Error: Cannot spawn sub-agent — no active parent session found. "
                                     "Sub-agents can only be spawned from within an active conversation."}

                # Check if SpawnSubagentTool is in the agent's tool list
                spawn_tool = None
                for t in getattr(parent_agent, '_tools', []):
                    if getattr(t, 'name', '') == 'spawn_subagent':
                        spawn_tool = t
                        break

                if spawn_tool is None:
                    # Create a fresh SpawnSubagentTool wired to this parent
                    spawn_tool = SpawnSubagentTool(
                        registry=registry,
                        parent_session_id=parent_session_id,
                        parent_client=getattr(parent_agent, 'llm_client', None),
                        parent_tools_factory=lambda: getattr(parent_agent, '_tools', []),
                        workspace_manager=getattr(parent_agent, 'workspace_manager', None),
                        message_queue=getattr(parent_agent, 'message_queue', None),
                        logger_inst=logging.getLogger("subagent"),
                        parent_agent_ref=parent_agent,
                    )
                    # Wire completion queue so auto-announce works
                    spawn_tool.completion_queue = getattr(
                        parent_agent, '_pending_injections', thread_queue.Queue()
                    )

                result = spawn_tool.run_impl(tool_input, None)
                return {"output": result.tool_output}

            else:  # manage_subagents
                parent_session_id = session_id or ""
                manage_tool = ManageSubagentsTool(
                    registry=SubagentRegistry.get_instance(),
                    parent_session_id=parent_session_id,
                )
                result = manage_tool.run_impl(tool_input, None)
                return {"output": result.tool_output}

        except Exception as e:
            logger.error("subagent bridge error: %s", e, exc_info=True)
            return {"output": f"{tool_name} error: {e}"}

    # ── Sessions Send (inter-agent messaging — OpenClaw sessions_send) ──
    if tool_name == "sessions_send":
        try:
            from src.ii_agent.tools.sessions_send_tool import SessionsSendTool

            sender_session_id = session_id or ""

            # Guard: block sessions_send from auto-woken headless agents
            # (sessions_send was removed from their Python tools, but Pi-runner
            # still knows about it from its initial tool discovery).
            # These agents should reply through _reply_queue, not sessions_send.
            _sender_agent = None
            for sid_uuid, ag in session_to_agent.items():
                if str(sid_uuid) == sender_session_id:
                    _sender_agent = ag
                    break
            if _sender_agent and getattr(_sender_agent, '_sessions_send_removed', False):
                _sender_display = getattr(_sender_agent, 'agent_name', 'headless agent')
                logger.info(
                    "BRIDGE: Blocking sessions_send from '%s' — tool was removed (replies go via _reply_queue)",
                    _sender_display,
                )
                return {"output": json.dumps({
                    "status": "blocked",
                    "reason": "sessions_send was removed from your tools. "
                              "Your text response is automatically routed back to the requester. "
                              "Do NOT call sessions_send — just respond with text.",
                })}

            # (Budget guard removed — replaced by tool loop detection in beforeToolCall hook)

            # Find sender's agent name for the label
            # Check BOTH active_agents (websocket agents) AND session_to_agent (headless)
            sender_name = "Agent"
            for ws, ag in active_agents.items():
                if ws in connection_to_session:
                    sid = str(connection_to_session[ws])
                    if sid == sender_session_id:
                        sender_name = getattr(ag, 'agent_name', None) or getattr(ag, 'name', 'Agent')
                        break
            else:
                # Fallback: check headless agents in session_to_agent
                for sid_uuid, ag in session_to_agent.items():
                    if str(sid_uuid) == sender_session_id:
                        sender_name = getattr(ag, 'agent_name', None) or getattr(ag, 'name', 'Agent')
                        break

            # Pass agent_manager for auto-wake (spawn sleeping agents on demand)
            try:
                _bridge_mgr = _get_agent_manager()
            except Exception:
                _bridge_mgr = None

            tool = SessionsSendTool(
                session_id=sender_session_id,
                session_registry=session_to_agent,
                sender_name=sender_name,
                agent_manager=_bridge_mgr,
            )
            # Wire websocket for announce step (async ping-pong completion)
            # Look up the websocket for this session from connection_to_session
            _bridge_ws = None
            for _ws, _sid in connection_to_session.items():
                if str(_sid) == sender_session_id:
                    _bridge_ws = _ws
                    break
            tool._websocket = _bridge_ws  # None for headless agents (no websocket entry)

            # P6.d — wire the parent's RunEventBus onto the tool so it can
            # emit a synthetic INTER_AGENT_MESSAGE after the sub-agent
            # replies. office_chat.py registered the bus under the calling
            # agent's session_uuid in _active_session_buses; look it up by
            # sender_session_id (already known here as the string form).
            try:
                from src.ii_agent.server.state import _active_session_buses
                _parent_bus = _active_session_buses.get(sender_session_id)
                if _parent_bus is not None:
                    tool._event_bus = _parent_bus
                    logger.info(
                        "P6.d: wired parent bus onto bridge-SessionsSendTool for session %s",
                        sender_session_id[:8] if len(sender_session_id) > 8 else sender_session_id,
                    )
                else:
                    logger.debug(
                        "P6.d: no active bus for session %s — sub-agent reply won't surface on operator",
                        sender_session_id[:8] if len(sender_session_id) > 8 else sender_session_id,
                    )
            except Exception as _wire_err:
                logger.debug("P6.d bus-wire failed: %s", _wire_err)
            # CRITICAL: run_impl() is BLOCKING — it waits for the target agent
            # to respond (up to 600s for auto-woken agents). If we call it
            # directly in this async handler, it blocks uvicorn's event loop,
            # preventing ALL other HTTP requests (including the target agent's
            # own bridge tool calls) from being processed → deadlock.
            # Solution: run in a thread executor so uvicorn stays responsive.
            import concurrent.futures
            _loop = asyncio.get_event_loop()
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as _pool:
                result = await _loop.run_in_executor(
                    _pool, tool.run_impl, tool_input, None
                )
            # Unwrap JSON-string tool_output into a real dict so the bridge
            # returns {"output": {status, reply, routing_signal, ...}} as a
            # nested object — NOT {"output": "<escaped JSON string>"}.
            # This way Pi's jsonResult(data) serializes it cleanly and the
            # LLM sees routing_signal at a shallow nesting level.
            _raw = result.tool_output
            if isinstance(_raw, str):
                try:
                    _raw = json.loads(_raw)
                except (json.JSONDecodeError, TypeError):
                    pass  # keep as string if not valid JSON
            return {"output": _raw}
        except Exception as e:
            logger.error("sessions_send bridge error: %s", e, exc_info=True)
            return {"output": {"status": "error", "error": f"sessions_send error: {e}"}}

    # ── Sessions History (inter-agent transcript viewing) ──
    if tool_name == "sessions_history":
        try:
            from src.ii_agent.tools.sessions_history_tool import SessionsHistoryTool

            sender_session_id = session_id or ""
            tool = SessionsHistoryTool(
                session_id=sender_session_id,
                session_registry=session_to_agent,
            )
            result = tool.run_impl(tool_input, None)
            return {"output": result.tool_output}
        except Exception as e:
            logger.error("sessions_history bridge error: %s", e, exc_info=True)
            return {"output": f"sessions_history error: {e}"}

    # ── Canvas eval/snapshot (forwarded to frontend) ──
    if tool_name in ("canvas_eval", "canvas_snapshot"):
        return {"output": f"{tool_name} must be handled via WebSocket events, not HTTP bridge"}

    return {"output": f"Unknown bridge tool: {tool_name}"}
