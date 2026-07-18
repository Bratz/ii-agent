"""Tool for performing deep research on a complex topic.

Falls back to web_search + LLM summarisation when the full
ii_researcher.reasoning stack is not installed.
"""

from typing import Any, Optional
import asyncio
import logging

from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput

logger = logging.getLogger(__name__)

# Try to import the heavyweight reasoning agent; gracefully degrade if absent.
try:
    from src.ii_researcher.reasoning.agent import ReasoningAgent
    from src.ii_researcher.reasoning.builders.report import ReportType
    _HAS_REASONING_AGENT = True
except ImportError:
    _HAS_REASONING_AGENT = False
    logger.info(
        "ii_researcher.reasoning not installed — DeepResearchTool will use "
        "web_search fallback"
    )


def _on_token(token: str):
    """Callback for processing streamed tokens."""
    print(token, end="", flush=True)


def _get_event_loop():
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop


class DeepResearchTool(LLMTool):
    name = "deep_research"

    description = (
        "Perform deep research on a complex topic. Good for comprehensive "
        "surveys, deep analysis, or niche answers that are hard to find with "
        "a single search. Returns a structured research report."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "The query to perform deep research on.",
            },
        },
        "required": ["query"],
    }

    def __init__(self):
        super().__init__()
        self.answer: str = ""

    @property
    def should_stop(self):
        return self.answer != ""

    def reset(self):
        self.answer = ""

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        query = tool_input["query"]
        logger.info("Deep research requested: %s", query)

        # --- Full reasoning agent path ---
        if _HAS_REASONING_AGENT:
            agent = ReasoningAgent(
                question=query, report_type=ReportType.BASIC
            )
            result = _get_event_loop().run_until_complete(
                agent.run(on_token=_on_token, is_stream=True)
            )
            assert result, "ReasoningAgent returned empty answer"
            self.answer = result
            return ToolImplOutput(result, "Deep research completed")

        # --- Fallback: use web_search tool if available in the tool set ---
        if message_history is not None:
            # Return a helpful error so the LLM can use web_search instead
            return ToolImplOutput(
                tool_output=(
                    "The deep_research reasoning engine is not installed. "
                    "Please use the web_search tool instead to research this "
                    f"topic: {query}\n\n"
                    "Suggested approach:\n"
                    "1. Use web_search with 3-5 targeted queries\n"
                    "2. Synthesise the results into a structured report\n"
                    "3. Cite sources with URLs"
                ),
                tool_result_message="Deep research unavailable — use web_search fallback",
            )

        return ToolImplOutput(
            tool_output="Deep research is unavailable (ReasoningAgent not installed).",
            tool_result_message="Deep research unavailable",
        )

    def get_tool_start_message(self, tool_input: dict[str, Any]) -> str:
        return f"Performing deep research on: {tool_input['query']}"
