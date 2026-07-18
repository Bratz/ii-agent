"""Pi coding agent integration — embeds Pi (badlogic/pi-mono) as a code
execution engine via its RPC subprocess mode (JSONL over stdin/stdout).

Exports:
    PiSession           — manages the ``pi --rpc`` subprocess lifecycle
    PiCodeExecutionTool — LLMTool that delegates coding tasks to Pi
"""

from src.ii_agent.tools.pi.pi_session import PiSession, PiPromptResult
from src.ii_agent.tools.pi.pi_code_execution_tool import PiCodeExecutionTool

__all__ = ["PiSession", "PiPromptResult", "PiCodeExecutionTool"]
