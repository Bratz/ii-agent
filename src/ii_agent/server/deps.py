"""
Shared helpers extracted from ws_server.py during the Phase 1 foundation
refactor (see tasks/ws-extraction-todo.md).

Anything used by more than one route handler — or anything that future
routers will need — lives here. Routers import from `deps`; `deps` imports
from `state` and `constants` only.

Source line references (against the `pre-ws-extraction` snapshot of
ii-agent/ws_server.py):
  136   _estimate_query_complexity
  291   _pending_reply_get
  304   _pending_reply_set
  318   _pending_reply_clear
  328   _looks_like_awaiting_reply
  359   _broadcast_reauth_needed
  448   send_event
  468   send_error_event
  485   normalize_model_name
  507   map_model_name_to_client
  618   get_prompt_with_ui_mode
  3699  _resolve_session_workspace
  3730  _validate_session_owner
  3955  _get_agent_manager
  4521  _office_path
  4525  _slugify
  4916  _prune_office_drops

Deferred to Phase 4 (office_chat extraction):
  5431  _chunk_text         — only used by office_chat_stream
  6753  _markdown_to_blocks — only used by office_chat PDF export

Deferred to Phase 5 (websocket extraction):
  6875  _execute_bridge_tool — too tightly coupled to /ws state
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re as _re
import time as _time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from fastapi import HTTPException, WebSocket

from src.ii_agent.core.event import EventType, RealtimeEvent
from src.ii_agent.llm.base import LLMClient

from . import state
from .constants import OFFICES_ROOT, _PENDING_REPLY_TTL_SECONDS

if TYPE_CHECKING:
    from src.ii_agent.db.pg_manager import AgentManager

logger = logging.getLogger(__name__)


def _get_global_args():
    """Return the live `global_args` from ws_server.

    Phase 1 deferral: `global_args` is rebound in `main()` and read in
    ~48 places across ws_server.py. Moving it cleanly into `state.py`
    requires refactoring all readers (deferred to Phase 2+). Until then,
    helpers that need it (`map_model_name_to_client`,
    `_resolve_session_workspace`) call this shim, which lazy-imports
    ws_server and reads the live module attribute. Cheap (cached
    import), correct (always sees the current rebind).
    """
    import ws_server  # noqa: WPS433 — intentional late import
    return ws_server.global_args


def _get_oauth_token_manager():
    """Return the live `oauth_token_manager` from ws_server.

    Same pattern as `_get_global_args`: rebound in `startup()`, read in a
    handful of places. Routers that need it (system.py for /api/oauth/status
    and /api/mcp/status) call this shim instead of import-by-name (which
    would bind to `None` at import time).
    """
    import ws_server  # noqa: WPS433
    return ws_server.oauth_token_manager


def _get_oauth_available() -> bool:
    """Return the OAUTH_AVAILABLE flag from ws_server (set at module import)."""
    import ws_server  # noqa: WPS433
    return getattr(ws_server, "OAUTH_AVAILABLE", False)


# ---- Query complexity router (line 136) ---------------------------------
def _estimate_query_complexity(text: str) -> float:
    """Lightweight rule-based query complexity estimator for intelligent routing.

    Returns a score between 0.0 (trivial) and 1.0 (very complex). Used to
    decide whether to route a query to the simple or complex model.
    """
    if not text or not text.strip():
        return 0.0

    text_lower = text.lower()
    words = text.split()
    score = 0.0

    word_count = len(words)
    if word_count > 100:
        score += 0.3
    elif word_count > 50:
        score += 0.2
    elif word_count > 20:
        score += 0.1

    complex_markers = [
        "analyze", "compare", "evaluate", "synthesize", "design",
        "implement", "architecture", "strategy", "optimize", "refactor",
        "integrate", "migrate", "compliance", "audit", "reconcile",
        "workflow", "automate", "onboard", "kyc", "report",
    ]
    marker_count = sum(1 for m in complex_markers if m in text_lower)
    score += min(0.4, marker_count * 0.1)

    simple_markers = [
        "hello", "hi ", "hey", "what is", "who is", "when is",
        "thanks", "thank you", "ok", "yes", "no", "help",
        "check balance", "show", "list", "view", "status",
    ]
    simple_count = sum(1 for m in simple_markers if m in text_lower)
    score -= min(0.3, simple_count * 0.1)

    multi_step = _re.findall(r"(?:first|then|after that|next|finally|step \d)", text_lower)
    score += min(0.2, len(multi_step) * 0.05)

    if _re.search(r"```|def |class |function |import |SELECT |CREATE ", text):
        score += 0.2

    return max(0.0, min(1.0, score))


# ---- Sticky-reply helpers (lines 291–326) -------------------------------
def _pending_reply_get(device_id: str, office_slug: str) -> Optional[Dict[str, Any]]:
    """Return non-expired pending-reply target for this office, else None."""
    key = f"{device_id}:{office_slug}"
    entry = state._office_pending_reply.get(key)
    if not entry:
        return None
    if entry.get("expires_at", 0) < _time.time():
        state._office_pending_reply.pop(key, None)
        return None
    return entry


def _pending_reply_set(
    device_id: str, office_slug: str, agent_id: str, agent_name: str
) -> None:
    key = f"{device_id}:{office_slug}"
    state._office_pending_reply[key] = {
        "agent_id": agent_id,
        "agent_name": agent_name,
        "expires_at": _time.time() + _PENDING_REPLY_TTL_SECONDS,
    }
    logger.info(
        "Sticky reply target SET: %s → %s (TTL %ds)",
        key, agent_name, _PENDING_REPLY_TTL_SECONDS,
    )


def _pending_reply_clear(
    device_id: str, office_slug: str, reason: str = "consumed"
) -> None:
    key = f"{device_id}:{office_slug}"
    if key in state._office_pending_reply:
        prev = state._office_pending_reply.pop(key)
        logger.info(
            "Sticky reply target CLEARED: %s (was → %s, reason=%s)",
            key, prev.get("agent_name"), reason,
        )


def _looks_like_awaiting_reply(text: str) -> bool:
    """Heuristic: does this agent reply look like it's expecting a user response?

    Triggers on:
      - "[PROPOSE]" line (Repair Specialist patch proposal)
      - Trailing question mark in the last non-empty line
      - Explicit ask phrases: "approve?", "shall I proceed", "yes/no",
        "please confirm", "ok to submit"
    """
    if not text:
        return False
    t = text.strip()
    if "[PROPOSE]" in t:
        return True
    last_line = next(
        (ln.strip() for ln in reversed(t.splitlines()) if ln.strip()),
        "",
    )
    if last_line.endswith("?"):
        return True
    lower = t.lower()
    for phrase in (
        "approve?", "shall i proceed", "shall i submit", "yes/no",
        "please confirm", "ok to submit", "ok to proceed",
        "do you want me to", "should i submit", "should i proceed",
    ):
        if phrase in lower:
            return True
    return False


# ---- OAuth re-auth broadcast (line 359) ---------------------------------
def _broadcast_reauth_needed() -> None:
    """Notify all connected WebSocket clients that re-authentication is required."""
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        return

    async def _send():
        msg = json.dumps({
            "type": "reauth_required",
            "message": "OAuth token expired. Please re-authenticate.",
        })
        for ws in list(state.active_mcp_wrappers.keys()):
            try:
                await ws.send_text(msg)
            except Exception:
                pass

    if loop.is_running():
        loop.create_task(_send())
    else:
        loop.run_until_complete(_send())


# ---- WebSocket event sending (lines 448, 468) ---------------------------
async def send_event(websocket: WebSocket, event: RealtimeEvent) -> None:
    """Send a RealtimeEvent to the websocket."""
    try:
        message = {
            "type": event.type.value,
            "content": event.content or {},
        }
        await websocket.send_json(message)
        _evt_type = event.type.value
        logger.debug(
            f"Sent event: type={_evt_type}, "
            f"content_keys={list(event.content.keys()) if event.content else []}"
        )
        if _evt_type in ("agent_response", "agent_thinking", "tool_result") and event.content:
            _text = event.content.get("text", event.content.get("result", ""))
            if _text:
                _preview = _text[:500] + ("..." if len(_text) > 500 else "")
                logger.info(f"[WS:{_evt_type}] {_preview}")
    except Exception as e:
        logger.error(f"Error sending event: {e}")


async def send_error_event(
    websocket: WebSocket,
    message: str,
    error_type: str = "error",
    suggestions: Optional[List[str]] = None,
    **kwargs,
) -> None:
    """Send error event in expected format."""
    content: Dict[str, Any] = {
        "message": message,
        "error_type": error_type,
    }
    if suggestions:
        content["suggestions"] = suggestions
    content.update(kwargs)

    event = RealtimeEvent(type=EventType.ERROR, content=content)
    await send_event(websocket, event)


# ---- Model routing (lines 485–615) --------------------------------------
def normalize_model_name(model_name: str) -> str:
    """Normalize frontend model names to backend TEE variants."""
    model_mapping = {
        "chutes-deepseek-ai/DeepSeek-R1": "deepseek-ai/DeepSeek-R1-0528-TEE",
        "deepseek-ai/DeepSeek-R1": "deepseek-ai/DeepSeek-R1-0528-TEE",
        "deepseek-ai/DeepSeek-R1-0528": "deepseek-ai/DeepSeek-R1-0528-TEE",
        "deepseek-ai/DeepSeek-V3-0324": "deepseek-ai/DeepSeek-V3-0324-TEE",
        "deepseek-ai/DeepSeek-V3-Chat": "deepseek-ai/DeepSeek-V3-0324-TEE",
        "deepseek-ai/DeepSeek-R1-0528-TEE": "deepseek-ai/DeepSeek-R1-0528-TEE",
        "deepseek-ai/DeepSeek-V3-0324-TEE": "deepseek-ai/DeepSeek-V3-0324-TEE",
        "claude-sonnet-4@20250514": "claude-3-5-sonnet-20241022",
        "claude-opus-4@20250514": "claude-3-opus-20240229",
        "claude-3-7-sonnet@20250219": "claude-3-sonnet-20240229",
        "gemini-2.5-pro-preview-05-06": "gemini-2.0-flash-exp",
        "gpt-4.1": "gpt-4-turbo-preview",
    }
    return model_mapping.get(model_name, model_name)


def map_model_name_to_client(model_name: str, ws_content: Dict[str, Any]) -> LLMClient:
    """Create an LLM client based on the model name and configuration."""
    from src.ii_agent.llm import get_client  # local to avoid heavy import at module load

    model_name = normalize_model_name(model_name)

    chutes_models = [
        "deepseek-ai/DeepSeek-V3-0324-TEE",
        "deepseek-ai/DeepSeek-R1-0528-TEE",
        "deepseek-ai/DeepSeek-V3-0324",
        "deepseek-ai/DeepSeek-V3-Chat",
        "deepseek-ai/DeepSeek-R1",
        "deepseek-ai/DeepSeek-R1-0528",
        "Qwen/Qwen3-235B-A22B-Thinking-2507",
        "Qwen/Qwen3-72B-Instruct",
        "Qwen/Qwen3-235B-A22B",
        "Qwen/Qwen3-235B-A22B-fp8-tput",
        "Qwen/Qwen2.5-VL-32B-Instruct",
        "chutesai/Llama-4-Maverick-17B-128E-Instruct-FP8",
        "claude-opus-4-0",
        "google/gemini-2.5-pro-preview",
        "openai/gpt-4.1",
        "google/gemini-2.5-flash-preview-05-20:thinking",
    ]

    from src.ii_agent.llm.chutes_manager import get_chutes_manager
    _chutes_mgr = get_chutes_manager()
    if _chutes_mgr:
        for _live_model in _chutes_mgr.get_all_models():
            if _live_model not in chutes_models:
                chutes_models.append(_live_model)

    if model_name in chutes_models or "chutes" in ws_content.get("provider", "").lower():
        from src.ii_agent.llm.chutes_openai import ChutesOpenAIClient

        native_tool_models = [
            "deepseek-ai/DeepSeek-V3-0324-TEE",
            "deepseek-ai/DeepSeek-R1-0528-TEE",
            "deepseek-ai/DeepSeek-V3-0324",
            "deepseek-ai/DeepSeek-R1-0528",
            "Qwen/Qwen3-235B-A22B-Thinking-2507",
            "Qwen/Qwen3-72B-Instruct",
            "Qwen/Qwen3-235B-A22B-fp8-tput",
        ]
        use_native = ws_content.get("use_native_tool_calling", model_name in native_tool_models)

        _fallback_models = ws_content.get("fallback_models")
        if _fallback_models is None and _chutes_mgr:
            _live_fallbacks = _chutes_mgr.get_fallback_models()
            _fallback_models = _live_fallbacks if _live_fallbacks else None

        return ChutesOpenAIClient(
            model_name=model_name,
            max_retries=ws_content.get("max_retries", 3),
            use_caching=ws_content.get("use_caching", True),
            fallback_models=_fallback_models,
            test_mode=ws_content.get("test_mode", False),
            no_fallback=ws_content.get("no_fallback", False),
            use_native_tool_calling=use_native,
            thinking_tokens=ws_content.get("tool_args", {}).get("thinking_tokens"),
        )
    elif "claude" in model_name:
        return get_client(
            "anthropic-direct",
            model_name=model_name,
            use_caching=False,
            project_id=_get_global_args().project_id,
            region=_get_global_args().region,
            thinking_tokens=ws_content.get("tool_args", {}).get("thinking_tokens", False),
        )
    elif "gemini" in model_name:
        return get_client(
            "gemini-direct",
            model_name=model_name,
            project_id=_get_global_args().project_id,
            region=_get_global_args().region,
        )
    elif model_name in ["o3", "o4-mini", "gpt-4.1", "gpt-4o"]:
        return get_client(
            "openai-direct",
            model_name=model_name,
            azure_model=ws_content.get("azure_model", True),
            cot_model=ws_content.get("cot_model", False),
        )
    elif model_name in ["llama3.1:8b", "mistral:latest", "phi3:latest"] or any(
        m in model_name.lower() for m in ["llama", "mistral", "phi"]
    ):
        return get_client(
            "ollama",
            model_name=model_name,
            base_url=ws_content.get("ollama_base_url", "http://localhost:11434"),
        )
    else:
        raise ValueError(f"Unknown model name: {model_name}")


def get_prompt_with_ui_mode(base_prompt: str, ui_mode: str, log) -> str:
    """Apply UI mode instructions to the base prompt."""
    # Local import — these constants live in the prompts package and may be
    # absent in trimmed deployments; pull them at call time so import-time
    # failures don't break the whole deps module.
    try:
        from src.ii_agent.prompts.ui_modes import (
            AGENTIC_UI_INSTRUCTIONS,
            TRADITIONAL_UI_INSTRUCTIONS,
            AG_UI_ENFORCEMENT,
            CHART_INSTRUCTIONS,
        )
    except ImportError as _e:
        log.warning(f"[UI MODE] ui_modes import failed: {_e}; returning base_prompt")
        return base_prompt

    if not ui_mode:
        ui_mode = "traditional"

    log.info(f"[UI MODE] Applying {ui_mode} mode to prompt")

    if ui_mode == "agentic":
        if AGENTIC_UI_INSTRUCTIONS and AGENTIC_UI_INSTRUCTIONS.strip():
            prompt = base_prompt + "\n\n" + AGENTIC_UI_INSTRUCTIONS + "\n\n" + AG_UI_ENFORCEMENT
            log.info(f"[UI MODE] Added agentic instructions (length: {len(AGENTIC_UI_INSTRUCTIONS)})")
        else:
            log.warning("[UI MODE] Agentic instructions are empty, using fallback")
            prompt = base_prompt + "\n\n" + TRADITIONAL_UI_INSTRUCTIONS
    else:
        prompt = base_prompt + "\n\n" + TRADITIONAL_UI_INSTRUCTIONS
        log.info(f"[UI MODE] Applied TRADITIONAL_UI_INSTRUCTIONS with NO --- rules")
        prompt = prompt + "\n\n" + CHART_INSTRUCTIONS

    log.debug(f"[UI MODE] Final prompt length: {len(prompt)}")
    log.debug(f"[UI MODE] Contains 'NEVER use ---': {'NEVER use ---' in prompt}")
    log.debug(f"[UI MODE] Contains 'TRADITIONAL OUTPUT MODE': {'TRADITIONAL OUTPUT MODE' in prompt}")

    return prompt


# ---- Session workspace helpers (lines 3699, 3730) -----------------------
def _resolve_session_workspace(session_id: str) -> Path:
    """Return the absolute Path of a session's workspace dir.

    Defense-in-depth: validates session_id is a UUID and the resolved
    target stays inside the configured workspace root. Raises
    ValueError on any suspicious input.
    """
    try:
        uuid.UUID(session_id)
    except (ValueError, AttributeError, TypeError) as _exc:
        raise ValueError("session_id is not a valid UUID") from _exc

    ws_root_str = None
    if _get_global_args() is not None and getattr(_get_global_args(), "workspace", None):
        ws_root_str = _get_global_args().workspace
    else:
        ws_root_str = os.environ.get("WORKSPACE_PATH", "./workspace")

    workspace_root = Path(ws_root_str).resolve()
    target = (workspace_root / session_id).resolve()

    if workspace_root != target and workspace_root not in target.parents:
        raise ValueError("session_id resolves outside workspace root")
    return target


def _validate_session_owner(session_id: str, owner_id: str):
    """Raise HTTPException(404) if session doesn't exist OR isn't owned by owner_id.

    Returns the PgSession row on success. Returning 404 (not 403) on
    owner mismatch avoids leaking session existence to other users.
    """
    if not owner_id:
        raise HTTPException(status_code=400, detail="owner_id query param required")
    try:
        sid = uuid.UUID(session_id)
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(status_code=404, detail="session not found")

    from src.ii_agent.db.memory_manager import MemoryManager
    mm = MemoryManager()
    session_row = mm.get_session(sid)
    if session_row is None:
        raise HTTPException(status_code=404, detail="session not found")
    if session_row.device_id != owner_id:
        raise HTTPException(status_code=404, detail="session not found")
    return session_row


# ---- Agent manager singleton (line 3955) --------------------------------
def _get_agent_manager() -> "AgentManager":
    """Lazily create a singleton AgentManager."""
    from src.ii_agent.db.pg_manager import AgentManager
    if not hasattr(_get_agent_manager, "_instance"):
        _get_agent_manager._instance = AgentManager()  # type: ignore[attr-defined]
    return _get_agent_manager._instance  # type: ignore[attr-defined]


# ---- Office filesystem helpers (lines 4521, 4525, 4916) -----------------
def _office_path(device_id: str, slug: str) -> Path:
    return OFFICES_ROOT / device_id / slug


def _slugify(name: str) -> str:
    slug = name.strip().lower()
    slug = _re.sub(r"[^a-z0-9]+", "-", slug).strip("-")
    return slug or "office"


def _prune_office_drops(drops_dir: Path, keep: int = 30) -> int:
    """Auto-archive oldest drops when the folder gets crowded.

    Keeps the newest `keep` files in drops/ and moves older ones to
    drops/archive/<YYYY-MM>/. Returns the number of files archived.
    """
    if not drops_dir.exists():
        return 0
    files = [f for f in drops_dir.iterdir() if f.is_file()]
    if len(files) <= keep:
        return 0
    files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    to_archive = files[keep:]
    archived = 0
    for f in to_archive:
        try:
            from datetime import datetime as _dt
            mtime = _dt.fromtimestamp(f.stat().st_mtime)
            archive_subdir = drops_dir / "archive" / mtime.strftime("%Y-%m")
            archive_subdir.mkdir(parents=True, exist_ok=True)
            target = archive_subdir / f.name
            if target.exists():
                stem, suffix = target.stem, target.suffix
                i = 1
                while (archive_subdir / f"{stem}_{i}{suffix}").exists():
                    i += 1
                target = archive_subdir / f"{stem}_{i}{suffix}"
            f.rename(target)
            archived += 1
        except Exception as _e:
            logger.warning("drops prune: failed to archive %s: %s", f.name, _e)
    if archived:
        logger.info("Pruned %d drop file(s) to %s/archive/", archived, drops_dir.parent.name)
    return archived


# ---- Office-chat helpers (line 4064, 5261; moved in Phase 4 prep) -------
def _chunk_text(text: str, chunk_size: int = 30) -> list:
    """Split text into word-boundary chunks of ~chunk_size chars.

    Used by office-chat-stream to emit text_delta SSE events for
    typewriter-style streaming into the chat bubble.
    """
    words = text.split()
    chunks, current = [], []
    length = 0
    for w in words:
        if length + len(w) + 1 > chunk_size and current:
            chunks.append(" ".join(current) + " ")
            current, length = [], 0
        current.append(w)
        length += len(w) + 1
    if current:
        chunks.append(" ".join(current))
    return chunks if chunks else [text]


def _markdown_to_blocks(md: str) -> list:
    """Parse markdown content into structured blocks for the PDF builder.

    Recognizes: headings, bullet lists, markdown tables, bold paragraphs,
    status lines (✅/❌/⚠️), and plain paragraphs.
    """
    blocks: list = []
    lines = md.split("\n")
    i = 0
    first_text_seen = False

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Heading
        hm = _re.match(r"^(#{1,3})\s+(.+)", stripped)
        if hm:
            level = len(hm.group(1))
            blocks.append({"type": "heading", "text": hm.group(2).strip(), "level": min(level, 2)})
            i += 1
            continue

        # Markdown table
        if stripped.startswith("|") and i + 1 < len(lines):
            table_lines = []
            j = i
            while j < len(lines) and lines[j].strip().startswith("|"):
                table_lines.append(lines[j].strip())
                j += 1
            if len(table_lines) >= 3:
                headers = [c.strip() for c in table_lines[0].split("|") if c.strip()]
                rows = []
                for tl in table_lines[2:]:
                    cells = [c.strip() for c in tl.split("|") if c.strip()]
                    if cells:
                        rows.append(cells)
                if headers and rows:
                    blocks.append({"type": "table", "headers": headers, "rows": rows, "title": ""})
                    i = j
                    continue

        # Bullet list
        if _re.match(r"^[-*•]\s+", stripped):
            items = []
            while i < len(lines):
                bm = _re.match(r"^[-*•]\s+(.*)", lines[i].strip())
                if bm:
                    item_text = bm.group(1)
                    item_text = _re.sub(r"\*\*([^*]+)\*\*", r"\1", item_text)
                    item_text = _re.sub(r"\*([^*]+)\*", r"\1", item_text)
                    items.append(item_text.strip())
                    i += 1
                elif lines[i].strip() == "":
                    i += 1
                    break
                else:
                    break
            blocks.append({"type": "bullet_list", "items": items})
            continue

        # Status line (✅ ❌ ⚠️)
        status_match = _re.match(r"^[✅✓☑]\s*(.+)", stripped) \
            or _re.match(r"^[❌✗☒]\s*(.+)", stripped) \
            or _re.match(r"^[⚠️⚡]\s*(.+)", stripped)
        if status_match:
            label = status_match.group(1).strip()
            label = _re.sub(r"\*\*([^*]+)\*\*", r"\1", label)
            if stripped[0] in "✅✓☑":
                blocks.append({"type": "status", "label": label, "status": "OK"})
            elif stripped[0] in "❌✗☒":
                blocks.append({"type": "status", "label": label, "status": "ERROR"})
            else:
                blocks.append({"type": "status", "label": label, "status": "WARNING"})
            i += 1
            continue

        # Bold standalone line
        if _re.match(r"^\*\*[^*]+\*\*\s*$", stripped):
            text = _re.sub(r"\*\*([^*]+)\*\*", r"\1", stripped)
            blocks.append({"type": "bold_paragraph", "text": text})
            i += 1
            continue

        # Plain paragraph
        para_lines = []
        while i < len(lines):
            cl = lines[i].strip()
            if not cl or cl.startswith("#") or cl.startswith("|") or _re.match(r"^[-*•]\s+", cl):
                break
            cl = _re.sub(r"\*\*([^*]+)\*\*", r"\1", cl)
            cl = _re.sub(r"\*([^*]+)\*", r"\1", cl)
            cl = _re.sub(r"`([^`]+)`", r"\1", cl)
            para_lines.append(cl)
            i += 1

        text = " ".join(para_lines).strip()
        if text:
            if not first_text_seen and not any(b["type"] == "heading" for b in blocks):
                blocks.append({"type": "executive_summary", "text": text})
                first_text_seen = True
            else:
                blocks.append({"type": "paragraph", "text": text})
                first_text_seen = True

    return blocks


__all__ = [
    "_estimate_query_complexity",
    "_pending_reply_get",
    "_pending_reply_set",
    "_pending_reply_clear",
    "_looks_like_awaiting_reply",
    "_broadcast_reauth_needed",
    "send_event",
    "send_error_event",
    "normalize_model_name",
    "map_model_name_to_client",
    "get_prompt_with_ui_mode",
    "_resolve_session_workspace",
    "_validate_session_owner",
    "_get_agent_manager",
    "_office_path",
    "_slugify",
    "_prune_office_drops",
    "_chunk_text",
    "_markdown_to_blocks",
]
