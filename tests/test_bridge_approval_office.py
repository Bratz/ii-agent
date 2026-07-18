"""request_approval office binding + no-bus persistence (websocket/bridge.py).

Covers the three routing rules:
1. The session's originating office (agent.office_slug stamped by
   headless_factory) wins over filesystem scan order.
2. Fallback roster scan prefers the office whose bus is live when the
   agent belongs to several offices.
3. No active bus at all -> the request is persisted as a pending audit
   row and the agent is told NOT to proceed (headless/scheduled runs).
"""

import asyncio
import json
import uuid

import pytest

from src.ii_agent.server.websocket import bridge
from src.ii_agent.server import state as server_state
from src.ii_agent.agents.session_registry import session_to_agent
import src.ii_agent.db.approvals as approvals_db

AGENT_ID = "f91d1805-e660-42c6-9730-a26b581ec31a"
DEVICE = "test-device"


class FakeAgent:
    def __init__(self, office_slug):
        self.agent_name = "Repair Specialist"
        self.office_slug = office_slug


class FakeBus:
    def __init__(self, result=True):
        self.emitted = []
        self._result = result

    def emit(self, event):
        self.emitted.append(event)

    def wait_approval(self, approval_id, timeout):
        return self._result


@pytest.fixture
def offices(tmp_path, monkeypatch):
    """Two offices, both containing AGENT_ID. Clean shared state."""
    for slug in ("payments-operations", "payments-origination"):
        d = tmp_path / DEVICE / slug
        d.mkdir(parents=True)
        (d / "office.json").write_text(
            json.dumps({"slug": slug, "agents": [AGENT_ID]}), encoding="utf-8"
        )
    monkeypatch.setattr(bridge, "OFFICES_ROOT", tmp_path)

    recorded = {"requests": [], "decisions": []}
    monkeypatch.setattr(
        approvals_db, "record_approval_request",
        lambda **kw: recorded["requests"].append(kw),
    )
    monkeypatch.setattr(
        approvals_db, "record_approval_decision",
        lambda **kw: recorded["decisions"].append(kw),
    )

    server_state._active_office_buses.clear()
    session_to_agent.clear()
    server_state._session_device_map.clear()
    yield recorded
    server_state._active_office_buses.clear()
    session_to_agent.clear()
    server_state._session_device_map.clear()


def _call(session_id):
    return asyncio.run(bridge._execute_bridge_tool(
        "request_approval",
        {"title": "Reverse duplicate posting", "description": "TXN 42"},
        AGENT_ID,
        session_id,
    ))


def test_originating_office_wins(offices):
    """agent.office_slug beats scan order (which would pick -operations)."""
    sid = uuid.uuid4()
    session_to_agent[sid] = FakeAgent("payments-origination")
    server_state._session_device_map[str(sid)] = DEVICE
    bus = FakeBus(result=True)
    server_state._active_office_buses[f"{DEVICE}:payments-origination"] = bus
    # A live bus on the OTHER office must not steal the request.
    server_state._active_office_buses[f"{DEVICE}:payments-operations"] = FakeBus()

    result = _call(str(sid))

    assert "Approved" in result["output"]
    assert len(bus.emitted) == 1
    assert offices["requests"][0]["office_slug"] == "payments-origination"


def test_fallback_prefers_live_bus(offices):
    """No registered agent: pick the roster office whose bus is active."""
    sid = uuid.uuid4()
    server_state._session_device_map[str(sid)] = DEVICE
    bus = FakeBus(result=False)
    server_state._active_office_buses[f"{DEVICE}:payments-origination"] = bus

    result = _call(str(sid))

    assert "Denied" in result["output"]
    assert len(bus.emitted) == 1
    assert offices["requests"][0]["office_slug"] == "payments-origination"


def test_no_bus_persists_pending(offices):
    """Headless run, no bus anywhere: pending row written, agent told to stop."""
    sid = uuid.uuid4()
    session_to_agent[sid] = FakeAgent("payments-origination")
    server_state._session_device_map[str(sid)] = DEVICE

    result = _call(str(sid))

    assert "Do NOT proceed" in result["output"]
    assert "pending" in result["output"]
    assert len(offices["requests"]) == 1
    req = offices["requests"][0]
    assert req["office_slug"] == "payments-origination"
    assert req["agent_name"] == "Repair Specialist"
    assert offices["decisions"] == []
