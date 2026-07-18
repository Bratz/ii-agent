"""Tests for graceful unknown-tool handling in AgentToolManager.

Validates that when the LLM hallucinates a tool name (or a skill references
a non-existent tool), the system returns a synthetic error string to the LLM
instead of crashing with a ValueError.  This matches OpenClaw's behavior.

Uses direct imports to avoid the heavy __init__.py import chain.
"""
import asyncio
import logging
import os
import sys
import types

import pytest

# ---------------------------------------------------------------------------
# Bootstrap: stub heavy dependencies so we can import tool_manager directly
# ---------------------------------------------------------------------------
_SRC = os.path.join(os.path.dirname(__file__), os.pardir, "src")
sys.path.insert(0, os.path.abspath(_SRC))

# Stub modules that tool_manager.py imports transitively
for mod_name in (
    "src",
    "src.ii_agent",
    "src.ii_agent.llm",
    "src.ii_agent.llm.base",
    "src.ii_agent.llm.context_manager",
    "src.ii_agent.llm.context_manager.llm_summarizing",
    "src.ii_agent.llm.context_manager.base",
    "src.ii_agent.llm.token_counter",
    "src.ii_agent.llm.message_history",
    "src.ii_agent.tools",
    "src.ii_agent.tools.base",
    "src.ii_agent.tools.advanced_tools",
    "src.ii_agent.tools.advanced_tools.image_search_tool",
    "src.ii_agent.tools.memory",
    "src.ii_agent.tools.memory.compactify_memory",
    "src.ii_agent.tools.memory.simple_memory",
    "src.ii_agent.tools.slide_deck_tool",
    "src.ii_agent.tools.web_search_tool",
    "src.ii_agent.tools.visit_webpage_tool",
    "src.ii_agent.tools.str_replace_tool_relative",
    "src.ii_agent.tools.static_deploy_tool",
    "src.ii_agent.tools.sequential_thinking_tool",
    "src.ii_agent.tools.message_tool",
    "src.ii_agent.tools.complete_tool",
    "src.ii_agent.tools.bash_tool",
    "src.ii_agent.tools.browser_tools",
    "src.ii_agent.tools.visualizer",
    "src.ii_agent.tools.advanced_tools.audio_tool",
    "src.ii_agent.tools.advanced_tools.video_gen_tool",
    "src.ii_agent.tools.advanced_tools.image_gen_tool",
    "src.ii_agent.tools.advanced_tools.pdf_tool",
    "src.ii_agent.tools.conversation_report_tool",
    "src.ii_agent.tools.pdf_report_tool",
    "src.ii_agent.tools.list_html_links_tool",
    "src.ii_agent.tools.chart_tool",
    "src.ii_agent.browser",
    "src.ii_agent.browser.browser",
    "src.ii_agent.utils",
    "src.ii_agent.core",
    "src.ii_agent.core.event",
    "src.ii_agent.core.event_stream",
):
    if mod_name not in sys.modules:
        sys.modules[mod_name] = types.ModuleType(mod_name)


# Minimal fakes for the classes tool_manager.py actually references
class _FakeLLMTool:
    """Minimal stub implementing the LLMTool interface."""

    def __init__(self, name: str, return_value: str = "ok"):
        self.name = name
        self._return_value = return_value

    def run(self, tool_input, history):
        return self._return_value


class _FakeToolCallParams:
    """Minimal stub for ToolCallParameters."""

    def __init__(self, tool_name: str, tool_input: dict | None = None, tool_call_id: str = "tc_1"):
        self.tool_name = tool_name
        self.tool_input = tool_input or {}
        self.tool_call_id = tool_call_id


# Provide stubs on the already-registered modules so the import succeeds
_base_mod = sys.modules["src.ii_agent.tools.base"]
_base_mod.LLMTool = _FakeLLMTool  # type: ignore[attr-defined]

_msg_mod = sys.modules["src.ii_agent.llm.message_history"]
_msg_mod.ToolCallParameters = _FakeToolCallParams  # type: ignore[attr-defined]
_msg_mod.MessageHistory = type("MessageHistory", (), {})  # type: ignore[attr-defined]

_llm_base = sys.modules["src.ii_agent.llm.base"]
_llm_base.LLMClient = type("LLMClient", (), {})  # type: ignore[attr-defined]

_ctx_sum = sys.modules["src.ii_agent.llm.context_manager.llm_summarizing"]
_ctx_sum.LLMSummarizingContextManager = type("LLMSummarizingContextManager", (), {})  # type: ignore[attr-defined]

_tok_mod = sys.modules["src.ii_agent.llm.token_counter"]
_tok_mod.TokenCounter = type("TokenCounter", (), {})  # type: ignore[attr-defined]

# Stubs for all tool classes that get_system_tools references
for attr in (
    "MessageTool", "SequentialThinkingTool", "ChartTool",
    "PrepareReportTool", "PdfReportTool",
    "WebSearchTool", "VisitWebpageTool", "StaticDeployTool",
    "StrReplaceEditorTool", "ListHtmlLinksTool",
    "SlideDeckInitTool", "SlideDeckCompleteTool", "DisplayImageTool",
    "ImageSearchTool", "AudioTranscribeTool", "AudioGenerateTool",
    "VideoGenerateFromTextTool", "ImageGenerateTool", "PdfTextExtractTool",
    "CompactifyMemoryTool", "SimpleMemoryTool",
    "BrowserNavigationTool", "BrowserRestartTool", "BrowserScrollDownTool",
    "BrowserScrollUpTool", "BrowserViewTool", "BrowserWaitTool",
    "BrowserSwitchTabTool", "BrowserOpenNewTabTool", "BrowserClickTool",
    "BrowserEnterTextTool", "BrowserPressKeyTool",
    "BrowserGetSelectOptionsTool", "BrowserSelectDropdownOptionTool",
    "Browser",
):
    # Put on whichever stub module it belongs to
    for m_name in sys.modules:
        if m_name.startswith("src.ii_agent."):
            setattr(sys.modules[m_name], attr, type(attr, (), {}))

# CompleteTool / ReturnControlToUserTool need should_stop + answer + name attrs
class _FakeCompleteTool:
    name = "return_control_to_user"
    should_stop = False
    answer = ""
    def reset(self): pass

_comp_mod = sys.modules["src.ii_agent.tools.complete_tool"]
_comp_mod.CompleteTool = _FakeCompleteTool  # type: ignore[attr-defined]
_comp_mod.ReturnControlToUserTool = _FakeCompleteTool  # type: ignore[attr-defined]

# Event types
class _FakeEventType:
    TOOL_CALL = "TOOL_CALL"
    TOOL_RESULT = "TOOL_RESULT"

_event_mod = sys.modules["src.ii_agent.core.event"]
_event_mod.EventType = _FakeEventType  # type: ignore[attr-defined]
_event_mod.RealtimeEvent = type("RealtimeEvent", (), {"__init__": lambda self, **kw: None})  # type: ignore[attr-defined]

_utils_mod = sys.modules["src.ii_agent.utils"]
_utils_mod.WorkspaceManager = type("WorkspaceManager", (), {})  # type: ignore[attr-defined]

# Provide create_bash_tool / create_docker_bash_tool stubs
_bash_mod = sys.modules["src.ii_agent.tools.bash_tool"]
_bash_mod.create_bash_tool = lambda **kw: _FakeLLMTool("bash")  # type: ignore[attr-defined]
_bash_mod.create_docker_bash_tool = lambda **kw: _FakeLLMTool("bash")  # type: ignore[attr-defined]

# Now import tool_manager
import importlib.util as _iu

_spec = _iu.spec_from_file_location(
    "tool_manager",
    os.path.join(_SRC, "ii_agent", "tools", "tool_manager.py"),
)
_tm_mod = _iu.module_from_spec(_spec)
_spec.loader.exec_module(_tm_mod)

AgentToolManager = _tm_mod.AgentToolManager


# ===========================================================================
# Fixtures
# ===========================================================================

@pytest.fixture
def tool_manager():
    """Create an AgentToolManager with two known tools: message, sequential_thinking."""
    tools = [
        _FakeLLMTool("message", return_value="message sent"),
        _FakeLLMTool("sequential_thinking", return_value="thought recorded"),
    ]
    logger = logging.getLogger("test_unknown_tool")
    return AgentToolManager(tools=tools, logger_for_agent_logs=logger)


# ===========================================================================
# Tests — Synchronous run_tool
# ===========================================================================

class TestGracefulUnknownToolSync:
    """Tests for run_tool() graceful unknown-tool handling."""

    def test_known_tool_works_normally(self, tool_manager):
        """Known tools should execute and return their result."""
        params = _FakeToolCallParams("message", {"text": "hello"})
        result = tool_manager.run_tool(params, None)
        assert result == "message sent"

    def test_unknown_tool_returns_error_string(self, tool_manager):
        """Unknown tools should return an error string, not raise ValueError."""
        params = _FakeToolCallParams("draft_email", {"to": "bob@x.com"})
        result = tool_manager.run_tool(params, None)
        assert isinstance(result, str)
        assert "ERROR" in result
        assert "draft_email" in result

    def test_unknown_tool_lists_available_tools(self, tool_manager):
        """The error string should list available tools so the LLM can self-correct."""
        params = _FakeToolCallParams("nonexistent_tool", {})
        result = tool_manager.run_tool(params, None)
        assert "message" in result
        assert "sequential_thinking" in result

    def test_unknown_tool_does_not_raise(self, tool_manager):
        """Ensure ValueError is NOT raised for unknown tools."""
        params = _FakeToolCallParams("hallucinated_tool_42", {})
        # This should NOT raise
        result = tool_manager.run_tool(params, None)
        assert isinstance(result, str)

    def test_get_tool_still_raises_for_direct_callers(self, tool_manager):
        """get_tool() itself should still raise ValueError for callers that want it."""
        with pytest.raises(ValueError, match="not found"):
            tool_manager.get_tool("nonexistent")


# ===========================================================================
# Tests — Async run_tool_async
# ===========================================================================

class TestGracefulUnknownToolAsync:
    """Tests for run_tool_async() graceful unknown-tool handling."""

    def test_async_unknown_tool_returns_error_string(self, tool_manager):
        """Unknown tools in async path should return error string, not crash."""
        params = _FakeToolCallParams("draft_email", {"to": "bob@x.com"})
        loop = asyncio.new_event_loop()
        try:
            result = loop.run_until_complete(
                tool_manager.run_tool_async(params, None)
            )
        finally:
            loop.close()
        assert isinstance(result, str)
        assert "ERROR" in result
        assert "draft_email" in result

    def test_async_known_tool_works(self, tool_manager):
        """Known tools in async path should work normally."""
        params = _FakeToolCallParams("message", {"text": "hi"})
        loop = asyncio.new_event_loop()
        try:
            result = loop.run_until_complete(
                tool_manager.run_tool_async(params, None)
            )
        finally:
            loop.close()
        assert result == "message sent"

    def test_async_unknown_tool_lists_available(self, tool_manager):
        """Async error string should list available tools."""
        params = _FakeToolCallParams("nonexistent_async", {})
        loop = asyncio.new_event_loop()
        try:
            result = loop.run_until_complete(
                tool_manager.run_tool_async(params, None)
            )
        finally:
            loop.close()
        assert "message" in result
        assert "sequential_thinking" in result


# ===========================================================================
# Edge cases
# ===========================================================================

class TestEdgeCases:
    """Edge cases for unknown tool handling."""

    def test_empty_tool_name(self, tool_manager):
        """Empty string tool name should return error, not crash."""
        params = _FakeToolCallParams("", {})
        result = tool_manager.run_tool(params, None)
        assert isinstance(result, str)
        assert "ERROR" in result

    def test_tool_name_with_special_chars(self, tool_manager):
        """Tool name with special characters should be handled gracefully."""
        params = _FakeToolCallParams("draft-email/v2", {"body": "test"})
        result = tool_manager.run_tool(params, None)
        assert isinstance(result, str)
        assert "ERROR" in result

    def test_multiple_unknown_tools_sequential(self, tool_manager):
        """Multiple unknown tool calls should all return error strings."""
        for name in ["draft_email", "send_sms", "call_api_v3"]:
            params = _FakeToolCallParams(name, {})
            result = tool_manager.run_tool(params, None)
            assert isinstance(result, str)
            assert "ERROR" in result
            assert name in result
