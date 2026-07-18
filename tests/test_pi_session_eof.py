"""Regression check: the stdout reader's EOF sentinel ({"type":"error"}) must
terminate send_prompt immediately instead of falling through to the Unknown
branch and blocking a full timeout period (the duplicate-morning-brief bug).
"""
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.ii_agent.tools.pi.pi_session import PiSession


def _bare_session():
    s = PiSession.__new__(PiSession)
    s._started = True
    s._prompt_counter = 0
    s._response_queues = {}
    import threading
    s._active_prompt_key = None
    s._active_prompt_key_lock = threading.Lock()
    s.workspace_dir = "."
    s.timeout = 5  # would stall 5s per get() if the sentinel were ignored
    s.is_alive = lambda: True
    s._write_command = MagicMock()
    s.on_event = None
    return s


def test_eof_sentinel_fails_fast():
    s = _bare_session()

    # Simulate the reader delivering the EOF sentinel right after the prompt
    # is written: patch _write_command to inject it into the active queue.
    def write_and_inject(cmd):
        if cmd.get("type") == "prompt":
            key = cmd["promptId"]
            s._response_queues[key].put_nowait(
                {"type": "error", "error": "Pi subprocess exited unexpectedly"}
            )
    s._write_command = MagicMock(side_effect=write_and_inject)

    t0 = time.monotonic()
    result = s._send_prompt_locked("do the thing", "", t0)
    elapsed = time.monotonic() - t0

    assert result.error == "Pi subprocess exited unexpectedly"
    assert elapsed < 2, f"sentinel ignored — waited {elapsed:.1f}s (timeout path)"
    assert s._response_queues == {}, "queue not cleaned up"


if __name__ == "__main__":
    test_eof_sentinel_fails_fast()
    print("ok")
