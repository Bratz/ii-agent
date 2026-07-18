"""OfficeEventBus — process-wide pub/sub keyed by (device_id, office_slug).

Design (P6 in tasks/todo.md):
  Multiple browser tabs open `/office/<slug>` simultaneously. Each tab
  subscribes via SSE; this bus fans every agent event for that office
  out to every subscribed tab, regardless of which surface originated
  the turn (customer BFF, operator console, scheduled-task daemon).

  Existing per-request `RunEventBus` is the producer-side mechanism for
  a SINGLE turn (executor thread → main loop). This bus sits one layer
  above and bridges multiple turns + multiple consumers.

Architecture
  publishers: the SSE generator in office_chat.py "tees" every event
              it yields to the customer/operator that triggered it
              into this bus, via `tee_to_office_bus()`.
  subscribers: the new GET `/api/offices/{device_id}/{office_slug}/live`
               endpoint (and any future operator surface) opens an
               `asyncio.Queue` and consumes via `subscribe()`.
  backfill:   each office keeps a `deque(maxlen=200)` of recent events
              so a tab opening mid-turn sees what already happened.
  threading:  publish/subscribe both run in the main asyncio loop.
              The lock is a `threading.Lock` so future cross-thread
              callers (e.g. scheduled-task daemon) work too.

Out of scope (filed in todo.md):
  - DB persistence (P6.c) — ring buffer is in-memory only.
  - Multi-worker fan-out (P7) — single uvicorn process only.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections import defaultdict, deque
from typing import AsyncGenerator, AsyncIterator, Deque, Dict, Optional, Set, Tuple

logger = logging.getLogger(__name__)

_RING_BUFFER_SIZE = 200       # events per office held for backfill on tab-open
_SUBSCRIBER_QUEUE_SIZE = 400  # per-tab queue depth before drop-oldest
_OFFICE_KEY = Tuple[str, str]    # (device_id, office_slug) — original P6 index
_AGENT_KEY = Tuple[str, str]     # (office_slug, agent_name)  — P10 per-agent index
_CUSTOMER_KEY = Tuple[str, str]  # (office_slug, customer_device_id) — P10 per-customer index


class OfficeEventBus:
    """One instance per process. Use `get_office_bus()` to obtain it.

    P10 re-indexing
    ---------------
    Every published event lands in up to **three** indexes, all pointing
    at the same event object (no copy — three sets of subscriber queues
    referencing one dict):

      1. ``(device_id, office_slug)``   — original P6 index, kept for
         backwards compat with the existing /live endpoint.
      2. ``(office_slug, agent_name)``  — per-agent timeline (P10).
      3. ``(office_slug, customer_device_id)`` — per-customer thread (P10).

    Indexes 2/3 are only populated when ``publish()`` is called with the
    corresponding key. ``tee_to_office_bus`` (below) tracks the current
    agent name across SSE frames so events that don't carry agent_name
    natively (text_delta, tool_call, ...) still land in the right per-agent
    bucket.
    """

    def __init__(self) -> None:
        # Original (device_id, office_slug) — P6
        self._subscribers: Dict[_OFFICE_KEY, Set[asyncio.Queue]] = defaultdict(set)
        self._buffers: Dict[_OFFICE_KEY, Deque[dict]] = defaultdict(
            lambda: deque(maxlen=_RING_BUFFER_SIZE)
        )
        # P10 — per-agent index: (office_slug, agent_name)
        self._agent_subscribers: Dict[_AGENT_KEY, Set[asyncio.Queue]] = defaultdict(set)
        self._agent_buffers: Dict[_AGENT_KEY, Deque[dict]] = defaultdict(
            lambda: deque(maxlen=_RING_BUFFER_SIZE)
        )
        # P10 — per-customer index: (office_slug, customer_device_id)
        self._customer_subscribers: Dict[_CUSTOMER_KEY, Set[asyncio.Queue]] = defaultdict(set)
        self._customer_buffers: Dict[_CUSTOMER_KEY, Deque[dict]] = defaultdict(
            lambda: deque(maxlen=_RING_BUFFER_SIZE)
        )
        self._lock = threading.Lock()
        self._next_id = 0  # monotonic event id (for client-side de-dup)

    # ── Publish ───────────────────────────────────────────────────

    def publish(
        self,
        device_id: str,
        office_slug: str,
        event: dict,
        agent_name: Optional[str] = None,
    ) -> Optional[dict]:
        """Fan an event out to every subscriber for the office.

        Always cheap: never raises, never blocks the producer beyond
        a brief lock + per-queue put_nowait. If a subscriber queue is
        full (slow consumer), the oldest event in that queue is dropped
        to make room — better than blocking the producer.

        Each event gets ``_event_id`` (monotonic int), ``_office``
        (slug), ``_agent`` (current agent name, if known), and
        ``_customer`` (device_id, treated as customer id in P10) injected
        so consumers can de-dup, tag, and group.

        P10 — when ``agent_name`` is provided, the same event is also
        indexed into ``(office_slug, agent_name)``. The ``device_id``
        is always indexed into ``(office_slug, device_id)`` as the
        per-customer view. Same event object — three subscriber sets.
        """
        if not device_id or not office_slug:
            return None  # malformed key, drop silently
        with self._lock:
            self._next_id += 1
            event = {
                **event,
                "_event_id": self._next_id,
                "_office": office_slug,
                "_customer": device_id,
                **({"_agent": agent_name} if agent_name else {}),
            }
            # Index 1: legacy (device_id, office_slug)
            office_key: _OFFICE_KEY = (device_id, office_slug)
            self._buffers[office_key].append(event)
            office_subs = list(self._subscribers.get(office_key, ()))
            # Index 2: per-agent (office_slug, agent_name) — if agent known
            agent_subs: list = []
            if agent_name:
                agent_key: _AGENT_KEY = (office_slug, agent_name)
                self._agent_buffers[agent_key].append(event)
                agent_subs = list(self._agent_subscribers.get(agent_key, ()))
            # Index 3: per-customer (office_slug, customer_device_id)
            customer_key: _CUSTOMER_KEY = (office_slug, device_id)
            self._customer_buffers[customer_key].append(event)
            customer_subs = list(self._customer_subscribers.get(customer_key, ()))
        # Fan out outside the lock to keep producers cheap.
        for q in office_subs:
            self._put_with_overflow(q, event)
        for q in agent_subs:
            self._put_with_overflow(q, event)
        for q in customer_subs:
            self._put_with_overflow(q, event)
        # Return the decorated event so callers (e.g. tee_to_office_bus)
        # can forward the same _event_id-bearing copy to their own client
        # stream, keeping client-side dedup symmetric across channels.
        return event

    @staticmethod
    def _put_with_overflow(q: asyncio.Queue, event: dict) -> None:
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            try:
                q.get_nowait()  # drop oldest
                q.put_nowait(event)
            except Exception:
                pass  # last-ditch — never blow up the producer
        except Exception as e:
            logger.debug("OfficeEventBus put failed: %s", e)

    # ── Buffer reset (operator-driven "new session") ──────────────

    def clear_office_buffer(self, device_id: str, office_slug: str) -> int:
        """Drop the office's backfill snapshot so future /live subscribers
        don't replay the prior turn's events.

        Also drops the per-agent + per-customer side-buffers for any
        (agent, customer) tuple whose office key matches — those feed the
        drill-in timelines and they'd otherwise replay the same history.

        Returns the current ``_next_id`` value, which the client can use
        as a floor: any event with ``_event_id <= floor`` is from before
        the reset and the UI should ignore it. Live tailing is unaffected
        — new events get fresh ids above the floor.

        Active subscriber queues are NOT touched here. If a tab is mid-
        backfill replay when this fires it may still see a few stale
        events; the client-side floor check protects against that.
        """
        with self._lock:
            office_key = (device_id, office_slug)
            self._buffers.pop(office_key, None)
            # The per-agent / per-customer buffers are keyed without
            # device_id (office_slug + agent_name / customer_device_id).
            # Drop any of those whose office_slug matches. Best-effort —
            # missing entries are fine.
            dead_agent_keys = [
                k for k in list(self._agent_buffers.keys()) if k[0] == office_slug
            ]
            for k in dead_agent_keys:
                self._agent_buffers.pop(k, None)
            dead_customer_keys = [
                k for k in list(self._customer_buffers.keys()) if k[0] == office_slug
            ]
            for k in dead_customer_keys:
                self._customer_buffers.pop(k, None)
            floor = self._next_id
        logger.info(
            "Cleared office backfill (device=%s office=%s) floor=%d",
            device_id, office_slug, floor,
        )
        return floor

    # ── Subscribe ─────────────────────────────────────────────────

    async def subscribe(
        self,
        device_id: str,
        office_slug: str,
        poll_interval: float = 15.0,
    ) -> AsyncIterator[Optional[dict]]:
        """Async iterator: yields backfill snapshot, then tails live.

        Yields `None` on poll timeout so the caller can emit a keepalive
        comment frame. Stops when the consumer closes the iterator (e.g.
        client disconnect); the `finally` block always removes the queue
        from the subscriber set.
        """
        key = (device_id, office_slug)
        q: asyncio.Queue = asyncio.Queue(maxsize=_SUBSCRIBER_QUEUE_SIZE)
        with self._lock:
            backfill = list(self._buffers[key])
            self._subscribers[key].add(q)
        try:
            for evt in backfill:
                yield evt
            while True:
                try:
                    evt = await asyncio.wait_for(q.get(), timeout=poll_interval)
                    yield evt
                except asyncio.TimeoutError:
                    yield None  # caller emits keepalive
        finally:
            with self._lock:
                subs = self._subscribers.get(key)
                if subs is not None:
                    subs.discard(q)
                    if not subs:
                        self._subscribers.pop(key, None)

    # ── Subscribe (P10 — per-agent) ───────────────────────────────

    async def subscribe_agent(
        self,
        office_slug: str,
        agent_name: str,
        poll_interval: float = 15.0,
    ) -> AsyncIterator[Optional[dict]]:
        """Per-agent SSE feed: every event for ``agent_name`` in ``office_slug``,
        across all customers. Mirrors ``subscribe()`` semantics.
        """
        key: _AGENT_KEY = (office_slug, agent_name)
        q: asyncio.Queue = asyncio.Queue(maxsize=_SUBSCRIBER_QUEUE_SIZE)
        with self._lock:
            backfill = list(self._agent_buffers[key])
            self._agent_subscribers[key].add(q)
        try:
            for evt in backfill:
                yield evt
            while True:
                try:
                    evt = await asyncio.wait_for(q.get(), timeout=poll_interval)
                    yield evt
                except asyncio.TimeoutError:
                    yield None  # caller emits keepalive
        finally:
            with self._lock:
                subs = self._agent_subscribers.get(key)
                if subs is not None:
                    subs.discard(q)
                    if not subs:
                        self._agent_subscribers.pop(key, None)

    # ── Subscribe (P10 — per-customer) ────────────────────────────

    async def subscribe_customer(
        self,
        office_slug: str,
        customer_device_id: str,
        poll_interval: float = 15.0,
    ) -> AsyncIterator[Optional[dict]]:
        """Per-customer SSE feed: every event for one customer in
        ``office_slug``, across all agents. Mirrors ``subscribe()``.
        """
        key: _CUSTOMER_KEY = (office_slug, customer_device_id)
        q: asyncio.Queue = asyncio.Queue(maxsize=_SUBSCRIBER_QUEUE_SIZE)
        with self._lock:
            backfill = list(self._customer_buffers[key])
            self._customer_subscribers[key].add(q)
        try:
            for evt in backfill:
                yield evt
            while True:
                try:
                    evt = await asyncio.wait_for(q.get(), timeout=poll_interval)
                    yield evt
                except asyncio.TimeoutError:
                    yield None  # caller emits keepalive
        finally:
            with self._lock:
                subs = self._customer_subscribers.get(key)
                if subs is not None:
                    subs.discard(q)
                    if not subs:
                        self._customer_subscribers.pop(key, None)

    # ── Observability ─────────────────────────────────────────────

    def stats(self) -> Dict[str, int]:
        """Snapshot of subscriber + buffer counts across all three indexes."""
        with self._lock:
            return {
                # Legacy office index
                "offices_with_subscribers": len(self._subscribers),
                "offices_with_buffers": len(self._buffers),
                "total_subscribers": sum(len(s) for s in self._subscribers.values()),
                "total_buffered_events": sum(len(b) for b in self._buffers.values()),
                # P10 per-agent index
                "agents_with_subscribers": len(self._agent_subscribers),
                "agents_with_buffers": len(self._agent_buffers),
                "total_agent_subscribers": sum(len(s) for s in self._agent_subscribers.values()),
                "total_agent_buffered_events": sum(len(b) for b in self._agent_buffers.values()),
                # P10 per-customer index
                "customers_with_subscribers": len(self._customer_subscribers),
                "customers_with_buffers": len(self._customer_buffers),
                "total_customer_subscribers": sum(len(s) for s in self._customer_subscribers.values()),
                "total_customer_buffered_events": sum(len(b) for b in self._customer_buffers.values()),
                # Global
                "next_event_id": self._next_id,
            }


# ── Singleton ────────────────────────────────────────────────────────

_BUS: Optional[OfficeEventBus] = None
_BUS_LOCK = threading.Lock()


def get_office_bus() -> OfficeEventBus:
    """Return the process-wide singleton. Lazy-initialised."""
    global _BUS
    if _BUS is None:
        with _BUS_LOCK:
            if _BUS is None:
                _BUS = OfficeEventBus()
    return _BUS


# ── Tee wrapper for SSE generators ───────────────────────────────────


async def tee_to_office_bus(
    inner: AsyncGenerator[str, None],
    device_id: str,
    office_slug: str,
    bus: Optional[OfficeEventBus] = None,
) -> AsyncIterator[str]:
    """Pass-through SSE wrapper that publishes each `data:` frame to the bus.

    Used by `office_chat.py` so the existing `event_stream()` generator
    keeps yielding to its caller (customer/operator that initiated the
    turn) AND every event also lands on the office bus for fan-out to
    all `/live` subscribers — without touching any of the ~30 yield
    sites inside `event_stream()`.

    Keepalive frames (lines starting with `:`) are passed through but
    not published — they're SSE-spec heartbeats, not events.

    P10 — per-agent attribution
    ---------------------------
    Many event types (text_delta, tool_call, tool_result, thought) do not
    carry ``agent_name`` natively. To still route them into the per-agent
    index, we maintain a closure-local ``current_agent`` that's updated
    whenever a passing frame announces an agent (agent_start,
    agent_response_start, agent_response_end, file_generated,
    usage_summary, and the synthetic _sub_agent frames from P6.c).
    The bus is told the current agent on every publish so it can index
    by ``(office_slug, agent_name)`` even for "naked" frames.

    Sub-agent frames (``_sub_agent: true``) flip ``current_agent`` to the
    sub-agent's name; the *next* non-naked frame from the parent restores
    it. This is latest-wins, which is correct for a single producer:
    office_chat emits one event at a time per turn.
    """
    if bus is None:
        bus = get_office_bus()

    # Closure-local: the agent we attribute "naked" frames to.
    current_agent: Optional[str] = None

    async for chunk in inner:
        # Best-effort parse: any single SSE frame here ends with "\n\n"
        # and starts with "data: " (per the writes inside event_stream).
        # We don't try to handle multi-frame chunks because event_stream
        # writes one frame per yield.
        decorated_chunk: Optional[str] = None
        try:
            if chunk.startswith("data: ") and chunk.endswith("\n\n"):
                payload = chunk[6:-2]
                evt = json.loads(payload)
                if isinstance(evt, dict):
                    # Update current_agent BEFORE publishing so the
                    # event that announces the agent also gets indexed
                    # under that agent.
                    declared = evt.get("agent_name")
                    if isinstance(declared, str) and declared:
                        current_agent = declared
                    decorated = bus.publish(
                        device_id,
                        office_slug,
                        evt,
                        agent_name=current_agent,
                    )
                    # Re-serialise with the bus-assigned _event_id so the
                    # streaming POST client sees the SAME id that /live
                    # subscribers see. This is what makes the client-side
                    # symmetric dedup actually work — without it, every
                    # frame on this channel had no _event_id and the
                    # dedup ledger was a no-op for submit-time turns.
                    if isinstance(decorated, dict):
                        decorated_chunk = f"data: {json.dumps(decorated)}\n\n"
        except (json.JSONDecodeError, ValueError):
            pass  # opaque frame; pass through without publishing
        except Exception as e:
            # NEVER break the upstream caller's stream. Log and continue.
            logger.debug("tee_to_office_bus parse failed: %s", e)

        yield decorated_chunk if decorated_chunk is not None else chunk
