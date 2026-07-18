"""Background daemon thread that periodically cleans up expired sessions."""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .memory_manager import MemoryManager

logger = logging.getLogger(__name__)


class SessionCleanupDaemon:
    """Runs a daemon thread that marks stale sessions expired and deletes them.

    Usage::

        daemon = SessionCleanupDaemon(memory_manager)
        daemon.start()          # non-blocking
        # ...later...
        daemon.stop()           # optional — daemon thread dies with main
    """

    def __init__(
        self,
        memory_manager: "MemoryManager",
        interval_seconds: int = 3600,
        max_age_hours: int = 24,
    ):
        self._mm = memory_manager
        self._interval = interval_seconds
        self._max_age_hours = max_age_hours
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            logger.warning("SessionCleanupDaemon already running")
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="session-cleanup")
        self._thread.start()
        logger.info(
            "SessionCleanupDaemon started (interval=%ds, max_age=%dh)",
            self._interval,
            self._max_age_hours,
        )

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)
        logger.info("SessionCleanupDaemon stopped")

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                expired_count = self._mm.expire_stale_sessions()
                deleted_count = self._mm.cleanup_expired_sessions()
                if expired_count or deleted_count:
                    logger.info(
                        "Session cleanup: %d expired, %d deleted",
                        expired_count,
                        deleted_count,
                    )
            except Exception:
                logger.exception("Error during session cleanup")
            self._stop_event.wait(self._interval)
