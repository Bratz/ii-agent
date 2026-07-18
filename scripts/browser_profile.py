"""CLI wrapper for browser profile management.

Thin argparse front-end over src.ii_agent.browser.profiles. Subcommands:

    create <name> [--color HEX]
    list
    delete <name> [--yes]
    reset  <name> [--yes]

Exit codes:
    0 success
    2 validation / not-found / already-exists

Output is intentionally machine-readable where reasonable (JSON for create,
tab-separated table for list).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Make `src.ii_agent...` importable when run directly from the repo root.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.ii_agent.browser import profiles as profile_registry  # noqa: E402


def _print_err(msg: str) -> None:
    print(msg, file=sys.stderr)


def _confirm(prompt: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    try:
        resp = input(prompt).strip().lower()
    except EOFError:
        return False
    return resp in ("y", "yes")


def cmd_create(args: argparse.Namespace) -> int:
    try:
        info = profile_registry.create(args.name, color=args.color)
    except profile_registry.ProfileExistsError:
        _print_err(f"Error: profile {args.name!r} already exists")
        return 2
    except ValueError as exc:
        _print_err(f"Error: {exc}")
        return 2

    payload = {
        "name": info.name,
        "user_data_dir": str(info.user_data_dir),
        "created_at": info.created_at,
    }
    if info.color is not None:
        payload["color"] = info.color
    print(json.dumps(payload))
    return 0


def cmd_list(_: argparse.Namespace) -> int:
    items = profile_registry.list_profiles()
    if not items:
        return 0
    print("NAME\tCREATED\tPATH")
    for info in items:
        print(f"{info.name}\t{info.created_at}\t{info.user_data_dir}")
    return 0


def cmd_delete(args: argparse.Namespace) -> int:
    try:
        # Pre-check so we can emit a clean error before prompting.
        profile_registry.get(args.name)
    except profile_registry.ProfileNotFoundError:
        _print_err(f"Error: profile {args.name!r} not found")
        return 2
    except ValueError as exc:
        _print_err(f"Error: {exc}")
        return 2

    if not _confirm(f"Delete profile {args.name!r}? (y/N): ", args.yes):
        _print_err("Aborted.")
        return 2

    try:
        trash_path = profile_registry.delete(args.name)
    except profile_registry.ProfileNotFoundError:
        _print_err(f"Error: profile {args.name!r} not found")
        return 2

    print(f"deleted {args.name!r} -> {trash_path}")
    return 0


def cmd_reset(args: argparse.Namespace) -> int:
    try:
        existing = profile_registry.get(args.name)
    except profile_registry.ProfileNotFoundError:
        _print_err(f"Error: profile {args.name!r} not found")
        return 2
    except ValueError as exc:
        _print_err(f"Error: {exc}")
        return 2

    color = existing.color
    if not _confirm(
        f"Reset profile {args.name!r} (delete + re-create)? (y/N): ", args.yes
    ):
        _print_err("Aborted.")
        return 2

    trash_path = profile_registry.delete(args.name)
    info = profile_registry.create(args.name, color=color)
    payload = {
        "name": info.name,
        "user_data_dir": str(info.user_data_dir),
        "created_at": info.created_at,
        "previous_trash_path": str(trash_path),
    }
    if info.color is not None:
        payload["color"] = info.color
    print(json.dumps(payload))
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="browser_profile",
        description="Manage named persistent browser profiles.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="Create a new profile.")
    p_create.add_argument("name")
    p_create.add_argument("--color", default=None, help="Optional UI color hex.")
    p_create.set_defaults(func=cmd_create)

    p_list = sub.add_parser("list", help="List registered profiles.")
    p_list.set_defaults(func=cmd_list)

    p_delete = sub.add_parser("delete", help="Delete a profile (move to .trash).")
    p_delete.add_argument("name")
    p_delete.add_argument("--yes", action="store_true", help="Skip confirmation.")
    p_delete.set_defaults(func=cmd_delete)

    p_reset = sub.add_parser(
        "reset", help="Delete and re-create the profile with the same color."
    )
    p_reset.add_argument("name")
    p_reset.add_argument("--yes", action="store_true", help="Skip confirmation.")
    p_reset.set_defaults(func=cmd_reset)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
