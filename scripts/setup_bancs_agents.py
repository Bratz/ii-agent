#!/usr/bin/env python3
"""Set up BaNCS banking agents from JSON definitions via the ii-agent REST API.

Reads all JSON files from scripts/agents/*.json, creates each agent and its
skills through the HTTP API.

Usage:
    python scripts/setup_bancs_agents.py
    python scripts/setup_bancs_agents.py --api-url http://localhost:9001
    python scripts/setup_bancs_agents.py --owner-id <device_id>
    python scripts/setup_bancs_agents.py --delete   # wipe & recreate
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_SCRIPT_DIR = Path(__file__).resolve().parent
_AGENTS_DIR = _SCRIPT_DIR / "agents"
DEFAULT_API_URL = "http://localhost:9001"
DEFAULT_OWNER_ID = "6c89d56b-e754-49b4-acda-eceb8bf24a8e"

logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")
logger = logging.getLogger("setup_bancs_agents")


# ===================================================================
# API helpers
# ===================================================================

def api_get(base_url: str, path: str) -> requests.Response:
    url = f"{base_url.rstrip('/')}{path}"
    resp = requests.get(url, timeout=30)
    return resp


def api_post(base_url: str, path: str, payload: Dict[str, Any]) -> requests.Response:
    url = f"{base_url.rstrip('/')}{path}"
    resp = requests.post(url, json=payload, timeout=30)
    return resp


def api_delete(base_url: str, path: str) -> requests.Response:
    url = f"{base_url.rstrip('/')}{path}"
    resp = requests.delete(url, timeout=30)
    return resp


# ===================================================================
# Core operations
# ===================================================================

def load_agent_definitions(agents_dir: Path) -> List[Dict[str, Any]]:
    """Load all *.json files from the agents directory."""
    if not agents_dir.exists():
        logger.error("Agents directory not found: %s", agents_dir)
        sys.exit(1)

    json_files = sorted(agents_dir.glob("*.json"))
    if not json_files:
        logger.error("No JSON files found in %s", agents_dir)
        sys.exit(1)

    definitions = []
    for f in json_files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            data["_source_file"] = f.name
            definitions.append(data)
            logger.info("Loaded  %-45s  (%d skills)", f.name, len(data.get("skills", [])))
        except (json.JSONDecodeError, OSError) as e:
            logger.error("Failed to load %s: %s", f.name, e)

    return definitions


def delete_existing_agents(base_url: str, owner_id: str) -> int:
    """Delete all agents belonging to the given owner_id. Returns count deleted."""
    resp = api_get(base_url, f"/api/agents?owner_id={owner_id}")
    if resp.status_code != 200:
        logger.warning("Could not list existing agents (HTTP %d). Skipping delete.", resp.status_code)
        return 0

    agents = resp.json()
    if not agents:
        logger.info("No existing agents found for owner %s", owner_id)
        return 0

    # Handle both list and dict-with-list responses
    if isinstance(agents, dict):
        agents = agents.get("agents", agents.get("data", []))

    deleted = 0
    for agent in agents:
        agent_id = agent.get("id", agent.get("agent_id"))
        agent_name = agent.get("name", "unknown")
        if not agent_id:
            continue
        try:
            dr = api_delete(base_url, f"/api/agents/{agent_id}")
            if dr.status_code in (200, 204):
                logger.info("  Deleted agent: %s (%s)", agent_name, agent_id)
                deleted += 1
            else:
                logger.warning("  Failed to delete %s (HTTP %d): %s",
                               agent_name, dr.status_code, dr.text[:200])
        except requests.RequestException as e:
            logger.error("  Error deleting %s: %s", agent_name, e)

    logger.info("Deleted %d existing agent(s)", deleted)
    return deleted


def create_agent(base_url: str, definition: Dict[str, Any], owner_id: str) -> Optional[str]:
    """Create an agent via the API. Returns the agent ID or None on failure."""
    identity = definition.get("identity", {})

    payload = {
        "name": definition["name"],
        "description": definition.get("description", ""),
        "owner_id": owner_id,
        "model_name": definition.get("model", "claude-sonnet-4-5"),
        "soul_text": definition.get("soul_text", ""),
        "tool_config": definition.get("tool_config", {}),
        "identity_name": identity.get("name", definition["name"]),
        "identity_emoji": identity.get("emoji", ""),
        "identity_creature": identity.get("creature", ""),
        "identity_vibe": identity.get("vibe", ""),
    }
    # Include mcp_config if present (needed for banking MCP tools)
    if definition.get("mcp_config"):
        payload["mcp_config"] = definition["mcp_config"]

    try:
        resp = api_post(base_url, "/api/agents", payload)
        if resp.status_code in (200, 201):
            data = resp.json()
            agent_id = data.get("id", data.get("agent_id"))
            logger.info("  Created agent: %s -> %s", definition["name"], agent_id)
            return agent_id
        elif resp.status_code == 409:
            logger.warning("  Agent already exists: %s (HTTP 409)", definition["name"])
            # Try to extract existing ID from response
            try:
                data = resp.json()
                return data.get("id", data.get("agent_id"))
            except Exception:
                return None
        else:
            logger.error("  Failed to create agent %s (HTTP %d): %s",
                         definition["name"], resp.status_code, resp.text[:300])
            return None
    except requests.RequestException as e:
        logger.error("  Error creating agent %s: %s", definition["name"], e)
        return None


def create_skill(base_url: str, agent_id: str, skill: Dict[str, Any]) -> Optional[str]:
    """Create a skill for an agent via the API. Returns the skill ID or None."""
    payload = {
        "name": skill["name"],
        "description": skill.get("description", ""),
        "skill_text": skill.get("skill_text", ""),
        "is_enabled": skill.get("is_enabled", True),
    }

    try:
        resp = api_post(base_url, f"/api/agents/{agent_id}/skills", payload)
        if resp.status_code in (200, 201):
            data = resp.json()
            skill_id = data.get("id", data.get("skill_id"))
            logger.info("    Created skill: %-30s -> %s", skill["name"], skill_id)
            return skill_id
        elif resp.status_code == 409:
            logger.warning("    Skill already exists: %s (HTTP 409)", skill["name"])
            return None
        else:
            logger.error("    Failed to create skill %s (HTTP %d): %s",
                         skill["name"], resp.status_code, resp.text[:300])
            return None
    except requests.RequestException as e:
        logger.error("    Error creating skill %s: %s", skill["name"], e)
        return None


# ===================================================================
# Summary
# ===================================================================

def print_summary(results: List[Dict[str, Any]]) -> None:
    """Print a summary table of all agents and skills created."""
    print()
    print("=" * 90)
    print("SETUP SUMMARY")
    print("=" * 90)
    print()
    print(f"{'Agent Name':<35} {'Agent ID':<40} {'Skills':>6}")
    print("-" * 90)

    total_agents = 0
    total_skills = 0
    for r in results:
        agent_id = r.get("agent_id", "FAILED")
        skill_count = len(r.get("skill_ids", []))
        status = "" if agent_id != "FAILED" else " [FAILED]"
        print(f"{r['name']:<35} {str(agent_id):<40} {skill_count:>6}{status}")
        if agent_id != "FAILED":
            total_agents += 1
        total_skills += skill_count

        # List skills
        for sk in r.get("skills_detail", []):
            sk_status = sk.get("skill_id", "FAILED")
            mark = "OK" if sk_status != "FAILED" else "FAIL"
            print(f"  {'':>2} - {sk['name']:<30} [{mark}]")

    print("-" * 90)
    print(f"Total: {total_agents} agent(s), {total_skills} skill(s) created")
    print("=" * 90)


# ===================================================================
# Main
# ===================================================================

def main() -> None:
    ap = argparse.ArgumentParser(
        description="Set up BaNCS banking agents from JSON definitions via the ii-agent REST API"
    )
    ap.add_argument("--api-url", type=str, default=DEFAULT_API_URL,
                     help=f"Base URL of the ii-agent API (default: {DEFAULT_API_URL})")
    ap.add_argument("--owner-id", type=str, default=DEFAULT_OWNER_ID,
                     help=f"Owner/device ID for the agents (default: {DEFAULT_OWNER_ID})")
    ap.add_argument("--agents-dir", type=str, default=str(_AGENTS_DIR),
                     help=f"Directory containing agent JSON files (default: {_AGENTS_DIR})")
    ap.add_argument("--delete", action="store_true",
                     help="Delete all existing agents for this owner before creating new ones")
    ap.add_argument("--verbose", action="store_true",
                     help="Enable verbose logging")
    args = ap.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    agents_dir = Path(args.agents_dir)
    base_url = args.api_url
    owner_id = args.owner_id

    print()
    print("=" * 90)
    print("BaNCS Agent Setup")
    print("=" * 90)
    print(f"  API URL:    {base_url}")
    print(f"  Owner ID:   {owner_id}")
    print(f"  Agents Dir: {agents_dir}")
    print(f"  Delete:     {args.delete}")
    print("=" * 90)
    print()

    # Phase 0: Delete existing agents if requested
    if args.delete:
        logger.info("PHASE 0: Deleting existing agents for owner %s", owner_id)
        delete_existing_agents(base_url, owner_id)
        print()

    # Phase 1: Load definitions
    logger.info("PHASE 1: Loading agent definitions from %s", agents_dir)
    definitions = load_agent_definitions(agents_dir)
    if not definitions:
        logger.error("No agent definitions loaded. Aborting.")
        sys.exit(1)
    print()

    # Phase 2: Create agents and skills
    logger.info("PHASE 2: Creating agents and skills via API")
    print()

    results: List[Dict[str, Any]] = []

    for defn in definitions:
        source = defn.pop("_source_file", "unknown")
        logger.info("Processing: %s (from %s)", defn["name"], source)

        agent_id = create_agent(base_url, defn, owner_id)

        result: Dict[str, Any] = {
            "name": defn["name"],
            "source": source,
            "agent_id": agent_id or "FAILED",
            "skill_ids": [],
            "skills_detail": [],
        }

        if agent_id:
            skills = defn.get("skills", [])
            for skill in skills:
                skill_id = create_skill(base_url, agent_id, skill)
                detail = {"name": skill["name"], "skill_id": skill_id or "FAILED"}
                result["skills_detail"].append(detail)
                if skill_id:
                    result["skill_ids"].append(skill_id)

        results.append(result)
        print()

    # Phase 3: Summary
    print_summary(results)

    # Exit with error code if any agent failed
    failed = sum(1 for r in results if r["agent_id"] == "FAILED")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
