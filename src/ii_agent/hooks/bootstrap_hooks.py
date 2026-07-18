"""
Bootstrap hook system for ii-agent's headless auto-wake pipeline.

Provides a registry of hook handlers that can programmatically mutate
bootstrap content (files, wake instructions, system hints) before it is
injected into an agent session.  This is the Python equivalent of
OpenClaw's ``triggerInternalHook`` mechanism.

Usage example::

    from ii_agent.hooks import register_bootstrap_hook, HeadlessBootstrapHookContext

    def add_extra_file(ctx: HeadlessBootstrapHookContext) -> None:
        ctx.bootstrap_files["extra.md"] = "# Extra context injected by hook"

    register_bootstrap_hook("headless:bootstrap", add_extra_file, handler_id="my-plugin")
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple, Union

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Public types
# ---------------------------------------------------------------------------

WELL_KNOWN_EVENTS = frozenset({"headless:bootstrap", "headless:wake", "headless:hint"})
"""Well-known events documented in the bootstrap system.

The registry also accepts *any* custom event key (OpenClaw parity: the
``triggerInternalHook`` dispatcher does not restrict event names).  Handlers
registered under a **prefix** event (e.g. ``"headless"``) are triggered for
every event that starts with that prefix (e.g. ``"headless:bootstrap"``),
matching OpenClaw's ``type`` + ``type:action`` dual-dispatch pattern.
"""

HookHandler = Callable[["HeadlessBootstrapHookContext"], Optional[Awaitable[None]]]
"""A hook handler receives a mutable context and may mutate it in-place.

Handlers can be synchronous (return ``None``) or asynchronous (return an
awaitable).  The return value is always ignored.
"""


@dataclass
class HeadlessBootstrapHookContext:
    """Mutable context passed to bootstrap hooks.

    Handlers receive this object and can modify its fields in-place.  All
    handlers for a given event share the *same* context instance so that
    mutations accumulate across the handler chain.
    """

    agent_def: Dict[str, Any]
    """Read-only reference to the agent definition."""

    bootstrap_files: Dict[str, str]
    """Mutable mapping of filename -> content.  Hooks can add, modify, or
    remove bootstrap files."""

    wake_instruction: str
    """Mutable wake instruction text.  Hooks can rewrite this."""

    system_hint: str
    """Mutable system hint text.  Hooks can rewrite this."""

    session_id: Optional[str] = None
    """Session context (if available)."""

    run_kind: str = "auto-wake"
    """How the agent was started (e.g. ``"auto-wake"``, ``"manual"``)."""

    sender_label: Optional[str] = None
    """Label identifying who/what triggered the wake."""

    metadata: Dict[str, Any] = field(default_factory=dict)
    """Extension point for arbitrary custom data."""


# ---------------------------------------------------------------------------
# Internal registry
# ---------------------------------------------------------------------------

_hook_registry: Dict[str, List[Tuple[str, HookHandler]]] = {}
_registry_lock = threading.Lock()


def _validate_event(event: str) -> None:
    """Validate that *event* is a non-empty string.

    Unlike the original implementation, we no longer restrict to a fixed set
    of events.  OpenClaw's ``triggerInternalHook`` dispatches to any event
    name; we mirror that openness.  ``WELL_KNOWN_EVENTS`` exists only for
    documentation and discoverability.
    """
    if not event or not isinstance(event, str):
        raise ValueError(
            f"[Bootstrap:Hooks] Event must be a non-empty string, got {event!r}"
        )


def _collect_handlers(event: str) -> List[Tuple[str, "HookHandler"]]:
    """Collect handlers for *event* using OpenClaw's dual-dispatch pattern.

    Returns handlers registered for:
    1. The **exact** event key (e.g. ``"headless:wake"``)
    2. Any **prefix** key that *event* starts with (e.g. ``"headless"``
       matches ``"headless:wake"``, ``"headless:bootstrap"``, etc.)

    This mirrors OpenClaw's ``triggerInternalHook`` which fires both
    ``type`` handlers and ``type:action`` handlers.

    Handlers are returned in registration order: prefix handlers first,
    then exact-match handlers.
    """
    with _registry_lock:
        exact = list(_hook_registry.get(event, []))
        prefix_handlers: List[Tuple[str, HookHandler]] = []
        for registered_event, handlers in _hook_registry.items():
            if registered_event != event and event.startswith(registered_event + ":"):
                prefix_handlers.extend(handlers)
        # Prefix (broad) handlers fire first, then exact — matching OpenClaw order
        return prefix_handlers + exact


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def register_bootstrap_hook(
    event: str,
    handler: HookHandler,
    handler_id: Optional[str] = None,
) -> str:
    """Register a hook handler for *event*.

    Parameters
    ----------
    event:
        One of ``"headless:bootstrap"``, ``"headless:wake"``, or
        ``"headless:hint"``.
    handler:
        A sync or async callable that accepts a
        :class:`HeadlessBootstrapHookContext` and mutates it in-place.
    handler_id:
        Optional identifier for this handler.  If not provided a UUID is
        generated.  The ID can be used later with
        :func:`unregister_bootstrap_hook`.

    Returns
    -------
    str
        The ``handler_id`` (generated or provided).
    """
    _validate_event(event)

    if handler_id is None:
        handler_id = str(uuid.uuid4())

    with _registry_lock:
        _hook_registry.setdefault(event, []).append((handler_id, handler))

    logger.debug(
        "[Bootstrap:Hooks] Registered handler %r for event %r",
        handler_id,
        event,
    )
    return handler_id


def unregister_bootstrap_hook(event: str, handler_id: str) -> bool:
    """Remove a previously registered handler.

    Parameters
    ----------
    event:
        The event the handler was registered under.
    handler_id:
        The identifier returned by :func:`register_bootstrap_hook`.

    Returns
    -------
    bool
        ``True`` if the handler was found and removed, ``False`` otherwise.
    """
    _validate_event(event)

    with _registry_lock:
        handlers = _hook_registry.get(event, [])
        for idx, (hid, _) in enumerate(handlers):
            if hid == handler_id:
                handlers.pop(idx)
                logger.debug(
                    "[Bootstrap:Hooks] Unregistered handler %r from event %r",
                    handler_id,
                    event,
                )
                return True
    return False


def trigger_bootstrap_hook(
    event: str,
    context: HeadlessBootstrapHookContext,
) -> HeadlessBootstrapHookContext:
    """Execute all handlers registered for *event*, in order.

    Uses OpenClaw's dual-dispatch pattern: handlers registered for a
    **prefix** event (e.g. ``"headless"``) fire for any event that starts
    with that prefix (e.g. ``"headless:wake"``).  Prefix handlers execute
    first, then exact-match handlers.

    Each handler receives the **same** *context* instance so that mutations
    accumulate.  If a handler raises an exception it is logged as a warning
    and execution continues with the next handler (error-tolerant, matching
    OpenClaw behaviour).

    Parameters
    ----------
    event:
        The event to trigger.
    context:
        The mutable context that handlers will inspect and/or modify.

    Returns
    -------
    HeadlessBootstrapHookContext
        The (possibly mutated) *context*.
    """
    _validate_event(event)

    # Dual-dispatch: prefix handlers + exact handlers (OpenClaw parity)
    handlers = _collect_handlers(event)

    executed = 0
    for handler_id, handler in handlers:
        try:
            result = handler(context)
            # Support async handlers transparently.
            if inspect.isawaitable(result):
                try:
                    loop = asyncio.get_running_loop()
                except RuntimeError:
                    loop = None

                if loop is not None and loop.is_running():
                    # We are inside an already-running event loop.
                    # Run the coroutine in a separate thread to avoid
                    # blocking the event loop (which would deadlock).
                    import concurrent.futures

                    def _run_in_thread() -> None:
                        asyncio.run(result)  # type: ignore[arg-type]

                    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                        future = pool.submit(_run_in_thread)
                        future.result(timeout=30)  # 30s safety timeout
                else:
                    asyncio.run(result)  # type: ignore[arg-type]
            executed += 1
        except Exception:
            logger.warning(
                "[Bootstrap:Hooks] Handler %r for event %r raised an exception",
                handler_id,
                event,
                exc_info=True,
            )

    logger.debug(
        "[Bootstrap:Hooks] Triggered event %r — %d handler(s) executed",
        event,
        executed,
    )
    return context


def clear_all_hooks() -> None:
    """Remove every registered handler across all events.

    Primarily useful in test suites to reset global state between tests.
    """
    with _registry_lock:
        _hook_registry.clear()
    logger.debug("[Bootstrap:Hooks] All hooks cleared")


def list_hooks(event: Optional[str] = None) -> Dict[str, List[str]]:
    """Return the handler IDs currently registered, grouped by event.

    Parameters
    ----------
    event:
        If provided, only return handlers for that event.  If ``None``,
        return handlers for *all* events.

    Returns
    -------
    Dict[str, List[str]]
        A mapping of ``{event: [handler_id, ...]}`` preserving registration
        order.
    """
    with _registry_lock:
        if event is not None:
            _validate_event(event)
            return {
                event: [hid for hid, _ in _hook_registry.get(event, [])]
            }
        return {
            evt: [hid for hid, _ in handlers]
            for evt, handlers in _hook_registry.items()
        }
