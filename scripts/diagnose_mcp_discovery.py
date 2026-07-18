"""One-shot diagnostic: what does the MCP wrapper actually discover?

Connects to the running MCP server using the same wrapper that ws_server
uses, runs discovery, and prints (a) what `tools/list` returned and (b)
what landed in the registry. The diff is the answer.

Three possible outcomes:

  A. tools/list returned >= 19 tools, registry has all of them
     → wrapper is fine; 13-tools number was stale; just retry the test.

  B. tools/list returned >= 19, registry has only 13 (payments_* missing)
     → schema validation in `register_tool` is rejecting our tools.
     → fix: catch + repair schema before validation.

  C. tools/list returned 13 (payments_* not in the response)
     → MCP server isn't EXPOSING them via tools/list despite registering.
     → fix: investigate FastMCP route/transport pipeline.

Usage:
    python scripts/diagnose_mcp_discovery.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import traceback


async def run():
    sys.path.insert(0, ".")
    # Load .env so MCP_* and OAuth vars are present (ws_server does this).
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    os.environ.setdefault("MCP_BASE_URL", "http://localhost:8082")
    os.environ.setdefault("MCP_SSE_URL", "http://localhost:8084/sse")

    from wrappers.mcp_client_wrapper import MCPClientWrapper
    from src.ii_agent.tools.banking_tool_registry import mcp_tool_registry

    # Acquire OAuth token the same way ws_server does. Without this the
    # MCP server returns 401 / the transport fails on a None header.
    oauth_token = None
    token_manager = None
    try:
        from src.ii_agent.utils.oauth_utils import OAuthTokenManager
        token_manager = OAuthTokenManager.from_env()
        if token_manager:
            oauth_token = await token_manager.get_valid_token()
            print(f"OAuth: acquired token (len={len(oauth_token) if oauth_token else 0})")
        else:
            print("OAuth: no token manager configured (from_env returned None)")
    except Exception as e:
        print(f"OAuth: token acquisition failed -- {e}")

    # Match how ws_server constructs the wrapper.
    wrapper = MCPClientWrapper(
        base_url=os.getenv("MCP_BASE_URL"),
        sse_endpoint=os.getenv("MCP_SSE_URL"),
        api_key=os.getenv("MCP_API_KEY"),
        oauth_token=oauth_token,
    )
    if token_manager:
        try:
            wrapper.set_oauth_token_manager(token_manager)
        except Exception:
            pass

    print("=" * 70)
    print("STEP 1: initialise wrapper (this will run discover_tools internally)")
    print("=" * 70)
    try:
        await wrapper.initialize()
    except Exception as e:
        print(f"INITIALISE FAILED: {e}")
        traceback.print_exc()
        return

    # Pull tools/list raw so we can see what the server told us.
    print()
    print("=" * 70)
    print("STEP 2: re-fetch tools/list directly (bypassing discovery loop)")
    print("=" * 70)
    try:
        raw = await wrapper.client.list_tools()
    except Exception as e:
        print(f"list_tools FAILED: {e}")
        traceback.print_exc()
        return

    print(f"tools/list returned {len(raw)} tools:")
    payments_seen = []
    other_seen = []
    for t in raw:
        name = getattr(t, "name", None) or (
            t.get("name") if isinstance(t, dict) else "?"
        )
        desc = getattr(t, "description", None) or (
            t.get("description") if isinstance(t, dict) else ""
        )
        marker = "[PAYMENTS]" if name.startswith("payments_") else "          "
        line = f"  {marker} {name}  desc[:80]={(desc or '')[:80]!r}"
        print(line)
        if name.startswith("payments_"):
            payments_seen.append(name)
        else:
            other_seen.append(name)

    print()
    print(f"  -- payments_* in tools/list: {len(payments_seen)}")
    print(f"  -- other tools:              {len(other_seen)}")

    # Now show what registered.
    print()
    print("=" * 70)
    print("STEP 3: inspect the registry (post discover_tools)")
    print("=" * 70)
    registered = mcp_tool_registry.list_tools()
    print(f"registry has {len(registered)} tools:")
    payments_registered = []
    for tm in registered:
        marker = "[PAYMENTS]" if tm.name.startswith("payments_") else "          "
        backend = getattr(tm, "backend", "?")
        print(f"  {marker} {tm.name}  category={tm.category}  "
              f"backend={backend}  tags={tm.tags}")
        if tm.name.startswith("payments_"):
            payments_registered.append(tm.name)

    # The verdict.
    print()
    print("=" * 70)
    print("VERDICT")
    print("=" * 70)
    if not payments_seen:
        print(" CASE C: MCP server did NOT expose payments_* via tools/list.")
        print(" Even though it registered them at startup, the FastMCP")
        print(" transport is filtering them. Investigate FastMCP routing.")
    elif payments_seen and not payments_registered:
        print(" CASE B: MCP server exposed payments_*, but the wrapper's")
        print(" register_tool() rejected them (likely schema validation).")
        print(" Fix: log the failure reason and repair the schema before")
        print(" calling Draft7Validator.check_schema.")
    elif payments_seen and payments_registered:
        if len(payments_registered) < len(payments_seen):
            print(f" CASE B-partial: {len(payments_registered)}/{len(payments_seen)}"
                  f" payments tools registered. Some failed validation.")
        else:
            print(" CASE A: All payments_* tools registered cleanly.")
            print(" The 13-tools number was stale. Retry the agent test.")

    # Cleanup
    try:
        await wrapper.cleanup() if hasattr(wrapper, "cleanup") else None
    except Exception:
        pass


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
