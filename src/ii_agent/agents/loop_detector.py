"""Loop detection — prevents agents from burning tokens on repetitive tool calls.

OpenClaw equivalent: loop-detection.ts with three detectors:
  - genericRepeat: same tool+input repeated N times
  - knownPollNoProgress: polling a tool without result changes
  - pingPong: alternating between two tools repeatedly
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ── Detection thresholds ─────────────────────────────────────────────

GENERIC_REPEAT_THRESHOLD = 3        # Same tool+input this many times → loop
PING_PONG_CYCLE_THRESHOLD = 3       # A→B→A→B→A→B (3 full cycles) → loop
POLL_NO_PROGRESS_THRESHOLD = 4      # Same tool, same result N times → loop
MAX_HISTORY_SIZE = 20               # Sliding window of recent calls


@dataclass
class ToolCallRecord:
    """A single tool call record for loop detection."""
    tool_name: str
    input_hash: str            # SHA-256 of normalized input
    result_hash: Optional[str] = None  # SHA-256 of result (filled after execution)
    raw_input: Optional[str] = None    # First 200 chars for debug messages


@dataclass
class LoopDetectionResult:
    """Result of loop detection analysis."""
    detected: bool
    detector: Optional[str] = None     # "genericRepeat", "pingPong", "pollNoProgress"
    message: Optional[str] = None      # Human-readable explanation
    tool_name: Optional[str] = None    # Which tool triggered it
    count: int = 0                     # How many repetitions detected


class LoopDetector:
    """Tracks recent tool calls and detects repetitive patterns.

    Usage:
        detector = LoopDetector()
        # Before each tool call:
        result = detector.check(tool_name, tool_input)
        if result.detected:
            # Inject warning or abort
        # After tool execution:
        detector.record_result(result_text)
    """

    def __init__(
        self,
        generic_repeat_threshold: int = GENERIC_REPEAT_THRESHOLD,
        ping_pong_threshold: int = PING_PONG_CYCLE_THRESHOLD,
        poll_threshold: int = POLL_NO_PROGRESS_THRESHOLD,
        max_history: int = MAX_HISTORY_SIZE,
    ) -> None:
        self._history: List[ToolCallRecord] = []
        self._generic_repeat_threshold = generic_repeat_threshold
        self._ping_pong_threshold = ping_pong_threshold
        self._poll_threshold = poll_threshold
        self._max_history = max_history
        self._warnings_issued: int = 0       # Total warnings issued
        self._consecutive_warnings: int = 0  # Consecutive warnings (resets on non-loop)

    @property
    def warnings_issued(self) -> int:
        return self._warnings_issued

    @property
    def consecutive_warnings(self) -> int:
        return self._consecutive_warnings

    def record_call(self, tool_name: str, tool_input: Dict[str, Any]) -> None:
        """Record a tool call (before execution)."""
        input_str = _normalize_input(tool_input)
        input_hash = _hash_string(input_str)
        record = ToolCallRecord(
            tool_name=tool_name,
            input_hash=input_hash,
            raw_input=input_str[:200],
        )
        self._history.append(record)
        # Trim sliding window
        if len(self._history) > self._max_history:
            self._history = self._history[-self._max_history:]

    def record_result(self, result: str) -> None:
        """Record the result of the most recent tool call."""
        if self._history:
            self._history[-1].result_hash = _hash_string(result[:5000])

    def check(self) -> LoopDetectionResult:
        """Run all three detectors against current history.

        Call this AFTER record_call() but you can call it before or after record_result().
        """
        if len(self._history) < 2:
            return LoopDetectionResult(detected=False)

        # Run detectors in order of specificity
        result = self._detect_generic_repeat()
        if result.detected:
            self._warnings_issued += 1
            self._consecutive_warnings += 1
            return result

        result = self._detect_poll_no_progress()
        if result.detected:
            self._warnings_issued += 1
            self._consecutive_warnings += 1
            return result

        result = self._detect_ping_pong()
        if result.detected:
            self._warnings_issued += 1
            self._consecutive_warnings += 1
            return result

        # No loop detected — reset consecutive counter
        self._consecutive_warnings = 0
        return LoopDetectionResult(detected=False)

    def reset(self) -> None:
        """Clear all history (e.g., on new user message)."""
        self._history.clear()
        self._consecutive_warnings = 0

    # ── Detectors ─────────────────────────────────────────────────

    def _detect_generic_repeat(self) -> LoopDetectionResult:
        """Detect same tool+input called N times in a row.

        OpenClaw equivalent: genericRepeat detector.
        """
        threshold = self._generic_repeat_threshold
        if len(self._history) < threshold:
            return LoopDetectionResult(detected=False)

        # Check last N calls
        recent = self._history[-threshold:]
        first = recent[0]

        all_same = all(
            r.tool_name == first.tool_name and r.input_hash == first.input_hash
            for r in recent
        )

        if all_same:
            return LoopDetectionResult(
                detected=True,
                detector="genericRepeat",
                message=(
                    f"Loop detected: tool '{first.tool_name}' called {threshold} times "
                    f"with identical input. Try a different approach or tool."
                ),
                tool_name=first.tool_name,
                count=threshold,
            )

        return LoopDetectionResult(detected=False)

    def _detect_poll_no_progress(self) -> LoopDetectionResult:
        """Detect polling a tool repeatedly with no change in results.

        OpenClaw equivalent: knownPollNoProgress detector.
        Triggered when the same tool returns the same result N+ times.
        """
        threshold = self._poll_threshold
        if len(self._history) < threshold:
            return LoopDetectionResult(detected=False)

        recent = self._history[-threshold:]
        first = recent[0]

        # All must be same tool AND have result hashes AND same result
        if not first.result_hash:
            return LoopDetectionResult(detected=False)

        all_same_tool_and_result = all(
            r.tool_name == first.tool_name
            and r.result_hash is not None
            and r.result_hash == first.result_hash
            for r in recent
        )

        if all_same_tool_and_result:
            return LoopDetectionResult(
                detected=True,
                detector="pollNoProgress",
                message=(
                    f"Loop detected: tool '{first.tool_name}' polled {threshold} times "
                    f"with identical results. The status hasn't changed — "
                    f"try waiting longer or taking a different approach."
                ),
                tool_name=first.tool_name,
                count=threshold,
            )

        return LoopDetectionResult(detected=False)

    def _detect_ping_pong(self) -> LoopDetectionResult:
        """Detect alternation between exactly two tools: A→B→A→B→A→B.

        OpenClaw equivalent: pingPong detector.
        """
        threshold = self._ping_pong_threshold  # Number of full A→B cycles
        needed = threshold * 2  # Each cycle is 2 calls
        if len(self._history) < needed:
            return LoopDetectionResult(detected=False)

        recent = self._history[-needed:]

        # Extract the two tools from the pattern
        tool_a = recent[0].tool_name
        tool_b = recent[1].tool_name if len(recent) > 1 else None

        if tool_a == tool_b or tool_b is None:
            return LoopDetectionResult(detected=False)

        # Check strict alternation
        is_ping_pong = all(
            recent[i].tool_name == (tool_a if i % 2 == 0 else tool_b)
            for i in range(needed)
        )

        if is_ping_pong:
            return LoopDetectionResult(
                detected=True,
                detector="pingPong",
                message=(
                    f"Loop detected: alternating between '{tool_a}' and '{tool_b}' "
                    f"for {threshold} cycles. This ping-pong pattern suggests "
                    f"the current approach isn't working. Try a different strategy."
                ),
                tool_name=f"{tool_a}↔{tool_b}",
                count=threshold,
            )

        return LoopDetectionResult(detected=False)


# ── Helpers ──────────────────────────────────────────────────────────

def _normalize_input(tool_input: Dict[str, Any]) -> str:
    """Normalize tool input for consistent hashing."""
    try:
        return json.dumps(tool_input, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return str(tool_input)


def _hash_string(s: str) -> str:
    """SHA-256 hash of a string, truncated to 16 hex chars."""
    return hashlib.sha256(s.encode("utf-8", errors="replace")).hexdigest()[:16]
