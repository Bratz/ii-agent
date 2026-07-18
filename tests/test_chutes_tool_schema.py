"""Tests for ChutesOpenAIClient tool-schema normalisation.

Verifies:
  1. _normalise_tool_schema strips unsupported JSON-Schema keywords
  2. Ensures top-level type:"object" is always present
  3. Recursively cleans nested property schemas
  4. Handles edge cases: str input_schema, empty schemas
  5. Native tool payload is correctly structured
  6. DeepSeek V3 is NOT in native_tool_models (uses JSON workaround)
"""

import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# ── Bootstrap: stub heavy transitive deps ─────────────────────────
_ROOT = Path(__file__).resolve().parents[1]
_SRC = str(_ROOT / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

# Stub modules that chutes_openai.py imports transitively
for _mod in (
    "src",
    "src.ii_agent",
    "src.ii_agent.llm",
    "src.ii_agent.llm.base",
    "src.ii_agent.utils",
    "src.ii_agent.utils.constants",
    "src.ii_agent.config",
    "src.ii_agent.config.environment",
    "openai",
    "anthropic",
):
    if _mod not in sys.modules:
        m = types.ModuleType(_mod)
        if not _mod.endswith(("openai", "anthropic")):
            m.__path__ = []
        sys.modules[_mod] = m

# Provide required symbols from stubs
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from abc import ABC, abstractmethod


# ── Minimal LLM base stubs ──────────────────────────────────────
class LLMClient(ABC):
    @abstractmethod
    def generate(self, **kwargs):
        pass


@dataclass
class ToolParam:
    name: str
    description: str
    input_schema: dict


@dataclass
class TextResult:
    text: str = ""


@dataclass
class ToolCall:
    tool_call_id: str = ""
    tool_name: str = ""
    tool_input: dict = field(default_factory=dict)


@dataclass
class AssistantContentBlock:
    text: str = ""


@dataclass
class TextPrompt:
    text: str = ""


@dataclass
class ToolFormattedResult:
    tool_call_id: str = ""
    tool_name: str = ""
    tool_output: str = ""


@dataclass
class ImageBlock:
    image_data: str = ""


class LLMMessages:
    pass


# Inject into stub modules
_base_mod = sys.modules["src.ii_agent.llm.base"]
_base_mod.LLMClient = LLMClient
_base_mod.AssistantContentBlock = AssistantContentBlock
_base_mod.ToolParam = ToolParam
_base_mod.TextPrompt = TextPrompt
_base_mod.ToolCall = ToolCall
_base_mod.TextResult = TextResult
_base_mod.LLMMessages = LLMMessages
_base_mod.ToolFormattedResult = ToolFormattedResult
_base_mod.ImageBlock = ImageBlock
_base_mod.recursively_remove_invoke_tag = lambda x: x

_const_mod = sys.modules["src.ii_agent.utils.constants"]
_const_mod.SONNET_4 = "claude-sonnet-4-5"

_env_mod = sys.modules["src.ii_agent.config.environment"]
_env_mod.env_config = MagicMock()
_env_mod.env_config.chutes_api_key = "test-key"

# Stub openai module
_openai_mod = sys.modules["openai"]
_openai_mod.OpenAI = MagicMock
_openai_mod.APIConnectionError = type("APIConnectionError", (Exception,), {})
_openai_mod.InternalServerError = type("InternalServerError", (Exception,), {})
_openai_mod.RateLimitError = type("RateLimitError", (Exception,), {})
_openai_mod.BadRequestError = type("BadRequestError", (Exception,), {})

# NOW import ChutesOpenAIClient
import importlib.util

spec = importlib.util.spec_from_file_location(
    "src.ii_agent.llm.chutes_openai",
    _ROOT / "src" / "ii_agent" / "llm" / "chutes_openai.py",
)
mod = importlib.util.module_from_spec(spec)
sys.modules["src.ii_agent.llm.chutes_openai"] = mod
spec.loader.exec_module(mod)

ChutesOpenAIClient = mod.ChutesOpenAIClient


# ── Helper: create a client without real API keys ──────────────
def _make_client(**kwargs):
    with patch.object(mod, "OpenAI", return_value=MagicMock()):
        client = ChutesOpenAIClient(
            model_name=kwargs.get("model_name", "Qwen/Qwen3-235B-A22B-Thinking-2507"),
            use_native_tool_calling=kwargs.get("use_native_tool_calling", True),
            test_mode=True,
        )
    return client


# ── Tests ─────────────────────────────────────────────────────────


class TestSchemaNormalisation:
    """Verify _normalise_tool_schema cleans schemas correctly."""

    def test_strips_unsupported_keywords(self):
        client = _make_client()
        schema = {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 100}
            },
            "$schema": "http://json-schema.org/draft-07/schema#",
            "patternProperties": {"^x-": {"type": "string"}},
        }
        result = client._normalise_tool_schema(schema)
        assert "$schema" not in result
        assert "patternProperties" not in result
        # Property-level minLength/maxLength also stripped
        assert "minLength" not in result["properties"]["query"]
        assert "maxLength" not in result["properties"]["query"]
        # Core fields preserved
        assert result["type"] == "object"
        assert result["properties"]["query"]["type"] == "string"

    def test_ensures_top_level_type_object(self):
        client = _make_client()
        schema = {"properties": {"name": {"type": "string"}}}
        result = client._normalise_tool_schema(schema)
        assert result["type"] == "object"

    def test_ensures_properties_key_exists(self):
        client = _make_client()
        schema = {"type": "object"}
        result = client._normalise_tool_schema(schema)
        assert "properties" in result
        assert result["properties"] == {}

    def test_handles_empty_dict(self):
        client = _make_client()
        result = client._normalise_tool_schema({})
        assert result == {"type": "object", "properties": {}}

    def test_handles_non_dict(self):
        client = _make_client()
        result = client._normalise_tool_schema("not a dict")
        assert result == {"type": "object", "properties": {}}

    def test_recursive_property_cleaning(self):
        client = _make_client()
        schema = {
            "type": "object",
            "properties": {
                "config": {
                    "type": "object",
                    "properties": {
                        "timeout": {
                            "type": "integer",
                            "minimum": 0,
                            "maximum": 300,
                        }
                    },
                }
            },
        }
        result = client._normalise_tool_schema(schema)
        timeout = result["properties"]["config"]["properties"]["timeout"]
        assert "minimum" not in timeout
        assert "maximum" not in timeout
        assert timeout["type"] == "integer"

    def test_additionalProperties_dict_stripped(self):
        client = _make_client()
        schema = {
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "additionalProperties": {"type": "string"},
        }
        result = client._normalise_tool_schema(schema)
        assert "additionalProperties" not in result

    def test_additionalProperties_bool_kept(self):
        client = _make_client()
        schema = {
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "additionalProperties": False,
        }
        result = client._normalise_tool_schema(schema)
        assert result["additionalProperties"] is False

    def test_flattens_single_anyOf(self):
        client = _make_client()
        schema = {
            "anyOf": [
                {
                    "type": "object",
                    "properties": {"name": {"type": "string"}},
                }
            ]
        }
        result = client._normalise_tool_schema(schema)
        assert result["type"] == "object"
        assert "name" in result["properties"]
        assert "anyOf" not in result

    def test_items_recursively_cleaned(self):
        client = _make_client()
        schema = {
            "type": "object",
            "properties": {
                "tags": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "minLength": 1,
                        "pattern": "^[a-z]+$",
                    },
                }
            },
        }
        result = client._normalise_tool_schema(schema)
        items = result["properties"]["tags"]["items"]
        assert "minLength" not in items
        assert "pattern" not in items
        assert items["type"] == "string"

    def test_required_field_preserved(self):
        client = _make_client()
        schema = {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        }
        result = client._normalise_tool_schema(schema)
        assert result["required"] == ["query"]

    def test_description_preserved(self):
        client = _make_client()
        schema = {
            "type": "object",
            "properties": {
                "q": {"type": "string", "description": "Search query"}
            },
        }
        result = client._normalise_tool_schema(schema)
        assert result["properties"]["q"]["description"] == "Search query"


class TestDeepSeekNotInNativeModels:
    """Verify DeepSeek V3 is excluded from native_tool_models."""

    def test_deepseek_v3_not_native(self):
        """agent_builder should NOT list DeepSeek V3 in native_tool_models."""
        # Read agent_builder.py and check the native_tool_models list
        builder_path = _ROOT / "src" / "ii_agent" / "agents" / "agent_builder.py"
        content = builder_path.read_text(encoding="utf-8")

        # Find the native_tool_models list
        import re

        match = re.search(
            r"native_tool_models\s*=\s*\[(.*?)\]", content, re.DOTALL
        )
        assert match, "native_tool_models list not found in agent_builder.py"

        models_block = match.group(1)
        # DeepSeek models should NOT be in the list
        assert "DeepSeek-V3-0324" not in models_block, (
            "DeepSeek-V3-0324 should NOT be in native_tool_models"
        )
        assert "DeepSeek-R1-0528" not in models_block, (
            "DeepSeek-R1-0528 should NOT be in native_tool_models"
        )
        assert "DeepSeek-V3-0324-TEE" not in models_block, (
            "DeepSeek-V3-0324-TEE should NOT be in native_tool_models"
        )

        # Qwen models SHOULD be in the list
        assert "Qwen3-235B-A22B-Thinking-2507" in models_block
        assert "Qwen3-72B-Instruct" in models_block


class TestNativeToolPayloadStructure:
    """Verify native tool calling builds correct payload structure."""

    def test_tool_payload_has_correct_structure(self):
        """Each tool should have type/function/name/description/parameters."""
        client = _make_client()

        tool = ToolParam(
            name="web_search",
            description="Search the web",
            input_schema={
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        )

        schema = client._normalise_tool_schema(tool.input_schema)
        openai_tool = {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": schema,
            },
        }

        assert openai_tool["type"] == "function"
        assert openai_tool["function"]["name"] == "web_search"
        assert isinstance(openai_tool["function"]["parameters"], dict)
        assert openai_tool["function"]["parameters"]["type"] == "object"
        assert "query" in openai_tool["function"]["parameters"]["properties"]

    def test_parameters_is_always_dict_not_string(self):
        """Parameters field must be a dict (JSON Schema), never a string."""
        client = _make_client()

        # Simulate a tool with string schema (edge case)
        str_schema = '{"type": "object", "properties": {}}'
        result = client._normalise_tool_schema(str_schema)
        # Should not crash, returns default
        assert isinstance(result, dict)
        assert result["type"] == "object"
