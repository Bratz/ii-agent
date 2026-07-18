"""Headed login helper for a named browser profile.

Opens a visible Chromium window against the profile's persistent user-data-dir
and waits for the user to close it. Chromium flushes cookies / localStorage /
IndexedDB on exit, so when this script returns the session is seeded and
subsequent headless runs against the same profile are authenticated.

Usage:
    python scripts/browser_login.py <profile-name> [--url START_URL]
                                     [--keep-open-after-close]

We deliberately do NOT use `async with async_playwright()` — on Ctrl+C the
context manager's cleanup can hang while Chromium is still shutting down.
Instead we start playwright explicitly and stop it in a finally block.
"""

from __future__ import annotations

import argparse
import asyncio
import signal
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.ii_agent.browser import profiles as profile_registry  # noqa: E402


async def _run(profile_name: str, url: str | None) -> int:
    try:
        profile = profile_registry.get(profile_name)
    except profile_registry.ProfileNotFoundError:
        print(f"Error: profile {profile_name!r} not found", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    # Import lazily so the CLI layer (--help, missing-profile errors) works
    # even if Playwright isn't installed in the current venv.
    from playwright.async_api import async_playwright

    pw = await async_playwright().start()
    context = None
    try:
        context = await pw.chromium.launch_persistent_context(
            user_data_dir=str(profile.user_data_dir),
            headless=False,
            viewport=None,
        )

        # Use the first page Chromium opens (persistent contexts always
        # start with one) rather than creating a new tab — feels more natural.
        page = context.pages[0] if context.pages else await context.new_page()
        if url:
            try:
                await page.goto(url)
            except Exception as exc:
                print(f"Warning: initial navigation failed: {exc}", file=sys.stderr)

        state_path = profile.user_data_dir.parent / "storage_state.json"
        print(
            f"Logging in to profile {profile_name!r}. Complete your login in "
            f"the browser, then close the window."
        )
        print(f"Storage state will be saved to {state_path} (updated every 3s while open).")

        closed = asyncio.Event()
        context.on("close", lambda _ctx: closed.set())

        # Periodically dump storage_state while the context is live. BaNCS
        # (and most banking apps) issue pure session cookies (expires=0) that
        # die on context close — exporting on a close-event is already too
        # late because the context is gone. Periodic dump lets us capture the
        # latest state while the context is still valid. On context close we
        # just stop; the most recent snapshot is already on disk.
        async def _periodic_save() -> None:
            last_cookie_count = -1
            while not closed.is_set():
                try:
                    # storage_state() returns a dict AND can write to a file.
                    # We use the dict to detect changes (avoid spurious writes).
                    state = await context.storage_state()
                    if isinstance(state, dict):
                        n = len(state.get("cookies") or [])
                        if n != last_cookie_count:
                            state_path.parent.mkdir(parents=True, exist_ok=True)
                            import json as _json
                            state_path.write_text(
                                _json.dumps(state, indent=2), encoding="utf-8"
                            )
                            last_cookie_count = n
                            print(f"  saved storage_state ({n} cookies)")
                except Exception:
                    # Context likely closing mid-save; next loop iteration will exit.
                    pass
                try:
                    await asyncio.sleep(3.0)
                except asyncio.CancelledError:
                    return

        # Belt-and-braces: also watch for "all pages closed" which is how a
        # user typically exits by clicking the X on the last tab.
        async def _watch_pages() -> None:
            while not closed.is_set():
                try:
                    if not context.pages:
                        closed.set()
                        return
                except Exception:
                    closed.set()
                    return
                await asyncio.sleep(0.5)

        saver = asyncio.create_task(_periodic_save())
        watcher = asyncio.create_task(_watch_pages())
        try:
            await closed.wait()
        finally:
            for task in (saver, watcher):
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass

        print("Browser closed. Cookies saved.")
        return 0
    finally:
        if context is not None:
            try:
                await context.close()
            except Exception:
                pass
        try:
            await pw.stop()
        except Exception:
            pass
        # Windows-specific: Playwright sometimes leaves Chromium subprocesses
        # alive after pw.stop() on persistent-context mode. Sweep anything
        # still running under this user-data-dir. Only matches processes whose
        # command line includes our specific user_data_dir path, so we don't
        # accidentally kill the user's other Chromium instances.
        try:
            import platform, subprocess
            if platform.system() == "Windows":
                udd = str(profile.user_data_dir).replace("\\", "\\\\")
                ps = (
                    "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
                    f"Where-Object {{ $_.CommandLine -like '*{udd}*' }} | "
                    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
                )
                subprocess.run(
                    ["powershell", "-NoProfile", "-Command", ps],
                    capture_output=True,
                    timeout=10,
                )
        except Exception:
            pass


def _install_sigint_handler(loop: asyncio.AbstractEventLoop, stop: asyncio.Event) -> None:
    def _handler(*_):
        stop.set()

    try:
        loop.add_signal_handler(signal.SIGINT, _handler)
    except NotImplementedError:
        # Windows: SIGINT is delivered as KeyboardInterrupt, handled in main().
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="browser_login",
        description="Open a headed Chromium against a named profile for manual login.",
    )
    parser.add_argument("profile", help="Name of an existing browser profile.")
    parser.add_argument("--url", default=None, help="Optional start URL.")
    parser.add_argument(
        "--keep-open-after-close",
        action="store_true",
        help="(reserved for future use; currently a no-op)",
    )
    args = parser.parse_args(argv)

    try:
        return asyncio.run(_run(args.profile, args.url))
    except KeyboardInterrupt:
        print("\nInterrupted. Browser closed.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
