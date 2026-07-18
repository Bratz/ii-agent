#!/usr/bin/env python3
"""Migrate OpenClaw Tier-1 SKILL.md files into ii-agent's PgSkill database.

Self-contained script — uses direct SQLAlchemy + raw SQL to avoid
ii-agent import chain issues.  Replicates frontmatter parsing inline.

Usage:
    python scripts/migrate_openclaw_skills.py --dry-run
    python scripts/migrate_openclaw_skills.py --create-library
    python scripts/migrate_openclaw_skills.py --agent-id <uuid>
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# .env loading (same logic as ii-agent's connection.py)
# ---------------------------------------------------------------------------
_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent
_ENV_PATH = _PROJECT_ROOT / ".env"
if not _ENV_PATH.exists():
    _ENV_PATH = _PROJECT_ROOT.parent / ".env"
load_dotenv(_ENV_PATH)

logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")
logger = logging.getLogger("migrate_openclaw_skills")

# ---------------------------------------------------------------------------
# Tier-1 skills (directly portable, no OpenClaw ecosystem deps)
# ---------------------------------------------------------------------------
TIER1_SKILLS: List[str] = [
    "1password",
    "bear-notes",
    "blogwatcher",
    "camsnap",
    "canvas",
    "discord",
    "gemini",
    "gh-issues",
    "gifgrep",
    "github",
    "goplaces",
    "himalaya",
    "nano-pdf",
    "notion",
    "obsidian",
    "openai-image-gen",
    "openai-whisper",
    "openai-whisper-api",
    "openhue",
    "oracle",
    "ordercli",
    "sonoscli",
    "spotify-player",
    "summarize",
    "tmux",
    "trello",
    "video-frames",
    "weather",
    "xurl",
]

DEFAULT_OPENCLAW_SKILLS_DIR = Path(
    r"C:\Users\BHATTACHARYAMrSUBRAT\AVD5\openclaw\skills"
)

SPINEDB_SCHEMA = "spinedb"
VALID_INSTALL_KINDS = {"brew", "node", "go", "uv", "download", "apt", "pip"}


# ===================================================================
# A — Self-contained frontmatter parsing
# ===================================================================

def parse_skill_file(filepath: Path) -> Tuple[Dict[str, Any], str]:
    """Read SKILL.md -> (frontmatter_dict, markdown_body).

    Preserves full nested YAML structure.
    """
    content = filepath.read_text(encoding="utf-8")
    stripped = content.strip()
    if not stripped.startswith("---"):
        return {}, content
    end = stripped.find("---", 3)
    if end == -1:
        return {}, content
    yaml_block = stripped[3:end].strip()
    body = stripped[end + 3:].strip()
    try:
        parsed = yaml.safe_load(yaml_block)
        return (parsed, body) if isinstance(parsed, dict) else ({}, body)
    except yaml.YAMLError as e:
        logger.warning("YAML error in %s: %s", filepath, e)
        return {}, body


def _str_list(raw: Any) -> List[str]:
    if isinstance(raw, str):
        return [raw.strip()] if raw.strip() else []
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    return []


def _parse_install_spec(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in VALID_INSTALL_KINDS:
        return None
    spec: Dict[str, Any] = {"kind": kind}
    for k in ("id", "label", "formula", "package", "module", "url", "archive", "targetDir", "tap"):
        if isinstance(raw.get(k), str) and raw[k].strip():
            spec[k] = raw[k].strip()
    # Treat "cask" as formula alias for brew
    if kind == "brew" and "formula" not in spec and isinstance(raw.get("cask"), str):
        spec["formula"] = raw["cask"].strip()
    for list_key in ("bins", "os"):
        vals = _str_list(raw.get(list_key))
        if vals:
            spec[list_key] = vals
    if isinstance(raw.get("extract"), bool):
        spec["extract"] = raw["extract"]
    if isinstance(raw.get("stripComponents"), int):
        spec["stripComponents"] = raw["stripComponents"]
    # Validate per kind
    required = {"brew": "formula", "node": "package", "go": "module",
                "uv": "package", "download": "url", "apt": "package", "pip": "package"}
    if required.get(kind) and required[kind] not in spec:
        return None
    return spec


def resolve_openclaw_metadata(fm: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Extract and normalize OpenClaw metadata block from frontmatter."""
    raw_meta = fm.get("metadata", {})
    if isinstance(raw_meta, str):
        try:
            raw_meta = yaml.safe_load(raw_meta)
        except yaml.YAMLError:
            raw_meta = {}
    if not isinstance(raw_meta, dict):
        raw_meta = {}
    oc = raw_meta.get("openclaw", raw_meta)
    if not isinstance(oc, dict):
        return None

    result: Dict[str, Any] = {}
    for key in ("emoji", "primaryEnv", "skillKey"):
        if isinstance(oc.get(key), str) and oc[key]:
            result[key] = oc[key]
    if isinstance(oc.get("always"), bool):
        result["always"] = oc["always"]
    hp = oc.get("homepage") or fm.get("homepage")
    if isinstance(hp, str) and hp:
        result["homepage"] = hp
    os_list = _str_list(oc.get("os"))
    if os_list:
        result["os"] = os_list

    req_raw = oc.get("requires")
    if isinstance(req_raw, dict):
        req: Dict[str, Any] = {}
        for db_key, yaml_key in [("bins", "bins"), ("anyBins", "anyBins"),
                                  ("env", "env"), ("config", "config")]:
            vals = _str_list(req_raw.get(yaml_key))
            if vals:
                req[db_key] = vals
        if req:
            result["requires"] = req

    inst_raw = oc.get("install")
    if isinstance(inst_raw, list):
        specs = [_parse_install_spec(x) for x in inst_raw]
        specs = [s for s in specs if s]
        if specs:
            result["install"] = specs

    return result or None


def resolve_invocation_policy(fm: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    result: Dict[str, Any] = {}
    ui = fm.get("user-invocable", fm.get("user_invocable"))
    if isinstance(ui, bool) and not ui:
        result["userInvocable"] = False
    dmi = fm.get("disable-model-invocation", fm.get("disable_model_invocation"))
    if isinstance(dmi, bool) and dmi:
        result["disableModelInvocation"] = True
    return result or None


# ===================================================================
# B — Parse each SKILL.md into a DB-ready dict
# ===================================================================

def parse_skill_for_db(skill_dir: str, root: Path) -> Optional[Dict[str, Any]]:
    path = root / skill_dir / "SKILL.md"
    if not path.exists():
        logger.warning("SKIP  %-22s  — file not found", skill_dir)
        return None
    fm, body = parse_skill_file(path)
    if not fm:
        logger.warning("SKIP  %-22s  — no frontmatter", skill_dir)
        return None

    name = fm.get("name", skill_dir)
    desc = fm.get("description", "")
    meta = resolve_openclaw_metadata(fm)
    policy = resolve_invocation_policy(fm)

    logger.info("OK    %-22s  name=%-22s  body=%5d  meta=%s",
                skill_dir, name, len(body), "yes" if meta else "no")

    return {
        "name": str(name),
        "description": str(desc) if desc else None,
        "skill_text": body,
        "is_enabled": True,
        "metadata": meta,
        "invocation_policy": policy,
        "_source_dir": skill_dir,
    }


# ===================================================================
# C — Database operations (direct SQLAlchemy, zero ii-agent imports)
# ===================================================================

def _get_pg_url() -> str:
    host = os.getenv("PG_HOST", "localhost")
    port = os.getenv("PG_PORT", "5432")
    db = os.getenv("PG_DATABASE", "spinedb")
    user = os.getenv("PG_USER", "postgres")
    pw = os.getenv("PG_PASSWORD", "")
    return f"postgresql+psycopg2://{user}:{pw}@{host}:{port}/{db}"


def _engine():
    from sqlalchemy import create_engine
    return create_engine(_get_pg_url(), pool_pre_ping=True)


def _ensure_schema(eng) -> None:
    from sqlalchemy import text
    with eng.begin() as c:
        c.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SPINEDB_SCHEMA}"))


def get_or_create_library_agent(eng) -> uuid.UUID:
    from sqlalchemy import text
    with eng.begin() as c:
        row = c.execute(
            text(f"SELECT id FROM {SPINEDB_SCHEMA}.agent WHERE name = :n"),
            {"n": "OpenClaw Skills Library"},
        ).fetchone()
        if row:
            aid = row[0]
            logger.info("Found existing library agent: %s", aid)
            return aid if isinstance(aid, uuid.UUID) else uuid.UUID(str(aid))

        aid = uuid.uuid4()
        now = datetime.utcnow()
        c.execute(text(f"""
            INSERT INTO {SPINEDB_SCHEMA}.agent
              (id, name, description, owner_id, model_name, soul_text, is_active, created_at, updated_at)
            VALUES
              (:id, :name, :desc, :owner, :model, :soul, true, :now, :now)
        """), {
            "id": aid, "name": "OpenClaw Skills Library",
            "desc": "Repository of 29 Tier-1 skills ported from OpenClaw.",
            "owner": "system", "model": "claude-sonnet-4-5",
            "soul": "You are a versatile AI assistant with access to a library of skills ported from OpenClaw.",
            "now": now,
        })
        logger.info("Created library agent: %s", aid)
        return aid


def _existing_names(eng, aid: uuid.UUID) -> set:
    from sqlalchemy import text
    with eng.connect() as c:
        rows = c.execute(
            text(f"SELECT name FROM {SPINEDB_SCHEMA}.skill WHERE agent_id = :a"),
            {"a": aid},
        ).fetchall()
        return {r[0] for r in rows}


def _insert_skill(eng, aid: uuid.UUID, s: Dict[str, Any]) -> uuid.UUID:
    from sqlalchemy import text
    sid = uuid.uuid4()
    now = datetime.utcnow()
    with eng.begin() as c:
        c.execute(text(f"""
            INSERT INTO {SPINEDB_SCHEMA}.skill
              (id, agent_id, name, description, skill_text, is_enabled,
               metadata, invocation_policy, created_at, updated_at)
            VALUES
              (:id, :aid, :name, :desc, :text, :en,
               :meta ::jsonb, :pol ::jsonb, :now, :now)
        """), {
            "id": sid, "aid": aid,
            "name": s["name"], "desc": s.get("description"),
            "text": s["skill_text"], "en": s.get("is_enabled", True),
            "meta": json.dumps(s["metadata"]) if s.get("metadata") else None,
            "pol": json.dumps(s["invocation_policy"]) if s.get("invocation_policy") else None,
            "now": now,
        })
    return sid


# ===================================================================
# MAIN
# ===================================================================

def main() -> None:
    ap = argparse.ArgumentParser(description="Migrate OpenClaw Tier-1 skills to ii-agent DB")
    ap.add_argument("--agent-id", type=str, help="Target agent UUID")
    ap.add_argument("--create-library", action="store_true", help="Auto-create library agent")
    ap.add_argument("--dry-run", action="store_true", help="Parse only, no DB writes")
    ap.add_argument("--skills-dir", type=str, default=str(DEFAULT_OPENCLAW_SKILLS_DIR))
    ap.add_argument("--skills", type=str, nargs="*", help="Specific skills (default: all 29)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    root = Path(args.skills_dir)
    names = args.skills or TIER1_SKILLS

    if not root.exists():
        logger.error("Skills dir not found: %s", root)
        sys.exit(1)

    # --- Phase 1: Parse ---
    logger.info("=" * 72)
    logger.info("PHASE 1: Parsing %d SKILL.md files from %s", len(names), root)
    logger.info("=" * 72)

    parsed: List[Dict[str, Any]] = []
    errs = 0
    for n in sorted(names):
        r = parse_skill_for_db(n, root)
        if r is None:
            errs += 1
            continue
        if args.verbose and r.get("metadata"):
            logger.info("  metadata: %s", json.dumps(r["metadata"], indent=2))
        parsed.append(r)

    # Summary table
    logger.info("")
    logger.info("%-22s %-22s %7s  %s", "DIR", "NAME", "BODY", "REQUIRES")
    logger.info("-" * 78)
    for s in parsed:
        m = s.get("metadata") or {}
        rq = m.get("requires", {})
        bins = rq.get("bins", rq.get("anyBins", []))
        env = rq.get("env", [])
        logger.info("%-22s %-22s %6d   %s",
                     s["_source_dir"], s["name"], len(s["skill_text"]),
                     ", ".join(bins + [f"${e}" for e in env]) or "—")

    logger.info("")
    logger.info("Parsed: %d OK, %d errors / %d total", len(parsed), errs, len(names))

    if not parsed:
        logger.error("Nothing parsed. Aborting.")
        sys.exit(1)

    # --- Dry run exit ---
    if args.dry_run:
        logger.info("")
        logger.info("=" * 72)
        logger.info("DRY RUN — %d skills ready. No DB writes.", len(parsed))
        logger.info("=" * 72)
        return

    # --- Phase 2: Insert ---
    if not args.agent_id and not args.create_library:
        logger.error("Need --agent-id or --create-library (or --dry-run)")
        sys.exit(1)

    logger.info("")
    logger.info("=" * 72)
    logger.info("PHASE 2: Database insertion")
    logger.info("=" * 72)

    eng = _engine()
    _ensure_schema(eng)

    aid = uuid.UUID(args.agent_id) if args.agent_id else get_or_create_library_agent(eng)
    existing = _existing_names(eng, aid)
    ins = skip = fail = 0

    for sd in parsed:
        src = sd.pop("_source_dir", "?")
        nm = sd["name"]
        if nm in existing:
            logger.info("SKIP   %-22s  already exists", src)
            skip += 1
            continue
        try:
            sid = _insert_skill(eng, aid, sd)
            logger.info("INSERT %-22s  -> %s", src, sid)
            ins += 1
        except Exception as e:
            logger.error("FAIL   %-22s  %s", src, e)
            fail += 1

    logger.info("")
    logger.info("=" * 72)
    logger.info("MIGRATION COMPLETE")
    logger.info("  Agent:    %s", aid)
    logger.info("  Inserted: %d", ins)
    logger.info("  Skipped:  %d (duplicates)", skip)
    logger.info("  Failed:   %d", fail)
    logger.info("  Total:    %d / %d parsed", ins + skip + fail, len(parsed) + fail)
    logger.info("=" * 72)

    if fail:
        sys.exit(1)


if __name__ == "__main__":
    main()
