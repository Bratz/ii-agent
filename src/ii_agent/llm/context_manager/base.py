import json
import logging
from abc import ABC, abstractmethod
from typing import final
from src.ii_agent.llm.base import (
    GeneralContentBlock,
    TextPrompt,
    TextResult,
    ToolCall,
    ToolFormattedResult,
    ImageBlock,
)
from src.ii_agent.llm.token_counter import TokenCounter
from src.ii_agent.llm.base import (
    AnthropicRedactedThinkingBlock,
    AnthropicThinkingBlock,
)
from src.ii_agent.utils.constants import TOKEN_BUDGET


class ContextManager(ABC):
    """Abstract base class for context management strategies."""

    def __init__(
        self,
        token_counter: TokenCounter,
        logger: logging.Logger,
        token_budget: int = TOKEN_BUDGET,
    ):
        self.token_counter = token_counter
        self.logger = logger
        self._token_budget = token_budget

    @property
    def token_budget(self) -> int:
        """Return the token budget."""
        return self._token_budget

    def count_tokens(self, message_lists: list[list[GeneralContentBlock]]) -> int:
        """Counts tokens, ignoring thinking blocks except in the very last message."""
        total_tokens = 0
        num_turns = len(message_lists)
        for i, message_list in enumerate(message_lists):
            is_last_turn = i == num_turns - 1
            for message in message_list:
                if isinstance(message, (TextPrompt, TextResult)):
                    total_tokens += self.token_counter.count_tokens(message.text)
                elif isinstance(message, ToolFormattedResult):
                    if isinstance(message.tool_output, list):
                        # Browser tool result — may contain image and text items.
                        # Count each item individually so image data is estimated correctly.
                        for item in message.tool_output:
                            if not isinstance(item, dict):
                                continue
                            if item.get("type") == "text":
                                total_tokens += self.token_counter.count_tokens(item.get("text", ""))
                            elif item.get("type") == "image":
                                data = item.get("source", {}).get("data", "")
                                total_tokens += len(data) // 3 if data else 1000
                    else:
                        total_tokens += self.token_counter.count_tokens(str(message.tool_output))
                elif isinstance(message, ToolCall):
                    # Basic counting of input JSON
                    try:
                        input_str = json.dumps(message.tool_input)
                        total_tokens += self.token_counter.count_tokens(input_str)
                    except TypeError:
                        self.logger.warning(
                            f"Could not serialize tool input for token counting: {message.tool_input}"
                        )
                        total_tokens += 100  # Add arbitrary penalty
                elif isinstance(message, ImageBlock):
                    # Estimate tokens from actual base64 data length.
                    # Chutes/OpenAI-compatible APIs tokenize the raw base64 string,
                    # not vision tiles, so len(data)/3 is a close approximation.
                    data = message.source.get("data", "") if isinstance(message.source, dict) else ""
                    total_tokens += len(data) // 3 if data else 1000
                elif isinstance(message, AnthropicRedactedThinkingBlock):
                    pass  # Always 0 tokens
                elif isinstance(message, AnthropicThinkingBlock):
                    # Only count thinking if it's in the very last message list
                    if is_last_turn:
                        total_tokens += self.token_counter.count_tokens(
                            message.thinking
                        )
                else:
                    self.logger.warning(
                        f"Unhandled message type for token counting: {type(message)}"
                    )
        return total_tokens

    def should_truncate(self, message_lists: list[list[GeneralContentBlock]]) -> bool:
        """Check if truncation is needed based on the number of message lists."""
        return self.count_tokens(message_lists) > self._token_budget

    def _strip_old_screenshots(
        self, message_lists: list[list[GeneralContentBlock]]
    ) -> list[list[GeneralContentBlock]]:
        """Remove image data from all but the most recent browser tool result.

        Screenshots in old turns serve no purpose — the LLM only needs the current
        page state. Stripping them prevents context overflow on multi-step browser tasks.
        """
        # Find the last turn that contains an image (in ToolFormattedResult or ImageBlock)
        last_image_idx = -1
        for i, message_list in enumerate(message_lists):
            for message in message_list:
                if isinstance(message, ImageBlock):
                    last_image_idx = i
                elif isinstance(message, ToolFormattedResult) and isinstance(message.tool_output, list):
                    if any(
                        isinstance(item, dict) and item.get("type") == "image"
                        for item in message.tool_output
                    ):
                        last_image_idx = i

        # Nothing to strip, or only one image turn exists
        if last_image_idx <= 0:
            return message_lists

        result = []
        stripped_count = 0
        for i, message_list in enumerate(message_lists):
            if i == last_image_idx:
                result.append(message_list)  # Keep most recent screenshot intact
                continue
            stripped_list = []
            for message in message_list:
                if isinstance(message, ImageBlock):
                    stripped_count += 1
                    continue  # Drop old standalone ImageBlocks entirely
                if isinstance(message, ToolFormattedResult) and isinstance(message.tool_output, list):
                    new_output = [
                        item for item in message.tool_output
                        if not (isinstance(item, dict) and item.get("type") == "image")
                    ]
                    if len(new_output) < len(message.tool_output):
                        stripped_count += 1
                        stripped_list.append(ToolFormattedResult(
                            tool_call_id=message.tool_call_id,
                            tool_name=message.tool_name,
                            tool_output=new_output,
                        ))
                        continue
                stripped_list.append(message)
            result.append(stripped_list)

        if stripped_count:
            self.logger.info(f"Stripped screenshots from {stripped_count} old tool result(s)")
        return result

    @final
    def apply_truncation_if_needed(
        self, message_lists: list[list[GeneralContentBlock]]
    ) -> list[list[GeneralContentBlock]]:
        # Always strip old screenshots first — they are the primary source of
        # context overflow and are not needed once the LLM has moved to a new page state.
        message_lists = self._strip_old_screenshots(message_lists)

        if not self.should_truncate(message_lists):
            return message_lists

        current_tokens = self.count_tokens(message_lists)
        self.logger.warning(
            f"Token count {current_tokens}."
        )
        truncated_message_lists = self.apply_truncation(message_lists)
        new_token_count = self.count_tokens(truncated_message_lists)
        tokens_saved = current_tokens - new_token_count
        self.logger.info(
            f"Truncation saved ~{tokens_saved} tokens. New count: {new_token_count}"
        )
        return truncated_message_lists

    @abstractmethod
    def apply_truncation(
        self, message_lists: list[list[GeneralContentBlock]]
    ) -> list[list[GeneralContentBlock]]:
        """Apply truncation to message lists if needed."""
        pass
