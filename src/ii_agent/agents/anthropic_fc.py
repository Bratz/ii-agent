import asyncio
import json
import logging
import queue as thread_queue
import time
from typing import Any, Optional, TYPE_CHECKING
import uuid

from typing import List
from fastapi import WebSocket
from src.ii_agent.agents.base import BaseAgent
from src.ii_agent.core.event import EventType, RealtimeEvent
from src.ii_agent.llm.base import LLMClient, TextResult, ToolCallParameters
from src.ii_agent.llm.context_manager.base import ContextManager
from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import ToolImplOutput, LLMTool
from src.ii_agent.tools.utils import encode_image
from src.ii_agent.db.manager import DatabaseManager
from src.ii_agent.tools import AgentToolManager
from src.ii_agent.utils.constants import COMPLETE_MESSAGE
from src.ii_agent.utils.workspace_manager import WorkspaceManager
from src.ii_agent.agents.loop_detector import LoopDetector

if TYPE_CHECKING:
    from src.ii_agent.db.pg_manager import AgentManager

TOOL_RESULT_INTERRUPT_MESSAGE = "Tool execution interrupted by user."
AGENT_INTERRUPT_MESSAGE = "Agent interrupted by user."
TOOL_CALL_INTERRUPT_FAKE_MODEL_RSP = (
    "Tool execution interrupted by user. You can resume by providing a new instruction."
)
AGENT_INTERRUPT_FAKE_MODEL_RSP = (
    "Agent interrupted by user. You can resume by providing a new instruction."
)


class AnthropicFC(BaseAgent):
    name = "general_agent"
    description = """\
A general agent that can accomplish tasks and answer questions.

If you are faced with a task that involves more than a few steps, or if the task is complex, or if the instructions are very long,
try breaking down the task into smaller steps. After call this tool to update or create a plan, use write_file or str_replace_tool to update the plan to todo.md
"""
    input_schema = {
        "type": "object",
        "properties": {
            "instruction": {
                "type": "string",
                "description": "The instruction to the agent.",
            },
        },
        "required": ["instruction"],
    }
    websocket: Optional[WebSocket]

    def __init__(
        self,
        system_prompt: str,
        client: LLMClient,
        tools: List[LLMTool],
        workspace_manager: WorkspaceManager,
        message_queue: asyncio.Queue,
        logger_for_agent_logs: logging.Logger,
        context_manager: ContextManager,
        max_output_tokens_per_turn: int = 8192,
        max_turns: int = 10,
        websocket: Optional[WebSocket] = None,
        session_id: Optional[uuid.UUID] = None,
        interactive_mode: bool = True,
    ):
        """Initialize the agent.

        Args:
            system_prompt: The system prompt to use
            client: The LLM client to use
            tools: List of tools to use
            message_queue: Message queue for real-time communication
            logger_for_agent_logs: Logger for agent logs
            context_manager: Context manager for managing conversation context
            max_output_tokens_per_turn: Maximum tokens per turn
            max_turns: Maximum number of turns
            websocket: Optional WebSocket for real-time communication
            session_id: UUID of the session this agent belongs to
        """
        super().__init__()
        self.workspace_manager = workspace_manager
        self.system_prompt = system_prompt
        self.client = client
        self.tool_manager = AgentToolManager(
            tools=tools,
            logger_for_agent_logs=logger_for_agent_logs,
            interactive_mode=interactive_mode,
        )

        self.logger_for_agent_logs = logger_for_agent_logs
        self.max_output_tokens = max_output_tokens_per_turn
        self.max_turns = max_turns

        self.interrupted = False
        self.history = MessageHistory(context_manager)
        self.session_id = session_id

        # Transient per-turn system prompt injection (OpenClaw extraSystemPrompt pattern).
        # Set externally (e.g. by ws_server @mention routing); cleared after one LLM call.
        self._extra_system_hint: Optional[str] = None

        # ── Async sub-agent completion injection (OpenClaw auto-announce) ──
        # Thread-safe queue: background threads push completions here,
        # the turn loop drains them as synthetic user messages.
        self._pending_injections: thread_queue.Queue = thread_queue.Queue()

        # ── Reply-back queues (OpenClaw synchronous reply) ──
        # When an inter-agent message has expects_reply=True, the sender's
        # reply_queue is stored here so we can push the LLM's response back.
        self._reply_queues: list = []

        # ── Loop detection (OpenClaw-style guardrails) ──
        self._loop_detector = LoopDetector()

        # Initialize database manager (SQLite — legacy path)
        self.db_manager = DatabaseManager()

        # PostgreSQL persistence flags — set by ws_server.py for DB-backed agents
        self._use_pg_events: bool = False
        self._pg_agent_manager: Optional["AgentManager"] = None
        self._pg_session_id: Optional[str] = None

        self.message_queue = message_queue
        self.websocket = websocket

    def _event_to_role(self, event: RealtimeEvent) -> str:
        """Map a RealtimeEvent type to a message role for PG persistence."""
        role_map = {
            EventType.USER_MESSAGE: "user",
            EventType.AGENT_RESPONSE: "assistant",
            EventType.AGENT_RESPONSE_INTERRUPTED: "assistant",
            EventType.AGENT_THINKING: "assistant",
            EventType.TOOL_CALL: "tool",
            EventType.TOOL_RESULT: "tool",
            EventType.PROCESSING: "system",
            EventType.ERROR: "system",
        }
        return role_map.get(event.type, "system")

    async def _process_messages(self):
        try:
            while True:
                try:
                    message: RealtimeEvent = await self.message_queue.get()

                    # Save events to the appropriate database
                    if self.session_id is not None:
                        if self._use_pg_events and self._pg_agent_manager and self._pg_session_id:
                            # DB-backed agent → persist to PostgreSQL (spinedb.agent_message)
                            try:
                                content_text = ""
                                if isinstance(message.content, dict):
                                    content_text = message.content.get(
                                        "text", message.content.get("message", "")
                                    )
                                elif isinstance(message.content, str):
                                    content_text = message.content

                                self._pg_agent_manager.save_agent_message(
                                    session_id=uuid.UUID(str(self._pg_session_id)),
                                    role=self._event_to_role(message),
                                    content=str(content_text)[:10000] if content_text else None,
                                    event_type=message.type.value if hasattr(message.type, 'value') else str(message.type),
                                    event_payload=message.content if isinstance(message.content, dict) else {"text": str(message.content)},
                                )
                            except Exception as pg_err:
                                self.logger_for_agent_logs.warning(
                                    f"PG event persistence failed (falling back to SQLite): {pg_err}"
                                )
                                self.db_manager.save_event(self.session_id, message)
                        else:
                            # Legacy path → persist to SQLite
                            self.db_manager.save_event(self.session_id, message)
                    else:
                        self.logger_for_agent_logs.info(
                            f"No session ID, skipping event: {message}"
                        )

                    # Only send to websocket if this is not an event from the client and websocket exists
                    if (
                        message.type != EventType.USER_MESSAGE
                        and self.websocket is not None
                    ):
                        try:
                            await self.websocket.send_json(message.model_dump())
                        except Exception as e:
                            # If websocket send fails, just log it and continue processing
                            self.logger_for_agent_logs.warning(
                                f"Failed to send message to websocket: {str(e)}"
                            )
                            # Set websocket to None to prevent further attempts
                            self.websocket = None

                    self.message_queue.task_done()
                except asyncio.CancelledError:
                    break
                except Exception as e:
                    self.logger_for_agent_logs.error(
                        f"Error processing WebSocket message: {str(e)}"
                    )
        except asyncio.CancelledError:
            self.logger_for_agent_logs.info("Message processor stopped")
        except Exception as e:
            self.logger_for_agent_logs.error(f"Error in message processor: {str(e)}")

    def _validate_tool_parameters(self):
        """Validate tool parameters and check for duplicates."""
        tool_params = [tool.get_tool_param() for tool in self.tool_manager.get_tools()]
        tool_names = [param.name for param in tool_params]
        sorted_names = sorted(tool_names)
        for i in range(len(sorted_names) - 1):
            if sorted_names[i] == sorted_names[i + 1]:
                raise ValueError(f"Tool {sorted_names[i]} is duplicated")
        return tool_params

    def start_message_processing(self):
        """Start processing the message queue."""
        return asyncio.create_task(self._process_messages())

    # ── Async sub-agent injection helpers (OpenClaw auto-announce) ────

    def _drain_pending_injections(self) -> bool:
        """Drain pending sub-agent completions into conversation history.

        OpenClaw equivalent: auto-announce dispatch — when a child session
        completes, the result is injected as a synthetic user message into
        the parent's conversation so the LLM sees it on the next turn.

        Returns True if any completions were injected.
        """
        injected = False
        while True:
            try:
                completion = self._pending_injections.get_nowait()
            except thread_queue.Empty:
                break

            # Check if this is an inter-agent message
            if completion.get("inter_agent_message"):
                sender = completion.get("sender_label", "Unknown Agent")
                sender_sid = completion.get("sender_session_id", "?")
                msg = completion.get("message", "")
                expects_reply = completion.get("expects_reply", False)
                reply_queue = completion.get("_reply_queue")

                reply_tag = ""
                if expects_reply and reply_queue is not None:
                    reply_tag = " [REPLY REQUESTED]"
                    self._reply_queues.append((reply_queue, sender_sid))

                inject_msg = (
                    f"[Message from {sender} (session {sender_sid[:8]}){reply_tag}]\n\n"
                    f"{msg}"
                )
                self.history.add_user_prompt(inject_msg, [])
                self.logger_for_agent_logs.info(
                    "Injected inter-agent message from %s (%d chars, expects_reply=%s)",
                    sender, len(msg), expects_reply,
                )
                injected = True
                continue

            # Check if this is a canvas eval result
            if completion.get("canvas_eval_result"):
                eval_id = completion.get("eval_id", "?")
                result = completion.get("result", "")
                surface_id = completion.get("surface_id", "")
                inject_msg = (
                    f"[Canvas eval result (surface '{surface_id}')]\n\n"
                    f"eval_id: {eval_id}\n"
                    f"Result: {result}"
                )
                self.history.add_user_prompt(inject_msg, [])
                self.logger_for_agent_logs.info(
                    "Injected canvas eval result: %s", eval_id[:8],
                )
                injected = True
                continue

            # Check if this is a canvas snapshot response
            if completion.get("canvas_snapshot"):
                snapshot_id = completion.get("snapshot_id", "?")
                surface_id = completion.get("surface_id", "")
                messages = completion.get("messages", [])
                inject_msg = (
                    f"[Canvas snapshot (surface '{surface_id}')]\n\n"
                    f"snapshot_id: {snapshot_id}\n"
                    f"Components: {len(messages)} A2UI messages captured\n"
                    f"State: {json.dumps(messages[:3], indent=2) if messages else '(empty)'}..."
                )
                self.history.add_user_prompt(inject_msg, [])
                self.logger_for_agent_logs.info(
                    "Injected canvas snapshot: %s", snapshot_id[:8],
                )
                injected = True
                continue

            # Check if this is a cron event vs sub-agent completion
            if "cron_task" in completion:
                cron_name = completion.get("cron_job_name", "unnamed")
                cron_task = completion.get("cron_task", "")
                inject_msg = (
                    f"[Scheduled Task '{cron_name}' fired]\n\n"
                    f"Task instruction: {cron_task}\n\n"
                    f"Please execute this scheduled task now."
                )
                self.history.add_user_prompt(inject_msg, [])
                self.logger_for_agent_logs.info(
                    "Injected cron task: %s", cron_name,
                )
                injected = True
                continue

            subagent_id = completion.get("subagent_id", "?")
            label = completion.get("subagent_label", "")
            status = completion.get("status", "completed")
            result = completion.get("result", "")
            error = completion.get("error")

            label_str = f" ({label})" if label else ""

            if status == "completed":
                inject_msg = (
                    f"[Sub-agent{label_str} {subagent_id[:8]} completed]\n\n"
                    f"{result}"
                )
            else:
                inject_msg = (
                    f"[Sub-agent{label_str} {subagent_id[:8]} failed]\n\n"
                    f"Error: {error or 'Unknown error'}"
                )

            # Inject as synthetic user message (OpenClaw auto-announce pattern)
            self.history.add_user_prompt(inject_msg, [])
            self.logger_for_agent_logs.info(
                "Injected sub-agent completion: id=%s status=%s (%d chars)",
                subagent_id[:8], status, len(result) if result else 0,
            )

            # Emit event to frontend
            self.message_queue.put_nowait(
                RealtimeEvent(
                    type=EventType.SUBAGENT_COMPLETED,
                    content=completion,
                )
            )
            injected = True

        return injected

    def _has_active_subagents(self) -> bool:
        """Check if there are any running sub-agents for this session."""
        try:
            from src.ii_agent.agents.subagent import SubagentRegistry
            registry = SubagentRegistry.get_instance()
            session_id_str = str(self.session_id) if self.session_id else ""
            return registry.get_active_count(session_id_str) > 0
        except Exception:
            return False

    def _wait_for_subagent_completions(self, timeout: float = 120.0) -> bool:
        """Block until at least one sub-agent completion arrives or timeout.

        OpenClaw equivalent: the parent session polls for child completion
        events when it has no other work to do.

        Returns True if a completion arrived, False on timeout.
        """
        try:
            completion = self._pending_injections.get(timeout=timeout)
            # Put it back — _drain_pending_injections will process it
            self._pending_injections.put(completion)
            return True
        except thread_queue.Empty:
            return False

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        instruction = tool_input["instruction"]
        files = tool_input["files"]

        user_input_delimiter = "-" * 45 + " USER INPUT " + "-" * 45 + "\n" + instruction
        self.logger_for_agent_logs.info(f"\n{user_input_delimiter}\n")

        # Add instruction to dialog before getting model response
        image_blocks = []
        if files:
            # First, list all attached files
            instruction = f"""{instruction}\n\nAttached files:\n"""
            for file in files:
                relative_path = self.workspace_manager.relative_path(file)
                instruction += f" - {relative_path}\n"
                self.logger_for_agent_logs.info(f"Attached file: {relative_path}")

            # Then process images for image blocks
            for file in files:
                ext = file.split(".")[-1]
                if ext == "jpg":
                    ext = "jpeg"
                if ext in ["png", "gif", "jpeg", "webp"]:
                    base64_image = encode_image(
                        str(self.workspace_manager.workspace_path(file))
                    )
                    image_blocks.append(
                        {
                            "source": {
                                "type": "base64",
                                "media_type": f"image/{ext}",
                                "data": base64_image,
                            }
                        }
                    )

        self.history.add_user_prompt(instruction, image_blocks)
        self.interrupted = False
        self._loop_detector.reset()

        remaining_turns = self.max_turns
        while remaining_turns > 0:
            self.history.truncate()
            remaining_turns -= 1

            delimiter = "-" * 45 + " NEW TURN " + "-" * 45
            self.logger_for_agent_logs.info(f"\n{delimiter}\n")

            # ── Drain async sub-agent completions (OpenClaw auto-announce) ──
            # If any child agents completed since last turn, inject their
            # results as synthetic user messages so the LLM sees them.
            if self._drain_pending_injections():
                # Grant extra turns for processing completions
                remaining_turns = max(remaining_turns, 3)
                self.logger_for_agent_logs.info(
                    "Sub-agent completions injected, continuing turn loop"
                )

            # Get tool parameters for available tools
            all_tool_params = self._validate_tool_parameters()

            if self.interrupted:
                # Handle interruption during model generation or other operations
                self.add_fake_assistant_turn(AGENT_INTERRUPT_FAKE_MODEL_RSP)
                return ToolImplOutput(
                    tool_output=AGENT_INTERRUPT_MESSAGE,
                    tool_result_message=AGENT_INTERRUPT_MESSAGE,
                )

            self.logger_for_agent_logs.info(
                f"(Current token count: {self.history.count_tokens()})\n"
            )

            # OpenClaw extraSystemPrompt pattern: prepend transient hint
            effective_system_prompt = self.system_prompt
            if getattr(self, '_extra_system_hint', None):
                effective_system_prompt = self._extra_system_hint + "\n\n" + self.system_prompt
                self._extra_system_hint = None  # one-turn only

            model_response, response_metadata = self.client.generate(
                messages=self.history.get_messages_for_llm(),
                max_tokens=self.max_output_tokens,
                tools=all_tool_params,
                system_prompt=effective_system_prompt,
            )

            # Emit R1 thinking content to the frontend popup if present
            # DeepSeek-R1 models wrap reasoning in <think>...</think> tags
            # which chutes_openai.py extracts into response_metadata['thinking_content']
            if isinstance(response_metadata, dict):
                thinking_content = response_metadata.get("thinking_content")
                if thinking_content:
                    self.logger_for_agent_logs.info(
                        f"Emitting R1 thinking content ({len(thinking_content)} chars)"
                    )
                    self.message_queue.put_nowait(
                        RealtimeEvent(
                            type=EventType.AGENT_THINKING,
                            content={"text": thinking_content},
                        )
                    )

            if len(model_response) == 0:
                model_response = [TextResult(text=COMPLETE_MESSAGE)]

            # Add the raw response to the canonical history
            self.history.add_assistant_turn(model_response)

            # ── Reply-back: push assistant response to waiting senders ──
            # If any inter-agent messages had expects_reply=True, push the
            # LLM's latest response back to the sender's reply queue.
            if self._reply_queues:
                reply_text = self.history.get_last_assistant_text_response()
                if reply_text:
                    for rq, sender_sid in self._reply_queues:
                        try:
                            rq.put_nowait(reply_text)
                            self.logger_for_agent_logs.info(
                                "Pushed reply (%d chars) to sender %s",
                                len(reply_text), sender_sid[:8],
                            )
                        except Exception as e:
                            self.logger_for_agent_logs.warning(
                                "Failed to push reply to sender %s: %s",
                                sender_sid[:8], e,
                            )
                # Record last_reply_at for session persistence (headless reuse)
                if self.session_id is not None:
                    try:
                        from src.ii_agent.agents.session_registry import record_last_reply
                        record_last_reply(self.session_id)
                    except Exception:
                        pass  # Non-critical — don't break reply flow
                self._reply_queues.clear()

            # Handle tool calls
            pending_tool_calls = self.history.get_pending_tool_calls()

            if len(pending_tool_calls) == 0:
                # No tools were called — but check if sub-agents are still running.
                # OpenClaw pattern: don't exit the loop while children are active;
                # wait for their completions and let the LLM synthesize results.
                if self._has_active_subagents():
                    self.logger_for_agent_logs.info(
                        "[no tools called, but sub-agents still running — waiting for completions]"
                    )
                    # Emit a "waiting" status to the frontend
                    self.message_queue.put_nowait(
                        RealtimeEvent(
                            type=EventType.PROCESSING,
                            content={"message": "Waiting for sub-agents to complete..."},
                        )
                    )
                    # Block until a completion arrives (up to 2 min per child)
                    if self._wait_for_subagent_completions(timeout=120.0):
                        # Completion arrived — grant turns and re-enter loop
                        remaining_turns = max(remaining_turns + 1, 3)
                        continue
                    else:
                        self.logger_for_agent_logs.warning(
                            "Timeout waiting for sub-agent completions"
                        )
                        # Fall through to normal exit

                # Normal exit: no tool calls, no active children
                self.logger_for_agent_logs.info("[no tools were called]")
                response_text = self.history.get_last_assistant_text_response()
                self.logger_for_agent_logs.info(f"Sending final response: {response_text[:100]}...")
                self.message_queue.put_nowait(
                    RealtimeEvent(
                        type=EventType.AGENT_RESPONSE,
                        content={"text": response_text or "Task Completed"},  # Send actual response
                    )
                )
                return ToolImplOutput(
                    tool_output=response_text,
                    tool_result_message="Task completed",
                )

            if len(pending_tool_calls) > 1:
                raise ValueError("Only one tool call per turn is supported")

            assert len(pending_tool_calls) == 1

            tool_call = pending_tool_calls[0]

            # self.message_queue.put_nowait(
            #     RealtimeEvent(
            #         type=EventType.TOOL_CALL,
            #         content={
            #             "tool_call_id": tool_call.tool_call_id,
            #             "tool_name": tool_call.tool_name,
            #             "tool_input": tool_call.tool_input,
            #         },
            #     )
            # )

            text_results = [
                item for item in model_response if isinstance(item, TextResult)
            ]
            if len(text_results) > 0:
                text_result = text_results[0]
                self.logger_for_agent_logs.info(
                    f"Top-level agent planning next step: {text_result.text}\n",
                )
                # Add this to emit thinking event
                if text_result.text and text_result.text.strip():
                    self.message_queue.put_nowait(
                        RealtimeEvent(
                            type=EventType.AGENT_THINKING,
                            content={"text": text_result.text},
                        )
                    )
            # Handle tool calls
            if tool_call.tool_name == "sequential_thinking":
                # For sequential thinking, emit the thought content
                thought = tool_call.tool_input.get("thought", "")
                if thought:
                    self.message_queue.put_nowait(
                        RealtimeEvent(
                            type=EventType.AGENT_THINKING,
                            content={"text": thought},
                        )
                    )
            else:
                # For other tools, emit normal tool call
                self.message_queue.put_nowait(
                    RealtimeEvent(
                        type=EventType.TOOL_CALL,
                        content={
                            "tool_call_id": tool_call.tool_call_id,
                            "tool_name": tool_call.tool_name,
                            "tool_input": tool_call.tool_input,
                        },
                    )
                )
            # Handle tool call by the agent
            if self.interrupted:
                # Handle interruption during tool execution
                self.add_tool_call_result(tool_call, TOOL_RESULT_INTERRUPT_MESSAGE)
                self.add_fake_assistant_turn(TOOL_CALL_INTERRUPT_FAKE_MODEL_RSP)
                return ToolImplOutput(
                    tool_output=TOOL_RESULT_INTERRUPT_MESSAGE,
                    tool_result_message=TOOL_RESULT_INTERRUPT_MESSAGE,
                )
            # Special handling: prepare_report needs the full conversation
            # history to scan for reportable items. Pass self.history explicitly
            # so PrepareReportTool.run_impl receives message_history correctly.
            if tool_call.tool_name == "prepare_report":
                try:
                    llm_tool = self.tool_manager.get_tool("prepare_report")
                    tool_result = llm_tool.run(tool_call.tool_input, self.history)
                except ValueError:
                    # prepare_report tool not registered — degrade gracefully
                    tool_result = (
                        "ERROR: Tool 'prepare_report' is not available in this session. "
                        "Please use 'return_control_to_user' or 'message' instead."
                    )
            else:
                # run_tool() now handles unknown tools gracefully — returns
                # a synthetic error string instead of raising ValueError
                tool_result = self.tool_manager.run_tool(tool_call, self.history)

            # ── Loop detection: record call + result, check patterns ──
            self._loop_detector.record_call(tool_call.tool_name, tool_call.tool_input)
            if isinstance(tool_result, str):
                self._loop_detector.record_result(tool_result)
            else:
                self._loop_detector.record_result(str(tool_result)[:5000])

            loop_result = self._loop_detector.check()
            if loop_result.detected:
                self.logger_for_agent_logs.warning(
                    "Loop detected (%s): %s", loop_result.detector, loop_result.message
                )
                # Inject warning as part of the tool result
                warning_prefix = (
                    f"\n\n⚠️ LOOP DETECTED ({loop_result.detector}): "
                    f"{loop_result.message}\n"
                    f"You MUST try a different approach. Do NOT repeat the same action.\n\n"
                )
                if isinstance(tool_result, str):
                    tool_result = warning_prefix + tool_result

                # After 3 consecutive warnings, force-stop
                if self._loop_detector.consecutive_warnings >= 3:
                    self.logger_for_agent_logs.error(
                        "Loop detector: 3 consecutive warnings — aborting agent"
                    )
                    self.add_tool_call_result(tool_call, tool_result)
                    abort_msg = (
                        "Agent stopped: persistent loop detected after 3 warnings. "
                        f"Pattern: {loop_result.detector} on tool '{loop_result.tool_name}'. "
                        "Please rephrase your request or provide additional guidance."
                    )
                    self.message_queue.put_nowait(
                        RealtimeEvent(
                            type=EventType.AGENT_RESPONSE,
                            content={"text": abort_msg},
                        )
                    )
                    return ToolImplOutput(
                        tool_output=abort_msg,
                        tool_result_message="Loop detected — agent stopped",
                    )

            self.add_tool_call_result(tool_call, tool_result)
            if self.tool_manager.should_stop():
                # The model called return_control_to_user or complete.
                # get_final_answer() returns:
                #   - For ReturnControlToUserTool: the formatted 'message' from tool input
                #   - For CompleteTool: the 'answer' from tool input
                #   - Fallback: "Task completed"
                final_answer = self.tool_manager.get_final_answer()
                
                # Check if the tool call already carried a message that ws_server
                # would have sent as AGENT_RESPONSE (to avoid double-sending).
                # ws_server handles return_control_to_user tool_input.message directly.
                tool_had_message = (
                    tool_call.tool_name == "return_control_to_user"
                    and tool_call.tool_input.get("message", "").strip()
                )
                
                if tool_had_message:
                    # ws_server.process_agent_messages already sent this as AGENT_RESPONSE
                    # from the TOOL_CALL event, so just log and don't double-send
                    response_to_send = final_answer
                    self.logger_for_agent_logs.info(
                        f"Tool carried message ({len(response_to_send)} chars), "
                        f"ws_server will handle AGENT_RESPONSE"
                    )
                else:
                    # Model sent empty message or used CompleteTool — we need to
                    # emit the response ourselves
                    if final_answer and final_answer.strip() and final_answer != "Task completed":
                        response_to_send = final_answer
                    else:
                        last_text = self.history.get_last_assistant_text_response()
                        if last_text and last_text.strip() and last_text != COMPLETE_MESSAGE:
                            response_to_send = last_text
                        else:
                            # Last resort: extract the last substantive tool result
                            last_tool_output = None
                            try:
                                msgs = self.history.get_messages_for_llm()
                                for msg_group in reversed(msgs):
                                    for msg in reversed(msg_group):
                                        if hasattr(msg, 'tool_output') and msg.tool_output:
                                            output_str = str(msg.tool_output)
                                            if len(output_str) > 50:
                                                last_tool_output = output_str
                                                break
                                    if last_tool_output:
                                        break
                            except Exception as e:
                                self.logger_for_agent_logs.warning(f"Could not extract last tool output: {e}")
                            
                            response_to_send = last_tool_output or final_answer or "Task completed"
                    
                    self.logger_for_agent_logs.info(f"Sending final response before stop: {response_to_send[:200]}...")
                    self.message_queue.put_nowait(
                        RealtimeEvent(
                            type=EventType.AGENT_RESPONSE,
                            content={"text": response_to_send},
                        )
                    )
                
                # Add a fake model response, so the next turn is the user's
                # turn in case they want to resume
                self.add_fake_assistant_turn(final_answer)
                return ToolImplOutput(
                    tool_output=final_answer,
                    tool_result_message="Task completed",
                )

        agent_answer = "Agent did not complete after max turns"
        self.message_queue.put_nowait(
            RealtimeEvent(type=EventType.AGENT_RESPONSE, content={"text": agent_answer})
        )
        return ToolImplOutput(
            tool_output=agent_answer, tool_result_message=agent_answer
        )

    def get_tool_start_message(self, tool_input: dict[str, Any]) -> str:
        return f"Agent started with instruction: {tool_input['instruction']}"

    def run_agent(
        self,
        instruction: str,
        files: list[str] | None = None,
        resume: bool = False,
        orientation_instruction: str | None = None,
    ) -> str:
        """Start a new agent run.

        Args:
            instruction: The instruction to the agent.
            resume: Whether to resume the agent from the previous state,
                continuing the dialog.
            orientation_instruction: Optional orientation instruction

        Returns:
            A tuple of (result, message).
        """
        self.tool_manager.reset()
        if not resume:
            self.history.clear()
            self.interrupted = False

        tool_input = {
            "instruction": instruction,
            "files": files,
        }
        if orientation_instruction:
            tool_input["orientation_instruction"] = orientation_instruction
        return self.run(tool_input, self.history)
        # # Add this to ensure final response is emitted
        # if result and not self.interrupted:
        #     self.message_queue.put_nowait(
        #         RealtimeEvent(
        #             type=EventType.AGENT_RESPONSE,
        #             content={"text": result},
        #         )
        #     )
        
        # return result
    
    def clear(self):
        """Clear the dialog and reset interruption state.
        Note: This does NOT clear the file manager, preserving file context.
        """
        self.history.clear()
        self.interrupted = False

    def cancel(self):
        """Cancel the agent execution."""
        self.interrupted = True
        self.logger_for_agent_logs.info("Agent cancellation requested")

    def add_tool_call_result(self, tool_call: ToolCallParameters, tool_result: str):
        """Add a tool call result to the history and send it to the message queue."""
        self.history.add_tool_call_result(tool_call, tool_result)

            # Skip emitting tool result for sequential thinking (already shown as thinking)
        if tool_call.tool_name == "sequential_thinking":
            return
        
        self.message_queue.put_nowait(
            RealtimeEvent(
                type=EventType.TOOL_RESULT,
                content={
                    "tool_call_id": tool_call.tool_call_id,
                    "tool_name": tool_call.tool_name,
                    "result": tool_result,
                },
            )
        )

    def add_fake_assistant_turn(self, text: str):
        """Add a fake assistant turn to the history so the next turn is the user's.

        NOTE: This does NOT emit an AGENT_RESPONSE event because the response
        has already been sent earlier (either by process_agent_messages
        intercepting the tool call, or by the explicit emission in the
        should_stop branch). Emitting here would cause duplicate messages.
        """
        self.history.add_assistant_turn([TextResult(text=text)])