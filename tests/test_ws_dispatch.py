"""Smallest check that fails if the websocket_endpoint handler split breaks:
every message type is registered, handlers share the uniform signature, and a
real handler (ping) dispatched through the registry sends its event.
"""
import asyncio
import inspect
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ws_server

EXPECTED_TYPES = {
    "init_agent", "submitForm", "query", "approval_response", "get_status",
    "update_oauth_token", "get_thoughts", "check_agent", "list_agent_tools",
    "workspace_info", "list_active_sessions", "ping", "a2ui_action",
    "a2ui_eval_result", "a2ui_snapshot_response", "cancel", "enhance_prompt",
    "get_mcp_prompt", "list_mcp_prompts",
}


class StubWebSocket:
    def __init__(self):
        self.sent = []

    async def send_json(self, message):
        self.sent.append(message)


def test_registry_complete_and_uniform():
    assert set(ws_server._WS_HANDLERS) == EXPECTED_TYPES
    params = ["websocket", "content", "workspace_manager", "session_uuid", "msg_type"]
    for name, fn in ws_server._WS_HANDLERS.items():
        assert inspect.iscoroutinefunction(fn), name
        assert list(inspect.signature(fn).parameters) == params, name


def test_ping_dispatches_pong():
    ws = StubWebSocket()
    handler = ws_server._WS_HANDLERS["ping"]
    asyncio.run(handler(ws, {}, None, None, "ping"))
    assert ws.sent == [{"type": "pong", "content": {}}]


if __name__ == "__main__":
    test_registry_complete_and_uniform()
    test_ping_dispatches_pong()
    print("ok")
