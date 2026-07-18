"""
Offices router — extracted from ws_server.py during Phase 4.

Owns 21 routes (CRUD + workspace files + chains + handoffs + system health):
  GET    /api/offices                                          List
  POST   /api/offices                                          Create
  GET    /api/offices/{device_id}/{slug}                       Read details
  PUT    /api/offices/{device_id}/{slug}                       Update meta
  DELETE /api/offices/{device_id}/{slug}                       Delete (rm -rf)
  GET    /api/office-health                                    System health
  GET    /api/offices/{device_id}/{slug}/board                 board.md read
  PUT    /api/offices/{device_id}/{slug}/board                 board.md write
  GET    /api/offices/{device_id}/{slug}/charter               charter.md read
  PUT    /api/offices/{device_id}/{slug}/charter               charter.md write
  GET    /api/offices/{device_id}/{slug}/decisions             Read journal
  POST   /api/offices/{device_id}/{slug}/decisions             Append entry
  GET    /api/offices/{device_id}/{slug}/log                   Parse log.md
  GET    /api/offices/{device_id}/{slug}/drops                 List drops (auto-prune)
  GET    /api/offices/{device_id}/{slug}/drops/{filename}      Download drop
  POST   /api/offices/{device_id}/{slug}/uploads               Multipart upload
  GET    /api/offices/{device_id}/{slug}/uploads               List uploads
  GET    /api/offices/{device_id}/{slug}/uploads/{filename}    Download upload
  GET    /api/offices/{device_id}/{slug}/chains                List chain transcripts
  GET    /api/offices/{device_id}/{slug}/chains/{chain_id}     Get full transcript
  GET    /api/offices/{device_id}/{slug}/handoffs              List handoffs

The office-chat triad lives in `office_chat.py` (separate router) because
it shares sticky-reply state with the approval/stream endpoints.

Source line refs in pre-Phase-4 ws_server.py: 3204–3783
"""

from __future__ import annotations

import json
import logging
import os
import re as _re_safe
import shutil
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, UploadFile
from starlette.responses import FileResponse

from ..constants import OFFICES_ROOT
from ..deps import _office_path, _prune_office_drops, _slugify

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/api/offices")
async def list_offices(device_id: str = ""):
    """List all offices for a user (by device_id)."""
    if not device_id:
        raise HTTPException(status_code=400, detail="device_id query param required")
    user_dir = OFFICES_ROOT / device_id
    if not user_dir.exists():
        return {"offices": []}
    offices = []
    for child in sorted(user_dir.iterdir()):
        meta_file = child / "office.json"
        if child.is_dir() and meta_file.exists():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                drops_count = (
                    len(list((child / "drops").glob("*"))) if (child / "drops").exists() else 0
                )
                log_lines = (
                    len([
                        l for l in (child / "log.md").read_text(encoding="utf-8", errors="replace").splitlines()
                        if l.strip().startswith("[")
                    ])
                    if (child / "log.md").exists() else 0
                )
                meta["drops_count"] = drops_count
                meta["log_entries"] = log_lines
                offices.append(meta)
            except Exception:
                pass
    return {"offices": offices}


@router.post("/api/offices")
async def create_office(request: Request):
    """Create a new office."""
    body = await request.json()
    name = body.get("name", "").strip()
    device_id = body.get("device_id", "").strip()
    agents = body.get("agents", [])
    description = body.get("description", "")

    if not name or not device_id:
        raise HTTPException(status_code=400, detail="name and device_id required")

    slug = _slugify(name)
    office_dir = _office_path(device_id, slug)
    if office_dir.exists():
        raise HTTPException(status_code=409, detail=f"Office '{slug}' already exists")

    office_dir.mkdir(parents=True, exist_ok=True)
    (office_dir / "handoffs").mkdir(exist_ok=True)
    (office_dir / "drops").mkdir(exist_ok=True)
    (office_dir / "memory").mkdir(exist_ok=True)

    meta = {
        "name": name,
        "slug": slug,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "owner_device_id": device_id,
        "agents": agents,
        "description": description,
    }
    (office_dir / "office.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    if len(agents) == 1:
        (office_dir / "charter.md").write_text(
            f"# {name} — Charter\n\n"
            f"## Agent\nSolo agent operating in this workspace.\n\n"
            f"## Capabilities\n- Banking operations and API queries\n- PDF report generation\n"
            f"- Research and analysis\n- Scheduled monitoring tasks\n\n"
            f"## Operating Rules\n- Read board.md for current priorities before starting any task\n"
            f"- Log every completed task to log.md\n- Record important decisions in decisions.md\n"
            f"- Drop all reports and artifacts in drops/ (outbox)\n"
            f"- Save research findings and knowledge to office_memory for persistence\n\n"
            f"## Escalation\n(Define when to alert the user vs. handle autonomously)\n",
            encoding="utf-8",
        )
        (office_dir / "board.md").write_text(
            f"# {name}\n\nAgent workspace — add current priorities here.\n",
            encoding="utf-8",
        )
    else:
        (office_dir / "charter.md").write_text(
            f"# {name} — Charter\n\n## Team\n(Add team members and their roles here)\n\n"
            f"## How We Work\n(Define routing rules, defaults, escalation paths)\n\n"
            f"## Shared Norms\n- Read board.md before starting any task\n"
            f"- Log every completed task to log.md\n"
            f"- Record important decisions in decisions.md\n"
            f"- Drop reports and artifacts in drops/\n"
            f"- Save research findings to office_memory so other agents can discover them\n"
            f"- Leave structured handoffs in handoffs/\n\n"
            f"## Cadence\n(Define daily/weekly schedules)\n",
            encoding="utf-8",
        )
        (office_dir / "board.md").write_text(
            f"# {name}\n\nShared workspace for the team.\n",
            encoding="utf-8",
        )
    (office_dir / "decisions.md").write_text(
        "# Decision Journal\n\nAppend-only log of team decisions. "
        "Format: [date] [who] Decision: [what] Rationale: [why]\n\n",
        encoding="utf-8",
    )
    (office_dir / "log.md").write_text("# Activity Log\n\n", encoding="utf-8")

    logger.info("Office created: %s/%s with %d agents", device_id, slug, len(agents))
    return meta


@router.get("/api/offices/{device_id}/{slug}")
async def get_office(device_id: str, slug: str):
    """Get office details including file listings."""
    office_dir = _office_path(device_id, slug)
    meta_file = office_dir / "office.json"
    if not meta_file.exists():
        raise HTTPException(status_code=404, detail="Office not found")

    meta = json.loads(meta_file.read_text(encoding="utf-8"))

    drops = []
    drops_dir = office_dir / "drops"
    if drops_dir.exists():
        for f in sorted(drops_dir.iterdir()):
            if f.is_file():
                drops.append({
                    "name": f.name, "size": f.stat().st_size, "modified": f.stat().st_mtime,
                })

    handoffs = []
    handoffs_dir = office_dir / "handoffs"
    if handoffs_dir.exists():
        for f in sorted(handoffs_dir.iterdir()):
            if f.is_file():
                data = None
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                except Exception:
                    pass
                handoffs.append({"name": f.name, "data": data})

    # NOTE: errors='replace' handles agent-written content from Git Bash on Windows
    # which can emit CP1252 characters (smart quotes, em dashes) into shared
    # office files. Strict utf-8 would 500 the office page.
    log_entries = []
    log_file = office_dir / "log.md"
    if log_file.exists():
        lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        log_entries = [l for l in lines if l.strip().startswith("[")][-50:]

    decisions = []
    decisions_file = office_dir / "decisions.md"
    if decisions_file.exists():
        dec_lines = decisions_file.read_text(encoding="utf-8", errors="replace").splitlines()
        decisions = [l for l in dec_lines if l.strip().startswith("[")][-50:]

    meta["drops"] = drops
    meta["handoffs"] = handoffs
    meta["log_entries"] = log_entries
    meta["decisions"] = decisions
    return meta


@router.put("/api/offices/{device_id}/{slug}")
async def update_office(device_id: str, slug: str, request: Request):
    """Update office metadata (name, agents, description)."""
    office_dir = _office_path(device_id, slug)
    meta_file = office_dir / "office.json"
    if not meta_file.exists():
        raise HTTPException(status_code=404, detail="Office not found")

    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    body = await request.json()
    if "agents" in body:
        meta["agents"] = body["agents"]
    if "description" in body:
        meta["description"] = body["description"]
    if "name" in body:
        meta["name"] = body["name"]
    meta_file.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


@router.delete("/api/offices/{device_id}/{slug}")
async def delete_office(device_id: str, slug: str):
    """Delete an office and all its files."""
    office_dir = _office_path(device_id, slug)
    if not office_dir.exists():
        raise HTTPException(status_code=404, detail="Office not found")
    shutil.rmtree(office_dir)
    logger.info("Office deleted: %s/%s", device_id, slug)
    return {"deleted": True, "slug": slug}


@router.get("/api/office-health")
async def get_office_health(device_id: str = "", office_slug: str = ""):
    """Return system health metrics for the Office System Monitor panel."""
    try:
        import psutil
        cpu = psutil.cpu_percent(interval=0.5)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        return {
            "cpu_usage": cpu,
            "memory_usage": round(mem.percent, 1),
            "memory_total_gb": round(mem.total / (1024**3), 1),
            "memory_free_gb": round(mem.available / (1024**3), 1),
            "disk_usage": round(disk.percent, 1),
            "disk_total_gb": round(disk.total / (1024**3), 1),
            "disk_free_gb": round(disk.free / (1024**3), 1),
            "network_status": "OK",
            "active_agents": 0,  # Pre-Phase-4 used a `dir()`-scoped check that always returned 0
            "last_activity": datetime.now().isoformat(),
        }
    except ImportError:
        return {
            "cpu_usage": 0,
            "memory_usage": 0,
            "disk_usage": 0,
            "network_status": "OK",
            "active_agents": 0,
            "last_activity": datetime.now().isoformat(),
        }
    except Exception as e:
        return {
            "cpu_usage": 0,
            "memory_usage": 0,
            "disk_usage": 0,
            "network_status": "UNKNOWN",
            "active_agents": 0,
            "error": str(e),
            "last_activity": datetime.now().isoformat(),
        }


@router.get("/api/offices/{device_id}/{slug}/board")
async def get_office_board(device_id: str, slug: str):
    """Read the office board."""
    board_file = _office_path(device_id, slug) / "board.md"
    if not board_file.exists():
        raise HTTPException(status_code=404, detail="Office not found")
    return {"content": board_file.read_text(encoding="utf-8", errors="replace")}


@router.put("/api/offices/{device_id}/{slug}/board")
async def update_office_board(device_id: str, slug: str, request: Request):
    """Update the office board."""
    board_file = _office_path(device_id, slug) / "board.md"
    if not board_file.parent.exists():
        raise HTTPException(status_code=404, detail="Office not found")
    body = await request.json()
    content = body.get("content", "")
    board_file.write_text(content, encoding="utf-8")
    return {"updated": True}


@router.get("/api/offices/{device_id}/{slug}/charter")
async def get_office_charter(device_id: str, slug: str):
    """Read the office charter."""
    charter_file = _office_path(device_id, slug) / "charter.md"
    if not charter_file.exists():
        return {"content": ""}
    return {"content": charter_file.read_text(encoding="utf-8", errors="replace")}


@router.put("/api/offices/{device_id}/{slug}/charter")
async def update_office_charter(device_id: str, slug: str, request: Request):
    """Update the office charter."""
    charter_file = _office_path(device_id, slug) / "charter.md"
    if not charter_file.parent.exists():
        raise HTTPException(status_code=404, detail="Office not found")
    body = await request.json()
    content = body.get("content", "")
    charter_file.write_text(content, encoding="utf-8")
    return {"updated": True}


@router.get("/api/offices/{device_id}/{slug}/decisions")
async def get_office_decisions(device_id: str, slug: str):
    """Read the decision journal."""
    decisions_file = _office_path(device_id, slug) / "decisions.md"
    if not decisions_file.exists():
        return {"content": "", "entries": []}
    content = decisions_file.read_text(encoding="utf-8", errors="replace")
    lines = content.splitlines()
    entries = [l for l in lines if l.strip().startswith("[")][-50:]
    return {"content": content, "entries": entries}


@router.post("/api/offices/{device_id}/{slug}/decisions")
async def append_office_decision(device_id: str, slug: str, request: Request):
    """Append a decision to the journal."""
    decisions_file = _office_path(device_id, slug) / "decisions.md"
    if not decisions_file.parent.exists():
        raise HTTPException(status_code=404, detail="Office not found")
    body = await request.json()
    entry = body.get("entry", "")
    if entry:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        who = body.get("who", "User")
        line = f"[{timestamp}] [{who}] {entry}\n"
        with open(decisions_file, "a", encoding="utf-8") as f:
            f.write(line)
    return {"appended": True}


@router.get("/api/offices/{device_id}/{slug}/log")
async def get_office_log(device_id: str, slug: str):
    """Read recent log entries.

    Returns entries as structured objects so the JARVIS Memory Timeline
    can render them. log.md uses two patterns:
      A: chain-turn header — "[HH:MM] **Agent Name** (turn N):" + body
      B: skill-status line — "[OK|ERR|...] Agent | Action | details..."
    """
    import re as _re_mod
    log_file = _office_path(device_id, slug) / "log.md"
    if not log_file.exists():
        return {"entries": [], "raw": []}
    lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()

    header_re = _re_mod.compile(
        r"^\[(\d{2}:\d{2})\]\s+\*\*([^*]+)\*\*\s*(?:\((.*?)\))?\s*:?\s*(.*)$"
    )
    status_re = _re_mod.compile(
        r"^\[([A-Z][A-Z0-9_]*)\]\s+([^|]+?)\s*\|\s*(.+)$"
    )

    entries = []
    raw_headers = []
    current = None

    def _flush():
        nonlocal current
        if current is not None:
            body = (current.get("body") or "").strip()
            if len(body) > 400:
                body = body[:400].rstrip() + "..."
            current["body"] = body
            entries.append(current)
            current = None

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            _flush()
            raw_headers.append(stripped)

            m_status = status_re.match(stripped)
            if m_status:
                label, agent, details = m_status.groups()
                last_time = (
                    next((e.get("time") for e in reversed(entries) if e.get("time")), "")
                    or ""
                )
                current = {
                    "time": last_time,
                    "agent": agent.strip(),
                    "marker": label,
                    "body": details.strip(),
                    "raw": stripped,
                }
                _flush()
                continue

            m = header_re.match(stripped)
            if m:
                time_s, agent, marker, tail = m.groups()
                current = {
                    "time": time_s,
                    "agent": agent.strip(),
                    "marker": (marker or "").strip(),
                    "body": tail.strip(),
                    "raw": stripped,
                }
            else:
                current = {
                    "time": "", "agent": "", "marker": "",
                    "body": "", "raw": stripped,
                }
        elif current is not None and stripped:
            if current["body"]:
                current["body"] += "\n" + line.rstrip()
            else:
                current["body"] = line.rstrip()
    _flush()

    return {"entries": entries[-50:], "raw": raw_headers[-50:]}


@router.get("/api/offices/{device_id}/{slug}/drops")
async def list_office_drops(device_id: str, slug: str):
    """List files in the office drops directory.

    Auto-prunes old files (>30 newest kept) on every list call —
    cheap, no separate cron needed.
    """
    drops_dir = _office_path(device_id, slug) / "drops"
    if not drops_dir.exists():
        return {"files": []}
    _prune_office_drops(drops_dir, keep=30)
    files = []
    for f in sorted(drops_dir.iterdir()):
        if f.is_file():
            files.append({
                "name": f.name, "size": f.stat().st_size, "modified": f.stat().st_mtime,
            })
    return {"files": files}


@router.get("/api/offices/{device_id}/{slug}/drops/{filename}")
async def download_office_drop(device_id: str, slug: str, filename: str):
    """Download a file from the office drops."""
    file_path = _office_path(device_id, slug) / "drops" / filename
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(file_path, filename=filename)


@router.post("/api/offices/{device_id}/{slug}/uploads")
async def upload_office_file(device_id: str, slug: str, request: Request):
    """Receive a multipart file upload and write it to office uploads/."""
    office_dir = _office_path(device_id, slug)
    if not office_dir.exists():
        raise HTTPException(status_code=404, detail="Office not found")
    uploads_dir = office_dir / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)

    form = await request.form()
    saved = []
    for field_name, value in form.multi_items():
        if not hasattr(value, "filename") or not hasattr(value, "read"):
            continue
        upload: UploadFile = value
        if not upload.filename:
            continue
        safe_name = _re_safe.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(upload.filename))
        if not safe_name:
            continue
        target = uploads_dir / safe_name
        if target.exists():
            stem = target.stem
            suffix = target.suffix
            i = 1
            while (uploads_dir / f"{stem}_{i}{suffix}").exists():
                i += 1
            target = uploads_dir / f"{stem}_{i}{suffix}"
        contents = await upload.read()
        target.write_bytes(contents)
        saved.append({
            "name": target.name,
            "size": target.stat().st_size,
            "path": str(target.resolve()),
        })
    if not saved:
        raise HTTPException(status_code=400, detail="No files in upload")
    logger.info("Office upload: %s/%s ← %d file(s)", device_id, slug, len(saved))
    return {"files": saved, "count": len(saved)}


@router.get("/api/offices/{device_id}/{slug}/uploads")
async def list_office_uploads(device_id: str, slug: str):
    """List user-uploaded files in this office."""
    uploads_dir = _office_path(device_id, slug) / "uploads"
    if not uploads_dir.exists():
        return {"files": []}
    files = []
    for f in sorted(uploads_dir.iterdir()):
        if f.is_file():
            files.append({
                "name": f.name, "size": f.stat().st_size, "modified": f.stat().st_mtime,
            })
    return {"files": files}


@router.get("/api/offices/{device_id}/{slug}/uploads/{filename}")
async def download_office_upload(device_id: str, slug: str, filename: str):
    """Download a previously-uploaded file."""
    file_path = _office_path(device_id, slug) / "uploads" / filename
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(file_path, filename=filename)


@router.get("/api/offices/{device_id}/{slug}/chains")
async def list_office_chains(device_id: str, slug: str, limit: int = 30):
    """List recent chain transcripts (newest first)."""
    chains_dir = _office_path(device_id, slug) / "chains"
    if not chains_dir.exists():
        return {"chains": []}
    items = []
    for f in sorted(chains_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not f.is_file() or f.suffix != ".jsonl":
            continue
        try:
            first_line = ""
            line_count = 0
            with open(f, "r", encoding="utf-8") as _r:
                for i, line in enumerate(_r):
                    if i == 0:
                        first_line = line
                    line_count += 1
            user_prompt = ""
            if first_line.strip():
                try:
                    user_prompt = (json.loads(first_line).get("text") or "").strip()
                except Exception:
                    pass
            items.append({
                "chain_id": f.stem,
                "started_at": datetime.fromtimestamp(f.stat().st_mtime).isoformat(),
                "events": line_count,
                "user_prompt": user_prompt[:200],
                "size": f.stat().st_size,
            })
            if len(items) >= limit:
                break
        except Exception as _e:
            logger.warning("Skipping chain transcript %s: %s", f.name, _e)
    return {"chains": items}


@router.get("/api/offices/{device_id}/{slug}/chains/{chain_id}")
async def get_office_chain(device_id: str, slug: str, chain_id: str):
    """Return the full JSONL transcript of one chain as a parsed array."""
    chain_file = _office_path(device_id, slug) / "chains" / f"{chain_id}.jsonl"
    if not chain_file.exists():
        raise HTTPException(status_code=404, detail="Chain not found")
    events = []
    with open(chain_file, "r", encoding="utf-8") as _r:
        for line in _r:
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except Exception:
                continue
    return {"chain_id": chain_id, "events": events, "count": len(events)}


@router.get("/api/offices/{device_id}/{slug}/handoffs")
async def list_office_handoffs(device_id: str, slug: str):
    """List handoff files."""
    handoffs_dir = _office_path(device_id, slug) / "handoffs"
    if not handoffs_dir.exists():
        return {"files": []}
    files = []
    for f in sorted(handoffs_dir.iterdir()):
        if f.is_file():
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                files.append({"name": f.name, "data": data})
            except Exception:
                files.append({"name": f.name, "data": None})
    return {"files": files}
