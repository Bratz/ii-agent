"""
Sessions router — extracted from ws_server.py during Phase 2.

Owns 4 routes:
  GET /api/sessions/{device_id}                       — Sessions for a device
  GET /api/sessions/{session_id}/events               — Session event log
  GET /api/sessions/{session_id}/files                — List workspace files
  GET /api/sessions/{session_id}/files/{filename}     — Serve a workspace file

Source line refs in pre-Phase-2 ws_server.py:
  3283, 3298, 3341, 3407
"""

from __future__ import annotations

import logging
import mimetypes as _mimetypes
from datetime import datetime

from fastapi import APIRouter, HTTPException
from starlette.responses import FileResponse

from ..constants import _MAX_WORKSPACE_FILE_BYTES
from ..deps import _resolve_session_workspace, _validate_session_owner

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/api/sessions/{device_id}")
async def get_sessions_by_device_id(device_id: str):
    """Get all sessions for a specific device ID."""
    try:
        from src.ii_agent.db.memory_manager import MemoryManager
        mm = MemoryManager()
        sessions = mm.get_sessions_for_device(device_id)
        return {"sessions": sessions}
    except Exception as e:
        logger.error(f"Error retrieving sessions: {str(e)}")
        raise HTTPException(
            status_code=500, detail=f"Error retrieving sessions: {str(e)}"
        )


@router.get("/api/sessions/{session_id}/events")
async def get_session_events(session_id: str):
    """Get all events for a specific session ID."""
    try:
        import uuid as _uuid_mod
        from src.ii_agent.db.memory_manager import MemoryManager
        mm = MemoryManager()
        sid = _uuid_mod.UUID(session_id)

        session_row = mm.get_session(sid)
        workspace_dir = session_row.workspace_dir if session_row else None

        events = mm.get_session_events(sid)
        event_list = [
            {
                "id": str(e.id),
                "session_id": str(e.session_id),
                "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                "event_type": e.event_type,
                "event_payload": e.event_payload,
                "workspace_dir": workspace_dir,
            }
            for e in events
        ]
        return {"events": event_list}
    except Exception as e:
        logger.error(f"Error retrieving events: {str(e)}")
        raise HTTPException(
            status_code=500, detail=f"Error retrieving events: {str(e)}"
        )


@router.get("/api/sessions/{session_id}/files")
async def list_session_files(session_id: str, owner_id: str = ""):
    """List top-level files in a solo agent's workspace directory.

    Mirrors the /api/offices/{device_id}/{slug}/drops endpoint but for
    solo-agent (non-office) sessions. Top-level files only — sub-dirs
    like memory/ and uploaded_files/ are excluded.
    """
    _validate_session_owner(session_id, owner_id)

    try:
        session_dir = _resolve_session_workspace(session_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="session not found")

    # Workspace dir not yet materialized — return empty list (consistent
    # with the offices/drops endpoint's behavior on a missing dir).
    if not session_dir.exists() or not session_dir.is_dir():
        return {
            "session_id": session_id,
            "workspace_path": str(session_dir),
            "files": [],
        }

    files = []
    for entry in session_dir.iterdir():
        if not entry.is_file():
            continue
        if entry.name.startswith("."):
            continue
        try:
            stat = entry.stat()
        except OSError:
            continue
        size = stat.st_size
        mime, _ = _mimetypes.guess_type(entry.name)
        mime = mime or "application/octet-stream"
        modified_iso = datetime.utcfromtimestamp(stat.st_mtime).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        item = {
            "name": entry.name,
            "size": size,
            "modified": modified_iso,
            "mime_type": mime,
            "is_image": mime.startswith("image/"),
        }
        if size > _MAX_WORKSPACE_FILE_BYTES:
            item["too_large"] = True
        files.append(item)

    files.sort(key=lambda f: f["modified"], reverse=True)

    return {
        "session_id": session_id,
        "workspace_path": str(session_dir),
        "files": files,
    }


@router.get("/api/sessions/{session_id}/files/{filename}")
async def serve_session_file(session_id: str, filename: str, owner_id: str = ""):
    """Serve a single file from a session's workspace dir.

    Hardened against path traversal: a) UUID-validated session_id,
    b) resolved-path containment under workspace_root, c) resolved-path
    containment under the session dir for the requested filename.
    """
    _validate_session_owner(session_id, owner_id)

    try:
        session_dir = _resolve_session_workspace(session_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="session not found")

    if not filename or filename in (".", "..") or "\x00" in filename:
        raise HTTPException(status_code=400, detail="invalid filename")

    try:
        target_file = (session_dir / filename).resolve()
    except (OSError, RuntimeError):
        raise HTTPException(status_code=400, detail="invalid filename")

    if session_dir != target_file and session_dir not in target_file.parents:
        raise HTTPException(status_code=400, detail="invalid filename")

    if not target_file.exists() or not target_file.is_file():
        raise HTTPException(status_code=404, detail="file not found")

    try:
        size = target_file.stat().st_size
    except OSError:
        raise HTTPException(status_code=404, detail="file not found")

    if size > _MAX_WORKSPACE_FILE_BYTES:
        raise HTTPException(status_code=413, detail="file too large")

    mime, _ = _mimetypes.guess_type(target_file.name)
    mime = mime or "application/octet-stream"

    inline_types = mime.startswith("image/") or mime == "application/pdf"
    disposition_type = "inline" if inline_types else "attachment"

    headers = {
        "Cache-Control": "private, max-age=60",
        "Content-Disposition": f'{disposition_type}; filename="{target_file.name}"',
    }

    return FileResponse(
        path=str(target_file),
        media_type=mime,
        headers=headers,
    )
