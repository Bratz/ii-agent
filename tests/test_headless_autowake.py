"""Tests for HeadlessAgentFactory, auto-wake in sessions_send, and cron daemon wiring.

Verifies:
  1. session_registry: register/unregister/list operations
  2. sessions_send auto-wake: target not in registry → DB lookup → headless spawn
  3. sessions_send auto-wake: concurrent spawn protection (lock)
  4. sessions_send: still works normally when target IS in registry
  5. scheduled_task_daemon: _execute_task uses HeadlessAgentFactory (no more stub)
  6. HeadlessAgentFactory.create_headless_agent: full pipeline
  7. HeadlessAgentFactory.cleanup: proper unregistration
  8. ws_server imports shared session_registry (no local dict)
"""

import asyncio
import os
import queue as thread_queue
import sys
import threading
import time
import types
import uuid
from dataclasses import dataclass, field
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, Optional
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

# ── Bootstrap: stub heavy transitive deps ─────────────────────────
_ROOT = Path(__file__).resolve().parents[1]
_SRC = str(_ROOT / "src")
sys.path.insert(0, os.path.abspath(_SRC))

# Stub ALL modules that sessions_send_tool or headless_factory might pull in
# Modules to stub — these are heavy deps we don't need for unit tests.
# IMPORTANT: Do NOT stub modules we actually test (session_registry, sessions_send_tool, etc.)
_stub_modules = [
    "src",
    "src.ii_agent",
    "src.ii_agent.llm",
    "src.ii_agent.llm.base",
    "src.ii_agent.llm.message_history",
    "src.ii_agent.llm.token_counter",
    "src.ii_agent.llm.context_manager",
    "src.ii_agent.tools",
    "src.ii_agent.tools.base",
    "src.ii_agent.core",
    "src.ii_agent.core.event",
    "src.ii_agent.workspace",
    "src.ii_agent.workspace.workspace_manager",
    "src.ii_agent.agents",
    "src.ii_agent.agents.base",
    "src.ii_agent.agents.anthropic_fc",
    "src.ii_agent.agents.agent_builder",
    "src.ii_agent.db",
    "src.ii_agent.db.pg_manager",
    "src.ii_agent.db.memory_manager",
    "src.ii_agent.skills",
    "src.ii_agent.skills.loader",
    "src.ii_agent.memory",
    "src.ii_agent.memory.search",
    "anthropic",
]

for _mod in _stub_modules:
    if _mod not in sys.modules:
        m = types.ModuleType(_mod)
        if not _mod.endswith(("anthropic",)):
            m.__path__ = []
        sys.modules[_mod] = m

# Ensure parent packages have __path__ so real sub-modules can be found
# This lets us import session_registry.py and sessions_send_tool.py directly
# Wire up parent→child attribute chains AND real __path__ so both
# `from src.ii_agent.agents.session_registry import ...` and
# `@patch("src.ii_agent.tools.sessions_send_tool.find_agent_id_by_name")` work.
_pkg_hierarchy = [
    ("src", "src"),
    ("src.ii_agent", "src/ii_agent"),
    ("src.ii_agent.agents", "src/ii_agent/agents"),
    ("src.ii_agent.tools", "src/ii_agent/tools"),
    ("src.ii_agent.db", "src/ii_agent/db"),
    ("src.ii_agent.llm", "src/ii_agent/llm"),
]
for _pkg, _rel in _pkg_hierarchy:
    pkg_mod = sys.modules[_pkg]
    real_dir = _ROOT / _rel.replace("/", os.sep)
    if real_dir.is_dir():
        pkg_mod.__path__ = [str(real_dir)]

# Wire attribute chains: src.ii_agent = <module>, etc.
sys.modules["src"].ii_agent = sys.modules["src.ii_agent"]
sys.modules["src.ii_agent"].agents = sys.modules["src.ii_agent.agents"]
sys.modules["src.ii_agent"].tools = sys.modules["src.ii_agent.tools"]
sys.modules["src.ii_agent"].db = sys.modules["src.ii_agent.db"]
sys.modules["src.ii_agent"].llm = sys.modules["src.ii_agent.llm"]


# Provide real ToolImplOutput and LLMTool
@dataclass
class ToolImplOutput:
    tool_output: str = ""
    tool_result_message: str = ""
    tool_display: str = ""
    aux_data: Dict[str, Any] = field(default_factory=dict)


class MessageHistory:
    pass


class LLMTool(ABC):
    name: str = ""
    description: str = ""
    input_schema: dict = {}

    def __init__(self):
        pass

    def run(self, tool_input, message_history=None):
        return self.run_impl(tool_input, message_history).tool_output

    @abstractmethod
    def run_impl(self, tool_input, message_history=None) -> ToolImplOutput:
        raise NotImplementedError


# Inject into the already-stubbed modules
_base_mod = sys.modules["src.ii_agent.tools.base"]
_base_mod.LLMTool = LLMTool
_base_mod.ToolImplOutput = ToolImplOutput

_hist_mod = sys.modules["src.ii_agent.llm.message_history"]
_hist_mod.MessageHistory = MessageHistory

# Now import the actual modules under test
from src.ii_agent.agents.session_registry import (
    session_to_agent,
    _session_types,
    register_session,
    unregister_session,
    get_session_type,
    list_sessions,
    get_headless_sessions,
)
from src.ii_agent.tools.sessions_send_tool import SessionsSendTool


# ═══════════════════════════════════════════════════════════════════
# Helpers: mock agent objects
# ═══════════════════════════════════════════════════════════════════

def make_mock_agent(name="TestAgent", has_injections=True):
    """Create a mock agent with the attributes sessions_send expects."""
    agent = MagicMock()
    agent.agent_name = name
    agent.name = name
    agent.system_prompt = f"You are {name}."
    # Explicit False for flags that MagicMock would auto-create as truthy
    agent._was_auto_woken = False
    agent._supports_step_sessions = False  # Prevent ping-pong on mock agents
    if has_injections:
        agent._pending_injections = thread_queue.Queue()
    else:
        # Remove the attribute entirely
        del agent._pending_injections
    return agent


# ═══════════════════════════════════════════════════════════════════
# 1. Session Registry Tests
# ═══════════════════════════════════════════════════════════════════

class TestSessionRegistry:
    """Test the shared session_to_agent registry."""

    def setup_method(self):
        """Clear registry before each test."""
        session_to_agent.clear()
        _session_types.clear()

    def test_register_and_retrieve(self):
        sid = uuid.uuid4()
        agent = make_mock_agent("Alpha")
        register_session(sid, agent, session_type="browser")

        assert sid in session_to_agent
        assert session_to_agent[sid] is agent
        assert get_session_type(sid) == "browser"

    def test_unregister(self):
        sid = uuid.uuid4()
        agent = make_mock_agent("Beta")
        register_session(sid, agent, session_type="headless")

        removed = unregister_session(sid)
        assert removed is agent
        assert sid not in session_to_agent
        assert get_session_type(sid) == "unknown"

    def test_unregister_nonexistent_returns_none(self):
        result = unregister_session(uuid.uuid4())
        assert result is None

    def test_list_sessions(self):
        sid1 = uuid.uuid4()
        sid2 = uuid.uuid4()
        register_session(sid1, make_mock_agent("A"), session_type="browser")
        register_session(sid2, make_mock_agent("B"), session_type="cron")

        listing = list_sessions()
        assert len(listing) == 2
        assert listing[sid1] == "browser"
        assert listing[sid2] == "cron"

    def test_get_headless_sessions(self):
        sid_browser = uuid.uuid4()
        sid_headless = uuid.uuid4()
        sid_cron = uuid.uuid4()

        register_session(sid_browser, make_mock_agent("Browser"), session_type="browser")
        register_session(sid_headless, make_mock_agent("Headless"), session_type="headless")
        register_session(sid_cron, make_mock_agent("Cron"), session_type="cron")

        headless = get_headless_sessions()
        assert len(headless) == 2
        assert sid_headless in headless
        assert sid_cron in headless
        assert sid_browser not in headless

    def test_register_overwrites(self):
        sid = uuid.uuid4()
        agent1 = make_mock_agent("First")
        agent2 = make_mock_agent("Second")

        register_session(sid, agent1, session_type="browser")
        register_session(sid, agent2, session_type="headless")

        assert session_to_agent[sid] is agent2
        assert get_session_type(sid) == "headless"


# ═══════════════════════════════════════════════════════════════════
# 2. SessionsSendTool — Normal Operation (no auto-wake)
# ═══════════════════════════════════════════════════════════════════

class TestSessionsSendNormal:
    """Test sessions_send when targets are in the live registry."""

    def setup_method(self):
        session_to_agent.clear()
        _session_types.clear()

    def test_list_empty_registry(self):
        tool = SessionsSendTool(
            session_id="self-id",
            session_registry=session_to_agent,
        )
        result = tool.run_impl({"action": "list"})
        assert "No other active sessions" in result.tool_output

    def test_list_shows_other_sessions(self):
        sid_self = uuid.uuid4()
        sid_other = uuid.uuid4()
        agent = make_mock_agent("HelperBot")
        session_to_agent[sid_self] = make_mock_agent("Self")
        session_to_agent[sid_other] = agent

        tool = SessionsSendTool(
            session_id=str(sid_self),
            session_registry=session_to_agent,
        )
        result = tool.run_impl({"action": "list"})
        assert "HelperBot" in result.tool_output
        assert "1 session(s) available" in result.tool_output

    def test_send_by_name_fire_and_forget(self):
        sid_self = uuid.uuid4()
        sid_target = uuid.uuid4()
        target = make_mock_agent("DataAgent")
        session_to_agent[sid_self] = make_mock_agent("Self")
        session_to_agent[sid_target] = target

        tool = SessionsSendTool(
            session_id=str(sid_self),
            session_registry=session_to_agent,
        )
        result = tool.run_impl({
            "action": "send",
            "agent_name": "DataAgent",
            "message": "Hello from Self!",
        })
        assert '"status": "accepted"' in result.tool_output

        # Verify injection was placed in the target's queue
        injection = target._pending_injections.get_nowait()
        assert injection["message"] == "Hello from Self!"
        assert injection["inter_agent_message"] is True

    def test_send_by_session_id(self):
        sid_self = uuid.uuid4()
        sid_target = uuid.uuid4()
        target = make_mock_agent("Worker")
        session_to_agent[sid_self] = make_mock_agent("Self")
        session_to_agent[sid_target] = target

        tool = SessionsSendTool(
            session_id=str(sid_self),
            session_registry=session_to_agent,
        )
        result = tool.run_impl({
            "action": "send",
            "target_session_id": str(sid_target),
            "message": "Do the work!",
        })
        assert '"status": "accepted"' in result.tool_output

    def test_send_to_self_rejected(self):
        sid = uuid.uuid4()
        session_to_agent[sid] = make_mock_agent("Self")

        tool = SessionsSendTool(
            session_id=str(sid),
            session_registry=session_to_agent,
        )
        result = tool.run_impl({
            "action": "send",
            "target_session_id": str(sid),
            "message": "Hello me",
        })
        assert "Cannot send a message to yourself" in result.tool_output

    def test_send_missing_message(self):
        tool = SessionsSendTool(
            session_id="self",
            session_registry=session_to_agent,
        )
        result = tool.run_impl({
            "action": "send",
            "agent_name": "SomeAgent",
        })
        assert "'message' is required" in result.tool_output

    def test_send_no_target_specified(self):
        tool = SessionsSendTool(
            session_id="self",
            session_registry=session_to_agent,
        )
        result = tool.run_impl({
            "action": "send",
            "message": "Hello",
        })
        assert "Either 'target_session_id' or 'agent_name' is required" in result.tool_output

    def test_send_target_without_injections(self):
        sid_self = uuid.uuid4()
        sid_target = uuid.uuid4()
        target = make_mock_agent("NoInject", has_injections=False)
        session_to_agent[sid_self] = make_mock_agent("Self")
        session_to_agent[sid_target] = target

        tool = SessionsSendTool(
            session_id=str(sid_self),
            session_registry=session_to_agent,
        )
        result = tool.run_impl({
            "action": "send",
            "target_session_id": str(sid_target),
            "message": "Hello",
        })
        assert "does not support message injection" in result.tool_output


# ═══════════════════════════════════════════════════════════════════
# 3. SessionsSendTool — Auto-wake
# ═══════════════════════════════════════════════════════════════════

class TestSessionsSendAutoWake:
    """Test auto-wake: target not in registry → DB lookup → headless spawn.

    Since _try_auto_wake uses deferred imports (from ... import HeadlessAgentFactory),
    we pre-seed a mock headless_factory module in sys.modules before each test.
    """

    def setup_method(self):
        session_to_agent.clear()
        _session_types.clear()
        # Pre-seed mock headless_factory module for deferred imports inside _try_auto_wake
        self._mock_hf = types.ModuleType("src.ii_agent.agents.headless_factory")
        self._mock_hf.HeadlessAgentFactory = MagicMock()
        self._mock_hf.find_agent_id_by_name = MagicMock()
        self._mock_hf.run_headless_loop = MagicMock()
        self._mock_hf.run_headless_turn = MagicMock()
        sys.modules["src.ii_agent.agents.headless_factory"] = self._mock_hf

    def teardown_method(self):
        sys.modules.pop("src.ii_agent.agents.headless_factory", None)

    def test_auto_wake_skipped_without_agent_manager(self):
        """Without agent_manager, auto-wake is gracefully skipped."""
        tool = SessionsSendTool(
            session_id="self",
            session_registry=session_to_agent,
            agent_manager=None,  # No manager
        )
        result = tool.run_impl({
            "action": "send",
            "agent_name": "SleepingAgent",
            "message": "Wake up!",
        })
        # Should fail with "not found" since no auto-wake is possible
        assert "No active session" in result.tool_output or "no matching agent" in result.tool_output or "not found" in result.tool_output.lower()

    def test_auto_wake_spawns_headless_agent(self):
        """When target not in registry, auto-wake creates a headless agent."""
        mock_mgr = MagicMock()
        mock_agent = make_mock_agent("SleepingAgent")
        mock_session_uuid = uuid.uuid4()

        self._mock_hf.find_agent_id_by_name.return_value = uuid.uuid4()
        factory_inst = self._mock_hf.HeadlessAgentFactory.return_value
        factory_inst.create_headless_agent.return_value = (mock_agent, mock_session_uuid)

        # Patch _run_auto_wake_loop so it doesn't actually start a thread loop
        with patch.object(SessionsSendTool, "_run_auto_wake_loop"):
            tool = SessionsSendTool(
                session_id="self",
                session_registry=session_to_agent,
                agent_manager=mock_mgr,
            )
            result = tool.run_impl({
                "action": "send",
                "agent_name": "SleepingAgent",
                "message": "Wake up and help!",
            })

        # Should succeed — auto-wake created the agent
        assert '"status": "accepted"' in result.tool_output
        # Factory was called
        factory_inst.create_headless_agent.assert_called_once()
        # Message was injected
        injection = mock_agent._pending_injections.get_nowait()
        assert injection["message"] == "Wake up and help!"

    def test_auto_wake_not_in_db_either(self):
        """When agent not found in DB, returns clear error."""
        mock_mgr = MagicMock()
        self._mock_hf.find_agent_id_by_name.return_value = None  # Not in DB

        tool = SessionsSendTool(
            session_id="self",
            session_registry=session_to_agent,
            agent_manager=mock_mgr,
        )
        result = tool.run_impl({
            "action": "send",
            "agent_name": "NonExistentAgent",
            "message": "Hello?",
        })
        assert "no matching" in result.tool_output.lower() or "not found" in result.tool_output.lower()

    def test_auto_wake_concurrent_spawn_protection(self):
        """Second concurrent auto-wake finds the agent already in registry."""
        mock_mgr = MagicMock()
        mock_agent = make_mock_agent("SharedAgent")
        mock_session_uuid = uuid.uuid4()

        # Pre-register the agent (simulates first auto-wake completing)
        session_to_agent[mock_session_uuid] = mock_agent

        self._mock_hf.find_agent_id_by_name.return_value = uuid.uuid4()

        tool = SessionsSendTool(
            session_id="self",
            session_registry=session_to_agent,
            agent_manager=mock_mgr,
        )
        result = tool.run_impl({
            "action": "send",
            "agent_name": "SharedAgent",
            "message": "Are you there?",
        })

        # Should use the already-registered agent, NOT create a new one
        assert '"status": "accepted"' in result.tool_output
        self._mock_hf.HeadlessAgentFactory.return_value.create_headless_agent.assert_not_called()

    def test_auto_wake_factory_error_returns_error_message(self):
        """When HeadlessAgentFactory fails, return clear error to the LLM."""
        mock_mgr = MagicMock()
        self._mock_hf.find_agent_id_by_name.return_value = uuid.uuid4()
        factory_inst = self._mock_hf.HeadlessAgentFactory.return_value
        factory_inst.create_headless_agent.side_effect = RuntimeError("LLM client init failed")

        tool = SessionsSendTool(
            session_id="self",
            session_registry=session_to_agent,
            agent_manager=mock_mgr,
        )
        result = tool.run_impl({
            "action": "send",
            "agent_name": "BrokenAgent",
            "message": "Hello",
        })
        assert "Failed to auto-wake" in result.tool_output
        assert "LLM client init failed" in result.tool_output


# ═══════════════════════════════════════════════════════════════════
# 4. SessionsSendTool — Synchronous Reply (timeout_seconds > 0)
# ═══════════════════════════════════════════════════════════════════

class TestSessionsSendSync:
    """Test synchronous reply-back flow."""

    def setup_method(self):
        session_to_agent.clear()
        _session_types.clear()

    def test_sync_reply_received(self):
        sid_self = uuid.uuid4()
        sid_target = uuid.uuid4()
        target = make_mock_agent("Replier")
        session_to_agent[sid_self] = make_mock_agent("Self")
        session_to_agent[sid_target] = target

        tool = SessionsSendTool(
            session_id=str(sid_self),
            session_registry=session_to_agent,
        )

        # Simulate target replying in a background thread
        def _simulate_reply():
            time.sleep(0.1)
            injection = target._pending_injections.get(timeout=2)
            # The injection should have a _reply_queue
            assert injection["expects_reply"] is True
            injection["_reply_queue"].put_nowait("Here's the answer: 42")

        reply_thread = threading.Thread(target=_simulate_reply)
        reply_thread.start()

        result = tool.run_impl({
            "action": "send",
            "agent_name": "Replier",
            "message": "What is the answer?",
            "timeout_seconds": 5,
        })

        reply_thread.join(timeout=10)

        # Reply is returned as plain text (not JSON) matching OpenClaw pattern
        assert "42" in result.tool_output
        assert "Reply from Replier" in result.tool_output or "42" in result.tool_output

    def test_sync_timeout(self):
        sid_self = uuid.uuid4()
        sid_target = uuid.uuid4()
        target = make_mock_agent("SlowAgent")
        session_to_agent[sid_self] = make_mock_agent("Self")
        session_to_agent[sid_target] = target

        tool = SessionsSendTool(
            session_id=str(sid_self),
            session_registry=session_to_agent,
        )

        result = tool.run_impl({
            "action": "send",
            "agent_name": "SlowAgent",
            "message": "Respond quickly!",
            "timeout_seconds": 0.5,  # Very short timeout
        })

        assert '"status": "timeout"' in result.tool_output


# ═══════════════════════════════════════════════════════════════════
# 5. ScheduledTaskDaemon — Real execution via HeadlessAgentFactory
# ═══════════════════════════════════════════════════════════════════

class TestScheduledTaskDaemon:
    """Test that _execute_task uses HeadlessAgentFactory (not the old stub).

    The daemon uses deferred imports inside _execute_task, so we pre-seed
    a mock headless_factory module in sys.modules.
    """

    def setup_method(self):
        session_to_agent.clear()
        _session_types.clear()
        # Pre-seed mock headless_factory for deferred imports in _execute_task
        self._mock_hf = types.ModuleType("src.ii_agent.agents.headless_factory")
        self._mock_hf.HeadlessAgentFactory = MagicMock()
        self._mock_hf.run_headless_turn = MagicMock()
        self._mock_hf.run_headless_loop = MagicMock()
        self._mock_hf.find_agent_id_by_name = MagicMock()
        sys.modules["src.ii_agent.agents.headless_factory"] = self._mock_hf

    def teardown_method(self):
        sys.modules.pop("src.ii_agent.agents.headless_factory", None)

    def _make_daemon(self):
        from src.ii_agent.db.scheduled_task_daemon import ScheduledTaskDaemon
        mock_mgr = MagicMock()
        daemon = ScheduledTaskDaemon(mock_mgr, poll_interval_seconds=1)
        return daemon, mock_mgr

    def _make_task_dict(self, **overrides):
        task = {
            "id": str(uuid.uuid4()),
            "agent_id": str(uuid.uuid4()),
            "name": "Test Cron Task",
            "cron_expression": "0 * * * *",
            "instruction": "Generate a daily summary report.",
            "consecutive_errors": 0,
            "delete_after_run": False,
        }
        task.update(overrides)
        return task

    def test_execute_task_uses_factory(self):
        """_execute_task should use HeadlessAgentFactory, not the old stub."""
        daemon, mock_mgr = self._make_daemon()
        task = self._make_task_dict()

        mock_agent = make_mock_agent("CronAgent")
        mock_session = uuid.uuid4()
        mock_agent.agent_session_id = uuid.uuid4()

        MockFactory = self._mock_hf.HeadlessAgentFactory
        factory_inst = MockFactory.return_value
        factory_inst.create_headless_agent.return_value = (mock_agent, mock_session)
        self._mock_hf.run_headless_turn.return_value = "Report generated successfully."

        daemon._execute_task(task)

        # Verify factory was used
        MockFactory.assert_called_once_with(mock_mgr)
        factory_inst.create_headless_agent.assert_called_once()
        call_kwargs = factory_inst.create_headless_agent.call_args
        assert call_kwargs.kwargs["run_kind"] == "cron"
        assert call_kwargs.kwargs["session_type"] == "cron"

        # Verify agent was run
        self._mock_hf.run_headless_turn.assert_called_once()
        assert self._mock_hf.run_headless_turn.call_args.kwargs["timeout_seconds"] == 600

        # Verify completion was recorded
        mock_mgr.mark_task_completed.assert_called_once()
        call_args = mock_mgr.mark_task_completed.call_args
        assert call_args[0][1] == "ok"  # status
        assert "Report generated successfully" in call_args.kwargs.get("result_summary", "")

        # Verify cleanup was called
        factory_inst.cleanup.assert_called_once_with(mock_session)

    def test_execute_task_error_handling(self):
        """When agent execution fails, error is recorded and cleanup still happens."""
        daemon, mock_mgr = self._make_daemon()
        task = self._make_task_dict()

        factory_inst = self._mock_hf.HeadlessAgentFactory.return_value
        factory_inst.create_headless_agent.side_effect = RuntimeError("Agent def not found")

        daemon._execute_task(task)

        # Verify error was recorded
        mock_mgr.mark_task_completed.assert_called_once()
        call_args = mock_mgr.mark_task_completed.call_args
        assert call_args[0][1] == "error"
        assert "Agent def not found" in call_args.kwargs.get("error", "")

    def test_execute_task_delete_after_run(self):
        """One-shot tasks are deleted after successful execution."""
        daemon, mock_mgr = self._make_daemon()
        task = self._make_task_dict(delete_after_run=True)

        mock_agent = make_mock_agent("OneShot")
        mock_session = uuid.uuid4()
        mock_agent.agent_session_id = uuid.uuid4()

        factory_inst = self._mock_hf.HeadlessAgentFactory.return_value
        factory_inst.create_headless_agent.return_value = (mock_agent, mock_session)
        self._mock_hf.run_headless_turn.return_value = "Done."

        daemon._execute_task(task)

        # Verify task was deleted
        mock_mgr.delete_scheduled_task.assert_called_once()

    def test_execute_task_cleanup_on_success(self):
        """Cleanup is always called even on success."""
        daemon, mock_mgr = self._make_daemon()
        task = self._make_task_dict()

        mock_agent = make_mock_agent("CleanupAgent")
        mock_session = uuid.uuid4()
        mock_agent.agent_session_id = None

        factory_inst = self._mock_hf.HeadlessAgentFactory.return_value
        factory_inst.create_headless_agent.return_value = (mock_agent, mock_session)
        self._mock_hf.run_headless_turn.return_value = "Done."

        daemon._execute_task(task)

        factory_inst.cleanup.assert_called_once_with(mock_session)

    def test_no_simulate_stub_remains(self):
        """Verify the old 'Simulate execution for now' stub is gone."""
        import inspect
        from src.ii_agent.db.scheduled_task_daemon import ScheduledTaskDaemon
        source = inspect.getsource(ScheduledTaskDaemon._execute_task)
        assert "Simulate execution" not in source
        assert "HeadlessAgentFactory" in source


# ═══════════════════════════════════════════════════════════════════
# 6. Poll-and-execute flow (backoff, auto-disable, locking)
# ═══════════════════════════════════════════════════════════════════

class TestPollAndExecute:
    """Test the poll loop in ScheduledTaskDaemon."""

    def _make_daemon(self):
        from src.ii_agent.db.scheduled_task_daemon import ScheduledTaskDaemon
        mock_mgr = MagicMock()
        daemon = ScheduledTaskDaemon(mock_mgr, poll_interval_seconds=1)
        return daemon, mock_mgr

    def test_auto_disable_after_max_errors(self):
        daemon, mock_mgr = self._make_daemon()
        task = {
            "id": str(uuid.uuid4()),
            "agent_id": str(uuid.uuid4()),
            "name": "Failing Task",
            "cron_expression": "* * * * *",
            "instruction": "This always fails",
            "consecutive_errors": 10,  # At max
        }
        mock_mgr.get_due_tasks.return_value = [task]

        daemon._poll_and_execute()

        # Should auto-disable, not execute
        mock_mgr.update_scheduled_task.assert_called_once()
        call_args = mock_mgr.update_scheduled_task.call_args
        assert call_args[0][1] == {"is_enabled": False}

    def test_skip_already_running(self):
        daemon, mock_mgr = self._make_daemon()
        task = {
            "id": str(uuid.uuid4()),
            "agent_id": str(uuid.uuid4()),
            "name": "Running Task",
            "cron_expression": "* * * * *",
            "instruction": "Do something",
            "consecutive_errors": 0,
        }
        mock_mgr.get_due_tasks.return_value = [task]
        mock_mgr.mark_task_running.return_value = False  # Lock not acquired

        daemon._poll_and_execute()

        # Should not try to execute
        mock_mgr.mark_task_completed.assert_not_called()

    def test_empty_due_tasks(self):
        daemon, mock_mgr = self._make_daemon()
        mock_mgr.get_due_tasks.return_value = []

        daemon._poll_and_execute()

        mock_mgr.mark_task_running.assert_not_called()


# ═══════════════════════════════════════════════════════════════════
# 7. ws_server.py uses shared session_registry
# ═══════════════════════════════════════════════════════════════════

class TestWsServerSessionRegistryIntegration:
    """Verify ws_server.py imports from the shared session_registry module."""

    def test_ws_server_imports_shared_registry(self):
        """The ws_server module should import session_to_agent from session_registry."""
        import importlib
        import ast

        ws_server_path = _ROOT / "ws_server.py"
        source = ws_server_path.read_text(encoding="utf-8")
        tree = ast.parse(source)

        found_import = False
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if node.module and "session_registry" in node.module:
                    imported_names = [alias.name for alias in node.names]
                    if "session_to_agent" in imported_names:
                        found_import = True
                        break

        assert found_import, (
            "ws_server.py should import session_to_agent from "
            "src.ii_agent.agents.session_registry"
        )

    def test_ws_server_no_local_session_to_agent_dict(self):
        """ws_server should NOT define its own session_to_agent = {} anymore."""
        import ast

        ws_server_path = _ROOT / "ws_server.py"
        source = ws_server_path.read_text(encoding="utf-8")
        tree = ast.parse(source)

        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "session_to_agent":
                        if isinstance(node.value, ast.Dict) and len(node.value.keys) == 0:
                            pytest.fail(
                                "ws_server.py still defines a local "
                                "'session_to_agent: Dict = {}'. "
                                "It should import from session_registry.py"
                            )

    def test_ws_server_uses_register_session(self):
        """ws_server should call _register_session() instead of direct dict assignment."""
        ws_server_path = _ROOT / "ws_server.py"
        source = ws_server_path.read_text(encoding="utf-8")

        assert "_register_session" in source, (
            "ws_server.py should use _register_session() from session_registry"
        )
        assert "_unregister_session" in source, (
            "ws_server.py should use _unregister_session() from session_registry"
        )


# ═══════════════════════════════════════════════════════════════════
# 8. Auto-wake background loop (static method)
# ═══════════════════════════════════════════════════════════════════

class TestAutoWakeLoop:
    """Test the background auto-wake loop lifecycle."""

    def setup_method(self):
        session_to_agent.clear()
        _session_types.clear()
        # Pre-seed mock headless_factory for deferred import in _run_auto_wake_loop
        self._mock_hf = types.ModuleType("src.ii_agent.agents.headless_factory")
        self._mock_hf.run_headless_loop = MagicMock()
        sys.modules["src.ii_agent.agents.headless_factory"] = self._mock_hf

    def teardown_method(self):
        sys.modules.pop("src.ii_agent.agents.headless_factory", None)

    def test_wake_loop_calls_run_headless_loop(self):
        """_run_auto_wake_loop should call run_headless_loop and then cleanup."""
        mock_factory = MagicMock()
        mock_agent = make_mock_agent("WakeTarget")
        mock_session = uuid.uuid4()

        SessionsSendTool._run_auto_wake_loop(
            mock_factory, mock_agent, mock_session, "WakeTarget"
        )

        self._mock_hf.run_headless_loop.assert_called_once()
        call_kwargs = self._mock_hf.run_headless_loop.call_args
        assert call_kwargs.kwargs.get("idle_timeout_seconds", 0) == 300
        assert call_kwargs.kwargs.get("max_turns", 0) == 50

        # Cleanup should always be called
        mock_factory.cleanup.assert_called_once_with(mock_session)

    def test_wake_loop_cleanup_on_error(self):
        """Even if run_headless_loop raises, cleanup is still called."""
        self._mock_hf.run_headless_loop.side_effect = RuntimeError("LLM error")
        mock_factory = MagicMock()
        mock_session = uuid.uuid4()

        SessionsSendTool._run_auto_wake_loop(
            mock_factory, make_mock_agent("Err"), mock_session, "Err"
        )

        mock_factory.cleanup.assert_called_once_with(mock_session)
