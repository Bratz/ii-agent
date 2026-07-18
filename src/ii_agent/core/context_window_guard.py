"""Context Window Guard — OpenClaw parity.

Resolves the effective token budget for an agent turn based on:
1. Model's known context window (from metadata)
2. Agent-level cap (from PgAgent config)
3. Default fallback (200K tokens)

Then validates against safety thresholds.

Ported from OpenClaw's ``agents/context-window-guard.ts``.

Usage::

    info = resolve_context_window(
        model_name="claude-sonnet-4@20250514",
        agent_context_tokens=150_000,  # Optional per-agent cap
    )
    # info.tokens = 150_000  (capped by agent config)
    # info.source = "agent_config"

    # Pass to context manager
    context_manager = LLMSummarizingContextManager(
        client=client,
        token_counter=counter,
        logger=logger,
        token_budget=info.tokens,
    )
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

# ── Defaults (matching OpenClaw) ─────────────────────────────────────

DEFAULT_CONTEXT_TOKENS = 200_000
CONTEXT_WINDOW_HARD_MIN_TOKENS = 16_000
CONTEXT_WINDOW_WARN_BELOW_TOKENS = 32_000

# ── Known model context windows ──────────────────────────────────────
# Maps model name prefixes → context window sizes.
# Kept simple — covers the models ii-agent actually uses.
# This replaces OpenClaw's pi-ai model metadata lookup.

_MODEL_CONTEXT_WINDOWS = {
    # Anthropic
    "claude-opus-4": 200_000,
    "claude-sonnet-4": 200_000,
    "claude-haiku-4": 200_000,
    "claude-3-5-sonnet": 200_000,
    "claude-3-5-haiku": 200_000,
    "claude-3-opus": 200_000,
    "claude-3-sonnet": 200_000,
    "claude-3-haiku": 200_000,
    # OpenAI
    "gpt-4o": 128_000,
    "gpt-4-turbo": 128_000,
    "gpt-4": 8_192,
    "gpt-3.5-turbo": 16_385,
    "o1": 200_000,
    "o1-mini": 128_000,
    "o3": 200_000,
    "o3-mini": 128_000,
    # Google
    "gemini-2.5": 1_000_000,
    "gemini-2.0": 1_000_000,
    "gemini-1.5-pro": 2_000_000,
    "gemini-1.5-flash": 1_000_000,
    # Ollama / local models
    "llama": 8_192,
    "mistral": 32_768,
    "qwen": 32_768,
    "deepseek": 64_000,
    "phi": 16_384,
    "codellama": 16_384,
    # Chutes (DeepSeek, Qwen hosted)
    "deepseek-ai/DeepSeek": 64_000,
    "Qwen/Qwen3": 32_768,
}


@dataclass
class ContextWindowInfo:
    """Resolved context window information for an agent turn."""
    tokens: int
    source: str  # "model", "agent_config", "default"
    model_name: str = ""
    model_context_window: Optional[int] = None
    agent_cap: Optional[int] = None
    warning: Optional[str] = None


def _lookup_model_context_window(model_name: str) -> Optional[int]:
    """Look up context window size from known model metadata.

    Uses prefix matching — ``"claude-sonnet-4@20250514"`` matches ``"claude-sonnet-4"``.
    """
    if not model_name:
        return None
    name_lower = model_name.lower()
    # Exact match first
    if name_lower in _MODEL_CONTEXT_WINDOWS:
        return _MODEL_CONTEXT_WINDOWS[name_lower]
    # Prefix match (handles version suffixes like @20250514)
    for prefix, window in sorted(_MODEL_CONTEXT_WINDOWS.items(), key=lambda x: -len(x[0])):
        if name_lower.startswith(prefix.lower()):
            return window
    return None


def resolve_context_window(
    model_name: str = "",
    agent_context_tokens: Optional[int] = None,
    default_tokens: int = DEFAULT_CONTEXT_TOKENS,
) -> ContextWindowInfo:
    """Resolve the effective token budget for an agent turn.

    Resolution priority (matching OpenClaw):
    1. Model's known context window (from metadata)
    2. Agent-level cap (if set and smaller)
    3. Default fallback (200K)

    Safety guards:
    - Hard minimum: 16K tokens (blocks execution below this)
    - Warn threshold: 32K tokens

    Parameters
    ----------
    model_name
        LLM model identifier (e.g. ``"claude-sonnet-4@20250514"``).
    agent_context_tokens
        Optional per-agent context window cap from ``PgAgent`` config.
    default_tokens
        Fallback if no model metadata or agent cap is found.
    """
    # Step 1: Look up model context window
    model_window = _lookup_model_context_window(model_name)

    # Step 2: Determine effective tokens
    if model_window:
        tokens = model_window
        source = "model"
    else:
        tokens = default_tokens
        source = "default"

    # Step 3: Apply agent-level cap (if set and smaller)
    if agent_context_tokens and agent_context_tokens > 0:
        if agent_context_tokens < tokens:
            tokens = agent_context_tokens
            source = "agent_config"

    # Step 4: Safety guards
    warning = None
    if tokens < CONTEXT_WINDOW_HARD_MIN_TOKENS:
        warning = (
            f"Context window {tokens} is below hard minimum {CONTEXT_WINDOW_HARD_MIN_TOKENS}. "
            f"Model may not function correctly."
        )
        logger.error(warning)
    elif tokens < CONTEXT_WINDOW_WARN_BELOW_TOKENS:
        warning = (
            f"Context window {tokens} is below recommended minimum {CONTEXT_WINDOW_WARN_BELOW_TOKENS}."
        )
        logger.warning(warning)

    info = ContextWindowInfo(
        tokens=tokens,
        source=source,
        model_name=model_name,
        model_context_window=model_window,
        agent_cap=agent_context_tokens,
        warning=warning,
    )

    logger.info(
        "Context window resolved: %d tokens (source=%s, model=%s, model_window=%s, agent_cap=%s)",
        info.tokens, info.source, model_name or "?",
        model_window or "?", agent_context_tokens or "none",
    )

    return info
