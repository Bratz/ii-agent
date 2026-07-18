"""
Tool Loop Detection Module for ii-agent.

Ported from OpenClaw's tool-loop-detection.ts implementation.
Detects when an agent gets stuck in repetitive tool-calling patterns
such as identical repeated calls, ping-pong alternation between two tools,
or making calls that produce no forward progress.

Four independent detectors run on every tool call:
  1. Generic Repeat  - same tool + same args called too many times
  2. Ping-Pong       - two tools alternating back and forth
  3. No Progress     - same tool returning identical results repeatedly
  4. Global Circuit Breaker - overall call volume with no result variation

The main entry point is ``detect_tool_call_loop`` which runs all detectors
and returns the highest-severity finding.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

__all__ = [
    "LoopLevel",
    "ToolCallRecord",
    "LoopDetectionResult",
    "ToolLoopConfig",
    "hash_tool_call",
    "hash_result",
    "detect_generic_repeat",
    "detect_ping_pong",
    "detect_no_progress",
    "detect_global_circuit_breaker",
    "detect_tool_call_loop",
    "record_tool_call",
    "record_tool_result",
]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


class LoopLevel(str, Enum):
    """Severity level produced by a loop detector."""

    OK = "ok"
    WARNING = "warning"
    CRITICAL = "critical"


# Define an ordering so we can compare severity.
_LEVEL_ORDER: Dict[LoopLevel, int] = {
    LoopLevel.OK: 0,
    LoopLevel.WARNING: 1,
    LoopLevel.CRITICAL: 2,
}


@dataclass
class ToolCallRecord:
    """Single recorded tool invocation."""

    tool_name: str
    args_hash: str
    result_hash: Optional[str] = None
    timestamp: float = field(default_factory=time.time)


@dataclass
class LoopDetectionResult:
    """Outcome of running one (or all) loop detectors."""

    stuck: bool
    level: LoopLevel
    detector: str  # which detector triggered
    message: str
    repeat_count: int = 0


@dataclass
class ToolLoopConfig:
    """Tuning knobs for loop detection."""

    enabled: bool = True
    history_size: int = 30
    warning_threshold: int = 10
    critical_threshold: int = 20
    global_circuit_breaker_threshold: int = 30


# ---------------------------------------------------------------------------
# Hashing helpers
# ---------------------------------------------------------------------------


def hash_tool_call(tool_name: str, params: Any) -> str:
    """Return a SHA-256 hex digest that uniquely identifies *tool_name* + *params*.

    Parameters are serialised as sorted JSON so that key ordering does not
    affect the hash.
    """
    try:
        params_str = json.dumps(params, sort_keys=True, default=str)
    except (TypeError, ValueError):
        params_str = str(params)
    raw = f"{tool_name}:{params_str}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_result(result: Any) -> str:
    """Return a SHA-256 hex digest of *result*'s string representation."""
    return hashlib.sha256(str(result).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Individual detectors
# ---------------------------------------------------------------------------

_OK_RESULT = LoopDetectionResult(
    stuck=False, level=LoopLevel.OK, detector="none", message=""
)


def detect_generic_repeat(
    history: List[ToolCallRecord],
    tool_name: str,
    args_hash: str,
    config: ToolLoopConfig,
) -> LoopDetectionResult:
    """Detect the same tool being called with identical parameters repeatedly."""
    count = sum(
        1
        for rec in history
        if rec.tool_name == tool_name and rec.args_hash == args_hash
    )

    if count >= config.critical_threshold:
        msg = f"Tool '{tool_name}' called {count} times with identical parameters"
        logger.error("CRITICAL loop detected: %s", msg)
        return LoopDetectionResult(
            stuck=True,
            level=LoopLevel.CRITICAL,
            detector="generic_repeat",
            message=msg,
            repeat_count=count,
        )

    if count >= config.warning_threshold:
        msg = f"Tool '{tool_name}' called {count} times with identical parameters"
        logger.warning("Loop warning: %s", msg)
        return LoopDetectionResult(
            stuck=True,
            level=LoopLevel.WARNING,
            detector="generic_repeat",
            message=msg,
            repeat_count=count,
        )

    return _OK_RESULT


def detect_ping_pong(
    history: List[ToolCallRecord],
    config: ToolLoopConfig,
) -> LoopDetectionResult:
    """Detect two tools alternating in an A-B-A-B pattern."""
    window = history[-20:] if len(history) >= 2 else history
    if len(window) < 4:
        return _OK_RESULT

    # Identify the two most recent distinct tool names.
    tool_a = window[-1].tool_name
    tool_b: Optional[str] = None
    for rec in reversed(window):
        if rec.tool_name != tool_a:
            tool_b = rec.tool_name
            break

    if tool_b is None:
        return _OK_RESULT

    # Count alternations starting from the end of the window.
    alternations = 0
    expected = tool_a
    for rec in reversed(window):
        if rec.tool_name == expected:
            alternations += 1
            expected = tool_b if expected == tool_a else tool_a
        else:
            break

    # Each full round = 2 entries (A then B), so divide by 2.
    rounds = alternations // 2

    if rounds >= 20:
        msg = (
            f"Ping-pong loop detected between '{tool_a}' and "
            f"'{tool_b}' ({rounds} alternations)"
        )
        logger.error("CRITICAL ping-pong: %s", msg)
        return LoopDetectionResult(
            stuck=True,
            level=LoopLevel.CRITICAL,
            detector="ping_pong",
            message=msg,
            repeat_count=rounds,
        )

    if rounds >= 10:
        msg = (
            f"Ping-pong loop detected between '{tool_a}' and "
            f"'{tool_b}' ({rounds} alternations)"
        )
        logger.warning("Ping-pong warning: %s", msg)
        return LoopDetectionResult(
            stuck=True,
            level=LoopLevel.WARNING,
            detector="ping_pong",
            message=msg,
            repeat_count=rounds,
        )

    return _OK_RESULT


def detect_no_progress(
    history: List[ToolCallRecord],
    config: ToolLoopConfig,
) -> LoopDetectionResult:
    """Detect consecutive calls to the same tool that return identical results."""
    if not history:
        return _OK_RESULT

    # Walk backwards collecting consecutive calls to the same tool.
    latest = history[-1]
    tool_name = latest.tool_name
    result_hash = latest.result_hash

    if result_hash is None:
        return _OK_RESULT

    count = 0
    for rec in reversed(history):
        if rec.tool_name != tool_name:
            break
        if rec.result_hash != result_hash:
            break
        count += 1

    if count >= 10:
        msg = f"No progress: '{tool_name}' returned identical results {count} times"
        logger.error("CRITICAL no-progress: %s", msg)
        return LoopDetectionResult(
            stuck=True,
            level=LoopLevel.CRITICAL,
            detector="no_progress",
            message=msg,
            repeat_count=count,
        )

    if count >= 5:
        msg = f"No progress: '{tool_name}' returned identical results {count} times"
        logger.warning("No-progress warning: %s", msg)
        return LoopDetectionResult(
            stuck=True,
            level=LoopLevel.WARNING,
            detector="no_progress",
            message=msg,
            repeat_count=count,
        )

    return _OK_RESULT


def detect_global_circuit_breaker(
    history: List[ToolCallRecord],
    config: ToolLoopConfig,
) -> LoopDetectionResult:
    """Trip the global circuit breaker when call volume is high with no progress."""
    if len(history) < config.global_circuit_breaker_threshold:
        return _OK_RESULT

    # Check if the last 10 calls all share the same result_hash.
    tail = history[-10:]
    hashes = {rec.result_hash for rec in tail}

    # If any record has no result_hash yet, we cannot confirm stagnation.
    if None in hashes:
        return _OK_RESULT

    if len(hashes) == 1:
        msg = (
            f"Global circuit breaker: {len(history)} tool calls with no progress"
        )
        logger.error("CRITICAL circuit breaker: %s", msg)
        return LoopDetectionResult(
            stuck=True,
            level=LoopLevel.CRITICAL,
            detector="global_circuit_breaker",
            message=msg,
            repeat_count=len(history),
        )

    return _OK_RESULT


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def detect_tool_call_loop(
    history: List[ToolCallRecord],
    tool_name: str,
    params: Any,
    config: Optional[ToolLoopConfig] = None,
) -> LoopDetectionResult:
    """Run all loop detectors and return the highest-severity result.

    This is the primary function callers should use.  It computes the
    ``args_hash`` for the current call, runs all four detectors, and returns
    whichever finding has the highest severity.  If every detector reports OK,
    a benign ``LoopDetectionResult`` is returned.
    """
    if config is None:
        config = ToolLoopConfig()

    if not config.enabled:
        return _OK_RESULT

    args_hash = hash_tool_call(tool_name, params)

    results: List[LoopDetectionResult] = [
        detect_generic_repeat(history, tool_name, args_hash, config),
        detect_ping_pong(history, config),
        detect_no_progress(history, config),
        detect_global_circuit_breaker(history, config),
    ]

    # Return the result with the highest severity.
    worst = _OK_RESULT
    for result in results:
        if _LEVEL_ORDER[result.level] > _LEVEL_ORDER[worst.level]:
            worst = result

    return worst


# ---------------------------------------------------------------------------
# History management
# ---------------------------------------------------------------------------


def record_tool_call(
    history: List[ToolCallRecord],
    tool_name: str,
    params: Any,
    config: Optional[ToolLoopConfig] = None,
) -> None:
    """Append a new ``ToolCallRecord`` and trim the history to ``config.history_size``."""
    if config is None:
        config = ToolLoopConfig()

    args_hash = hash_tool_call(tool_name, params)
    history.append(ToolCallRecord(tool_name=tool_name, args_hash=args_hash))

    # Sliding window: keep only the most recent entries.
    overflow = len(history) - config.history_size
    if overflow > 0:
        del history[:overflow]


def record_tool_result(
    history: List[ToolCallRecord],
    result: Any,
) -> None:
    """Stamp the most recent record in *history* with a hash of *result*."""
    if not history:
        return
    history[-1].result_hash = hash_result(result)
