"""RunEventBus — lightweight cross-thread event bridge for ii-agent.

Replaces ad-hoc ``queue.Queue`` bridges with a clean, per-run event bus
that allows sync producers (tool threads, Pi-runner bridge) to deliver
events to async consumers (SSE generators, WebSocket handlers).

Architecture::

    Executor Thread (sync)              Main Loop (async)
    ──────────────────────              ──────────────────
    tool calls bus.emit(event)  ──→     async for event in bus.subscribe():
    approval emits via bus      ──→         yield SSE / send WebSocket
    Pi events forwarded         ──→         show approval dialog
                                            render tool calls

Uses ``loop.call_soon_threadsafe()`` — the same pattern already proven
in ``PiNativeAgent._emit_event()`` (pi_native_agent.py:1224).

No external dependencies. ~80 lines.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any, AsyncIterator, Dict, Optional

from src.ii_agent.core.event import RealtimeEvent, EventType

logger = logging.getLogger(__name__)


class RunEventBus:
    """Per-run event bridge: sync producers → async consumers.

    One instance per agent turn.  Created by the SSE/WebSocket consumer
    on the main event loop, then passed to the executor thread.

    Parameters
    ----------
    loop
        The *main* asyncio event loop (the one the SSE generator runs on).
        Events are scheduled onto this loop from any thread.
    run_id
        Optional identifier for logging/debugging.
    maxsize
        Queue capacity.  0 = unbounded (default).
    """

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        run_id: str = "",
        maxsize: int = 0,
    ):
        self._loop = loop
        self._queue: asyncio.Queue[Optional[RealtimeEvent]] = asyncio.Queue(maxsize=maxsize)
        self._closed = False
        self._run_id = run_id

        # ── Monotonic sequence counter (OpenClaw parity) ──
        self._seq = 0
        self._seq_lock = threading.Lock()

        # ── Approval support ──
        # Maps approval_id → threading.Event (set when user responds)
        # + result bool.  Approval tool polls this from executor thread.
        self._approval_results: Dict[str, Optional[bool]] = {}
        self._approval_events: Dict[str, threading.Event] = {}

    # ── Produce (any thread) ──────────────────────────────────────

    def emit(self, event: RealtimeEvent) -> None:
        """Emit an event from any thread.  Thread-safe, non-blocking.

        Automatically assigns a monotonic ``seq`` number to each event.
        """
        if self._closed:
            return
        # Assign monotonic sequence
        with self._seq_lock:
            self._seq += 1
            event.seq = self._seq
        try:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, event)
        except RuntimeError:
            # Loop closed — silently drop
            pass

    def emit_raw(self, event_type, content: dict) -> None:
        """Convenience: emit by type + content dict.

        Accepts both ``EventType`` enum values and plain strings.
        """
        if isinstance(event_type, str):
            try:
                event_type = EventType(event_type)
            except (ValueError, KeyError):
                event_type = EventType.SYSTEM
        self.emit(RealtimeEvent(type=event_type, content=content))

    # ── Consume (main loop only) ──────────────────────────────────

    async def subscribe(self, poll_interval: float = 0.3) -> AsyncIterator[Optional[RealtimeEvent]]:
        """Async iterator that yields events as they arrive.

        Yields ``None`` on poll timeout — consumer can use this as a
        heartbeat opportunity.  Stops when the bus is closed.
        """
        while not self._closed:
            try:
                event = await asyncio.wait_for(self._queue.get(), timeout=poll_interval)
                yield event
            except asyncio.TimeoutError:
                yield None  # heartbeat slot

        # Drain remaining events after close
        while not self._queue.empty():
            try:
                yield self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break

    # ── Lifecycle ──────────────────────────────────────────────────

    def close(self) -> None:
        """Signal that no more events will be emitted.

        The subscriber loop will drain remaining events and stop.
        """
        if not self._closed:
            self._closed = True
            # Push a sentinel so the consumer wakes up immediately
            try:
                self._loop.call_soon_threadsafe(self._queue.put_nowait, None)
            except RuntimeError:
                pass

    @property
    def is_closed(self) -> bool:
        return self._closed

    # ── Approval channel ──────────────────────────────────────────
    #
    # Two methods for the approval flow:
    #   1. wait_approval()   — called from executor thread (blocking)
    #   2. resolve_approval() — called from any thread (e.g. POST handler)

    def wait_approval(self, approval_id: str, timeout: float = 120.0) -> Optional[Any]:
        """Block the calling thread until the approval is resolved.

        Called from the executor thread (inside ApprovalTool.run_impl).
        Returns True (allow-once), ``"always"`` (allow-always),
        False (denied), or None (timeout).
        """
        evt = threading.Event()
        self._approval_events[approval_id] = evt
        self._approval_results[approval_id] = None

        resolved = evt.wait(timeout=timeout)

        result = self._approval_results.pop(approval_id, None)
        self._approval_events.pop(approval_id, None)

        if not resolved:
            logger.warning("Approval %s timed out after %.0fs", approval_id, timeout)
            return None
        return result

    def resolve_approval(self, approval_id: str, decision: Any) -> bool:
        """Resolve a pending approval.  Thread-safe.

        Called from the POST endpoint handler (main thread).

        Parameters
        ----------
        decision
            ``True`` (allow-once), ``"always"`` (allow-always), or ``False`` (deny).

        Returns True if the approval was found and resolved.
        """
        evt = self._approval_events.get(approval_id)
        if evt is None:
            logger.warning("resolve_approval: %s not found (expired?)", approval_id)
            return False
        self._approval_results[approval_id] = decision
        evt.set()
        logger.info("Approval %s resolved: decision=%s", approval_id, decision)
        return True
