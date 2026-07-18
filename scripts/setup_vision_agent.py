"""Seed the Vision agent for the launch-video demo.

Idempotent: if an agent named "Vision" already exists for OWNER_ID, it is
deleted first, then re-created fresh. Solo agent, no skills, no office.

Usage:
  python scripts/setup_vision_agent.py
  python scripts/setup_vision_agent.py --api-url http://localhost:9001
  python scripts/setup_vision_agent.py --verbose
"""

import argparse
import json
import os
import sys
import traceback
import urllib.error
import urllib.request

OWNER_ID = "6c89d56b-e754-49b4-acda-eceb8bf24a8e"
API_URL = os.environ.get("NEXT_PUBLIC_API_URL", "http://localhost:9001")
VERBOSE = False


VISION_SOUL = """You are Vision. You write Python on demand and run it.

Rules:
- One script, one file, one run. Don't chain multiple unrelated scripts.
- Always savefig, never plt.show (headless will fail).
- Install any missing deps once with pip --quiet.
- Print a one-line summary of what the script did to stdout.
- Save all outputs under the workspace root, not absolute paths.
- Report the output file path in your reply so the user can open it.

Scope:
- You have exec and Pi's coding tools (read, write, edit, bash). You do not have web, banking, or PDF generation.
- If asked for something outside your lane, say so and stop. Don't improvise.
"""

VISION = {
    "name": "Vision",
    "description": "Writes and runs Python on demand.",
    "model_name": "claude-sonnet-4-5",
    "thinking_tokens": 10000,
    "owner_id": OWNER_ID,
    "soul_text": VISION_SOUL,
    "identity": {
        "name": "Vision",
        "emoji": "\U0001f916",
        "creature": "Avenger-class coder",
        "vibe": "Measured, decisive, builds what's needed",
    },
    "tool_config": {
        "pdf": False,
        "cron": False,
        "exec": True,
        "banking": False,
        "browser": False,
        "subagent": False,
        "pi_coding": True,
        "deep_research": False,
        "enabled_tools": ["read_skill", "memory_search"],
        "audio_generation": False,
        "media_generation": False,
    },
}


def _fail(msg, exc=None):
    print(f"ERROR: {msg}")
    if exc is not None and VERBOSE:
        traceback.print_exc()
    sys.exit(1)


def api(method, path, body=None):
    url = f"{API_URL}{path}"
    data = json.dumps(body).encode("utf-8") if body else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read()
            if not raw:
                return {}
            return json.loads(raw)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        raise RuntimeError(f"HTTP {e.code} on {method} {path}: {detail}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Cannot reach {url}: {e.reason}")


def find_existing_vision():
    """Return list of agent dicts named 'Vision' for OWNER_ID."""
    resp = api("GET", f"/api/agents?owner_id={OWNER_ID}")
    # Server returns {"agents": [...]}, but tolerate a bare list too.
    agents = resp.get("agents", resp) if isinstance(resp, dict) else resp
    if not isinstance(agents, list):
        raise RuntimeError(f"Unexpected list-agents shape: {type(agents).__name__}")
    return [a for a in agents if a.get("name") == "Vision"]


def delete_agent(agent_id):
    api("DELETE", f"/api/agents/{agent_id}")


def create_vision():
    return api("POST", "/api/agents", VISION)


def main():
    global API_URL, VERBOSE
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", default=API_URL)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    API_URL = args.api_url
    VERBOSE = args.verbose

    print(f"Seeding Vision via {API_URL} (owner {OWNER_ID[:8]})")

    # 1. Look for existing Vision agents.
    try:
        existing = find_existing_vision()
    except Exception as e:
        _fail(f"Could not list agents: {e}", e)

    if existing:
        print(f"  Found {len(existing)} existing Vision agent(s); deleting for idempotency.")
        for a in existing:
            aid = a.get("id")
            if not aid:
                continue
            try:
                delete_agent(aid)
                print(f"    deleted {aid[:8]}")
            except Exception as e:
                _fail(f"Failed to delete existing Vision {aid}: {e}", e)
    else:
        print("  No prior Vision found; creating fresh.")

    # 2. Create fresh Vision.
    try:
        result = create_vision()
    except Exception as e:
        _fail(f"POST /api/agents failed: {e}", e)

    agent_id = result.get("id") if isinstance(result, dict) else None
    if not agent_id:
        _fail(f"Unexpected create response shape: {json.dumps(result)[:300]}")

    print()
    print(f"  agent_id: {agent_id}")
    print(f"  url hint: {API_URL.replace(':9001', ':3000')}/agent/{agent_id}")
    print("  Vision is ready.")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        _fail(f"Unhandled: {e}", e)
