"""Token usage tracking — OpenClaw parity.

Normalizes token counts from multiple LLM providers (Anthropic, OpenAI,
Google, Ollama, Chutes) into a unified format, and accumulates usage
across retries and multi-turn agent sessions.

Ported from OpenClaw's ``agents/usage.ts``.

Usage::

    acc = UsageAccumulator()

    # After each API call (from Pi event, Anthropic response, etc.)
    acc.add({"input_tokens": 1500, "output_tokens": 300, "cache_read_input_tokens": 800})

    # After agent turn completes
    print(acc.summary())
    # → {'input': 1500, 'output': 300, 'cache_read': 800, 'cache_write': 0, 'total': 2600, 'api_calls': 1}
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class NormalizedUsage:
    """Normalized token counts from a single API call."""
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    total: int = 0

    @property
    def prompt_tokens(self) -> int:
        """Total prompt-side tokens (input + cache read + cache write)."""
        return self.input + self.cache_read + self.cache_write

    def is_nonzero(self) -> bool:
        return any(v > 0 for v in (self.input, self.output, self.cache_read, self.cache_write, self.total))


def normalize_usage(raw: Optional[Dict[str, Any]]) -> Optional[NormalizedUsage]:
    """Normalize token usage from any LLM provider format.

    Handles naming variants from Anthropic, OpenAI, Google, Ollama, Chutes,
    and Pi SDK.  Matches OpenClaw's ``normalizeUsage()`` function.
    """
    if not raw or not isinstance(raw, dict):
        return None

    def _int(v: Any) -> int:
        """Safely convert to non-negative int."""
        if isinstance(v, (int, float)) and v > 0:
            return int(v)
        return 0

    # Input tokens — many naming variants
    input_t = _int(
        raw.get("input")
        or raw.get("inputTokens")
        or raw.get("input_tokens")
        or raw.get("promptTokens")
        or raw.get("prompt_tokens")
    )

    # Output tokens
    output_t = _int(
        raw.get("output")
        or raw.get("outputTokens")
        or raw.get("output_tokens")
        or raw.get("completionTokens")
        or raw.get("completion_tokens")
    )

    # Cache read tokens
    cache_read = _int(
        raw.get("cacheRead")
        or raw.get("cache_read")
        or raw.get("cache_read_input_tokens")
        or raw.get("cached_tokens")
    )
    # Kimi K2 nested format
    if not cache_read:
        ptd = raw.get("prompt_tokens_details")
        if isinstance(ptd, dict):
            cache_read = _int(ptd.get("cached_tokens"))

    # Cache write tokens
    cache_write = _int(
        raw.get("cacheWrite")
        or raw.get("cache_write")
        or raw.get("cache_creation_input_tokens")
    )

    # Total tokens
    total = _int(
        raw.get("total")
        or raw.get("totalTokens")
        or raw.get("total_tokens")
    )
    if not total and (input_t or output_t):
        total = input_t + output_t + cache_read + cache_write

    result = NormalizedUsage(
        input=input_t,
        output=output_t,
        cache_read=cache_read,
        cache_write=cache_write,
        total=total,
    )
    return result if result.is_nonzero() else None


@dataclass
class APICallRecord:
    """Record of a single API call with timing and usage."""
    timestamp: float = 0.0
    duration_ms: float = 0.0
    usage: Optional[NormalizedUsage] = None
    model: str = ""
    error: str = ""


class UsageAccumulator:
    """Accumulates token usage across multiple API calls within a session.

    Thread-safe — can be updated from Pi event callbacks in background threads.

    Tracks:
    - Running totals (input, output, cache_read, cache_write)
    - Per-call records with timing
    - Last call's usage (for delta reporting)
    - API call count
    - Latency statistics (avg, min, max, p95)
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # Running totals
        self.input: int = 0
        self.output: int = 0
        self.cache_read: int = 0
        self.cache_write: int = 0
        self.total: int = 0
        # Per-call tracking
        self.api_calls: int = 0
        self._call_records: List[APICallRecord] = []
        # Last call (for delta reporting)
        self.last_input: int = 0
        self.last_output: int = 0
        self.last_cache_read: int = 0
        self.last_cache_write: int = 0
        # Timing
        self._latencies_ms: List[float] = []
        self._current_call_start: float = 0.0

    def mark_api_call_start(self) -> None:
        """Record the start of an API call for latency tracking."""
        with self._lock:
            self._current_call_start = time.monotonic()

    def add(self, raw_usage: Optional[Dict[str, Any]], model: str = "") -> Optional[NormalizedUsage]:
        """Add usage from an API response.  Thread-safe.

        Returns the normalized usage if non-zero, else None.
        """
        usage = normalize_usage(raw_usage)
        if not usage:
            return None

        with self._lock:
            # Accumulate totals
            self.input += usage.input
            self.output += usage.output
            self.cache_read += usage.cache_read
            self.cache_write += usage.cache_write
            self.total += usage.total
            self.api_calls += 1

            # Track last call
            self.last_input = usage.input
            self.last_output = usage.output
            self.last_cache_read = usage.cache_read
            self.last_cache_write = usage.cache_write

            # Latency
            duration_ms = 0.0
            if self._current_call_start > 0:
                duration_ms = (time.monotonic() - self._current_call_start) * 1000
                self._latencies_ms.append(duration_ms)
                self._current_call_start = 0.0

            # Record
            self._call_records.append(APICallRecord(
                timestamp=time.time(),
                duration_ms=duration_ms,
                usage=usage,
                model=model,
            ))

        return usage

    def add_error(self, error: str, model: str = "") -> None:
        """Record a failed API call."""
        with self._lock:
            duration_ms = 0.0
            if self._current_call_start > 0:
                duration_ms = (time.monotonic() - self._current_call_start) * 1000
                self._latencies_ms.append(duration_ms)
                self._current_call_start = 0.0

            self._call_records.append(APICallRecord(
                timestamp=time.time(),
                duration_ms=duration_ms,
                error=error,
                model=model,
            ))

    def summary(self) -> Dict[str, Any]:
        """Return a summary dict suitable for logging / SSE events."""
        with self._lock:
            result: Dict[str, Any] = {
                "input": self.input,
                "output": self.output,
                "cache_read": self.cache_read,
                "cache_write": self.cache_write,
                "total": self.total,
                "api_calls": self.api_calls,
                "prompt_tokens": self.input + self.cache_read + self.cache_write,
            }

            # Latency stats
            if self._latencies_ms:
                sorted_lat = sorted(self._latencies_ms)
                n = len(sorted_lat)
                result["latency"] = {
                    "avg_ms": round(sum(sorted_lat) / n, 1),
                    "min_ms": round(sorted_lat[0], 1),
                    "max_ms": round(sorted_lat[-1], 1),
                    "p95_ms": round(sorted_lat[int(n * 0.95)], 1) if n >= 2 else round(sorted_lat[-1], 1),
                    "count": n,
                }

            return result

    @property
    def is_nonzero(self) -> bool:
        return self.total > 0 or self.api_calls > 0

    def __repr__(self) -> str:
        return (
            f"UsageAccumulator(in={self.input}, out={self.output}, "
            f"cache_r={self.cache_read}, cache_w={self.cache_write}, "
            f"total={self.total}, calls={self.api_calls})"
        )
