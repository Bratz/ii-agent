"""Named persistent browser profile registry.

Pure disk I/O backed by a single JSON file at ~/.ii-agent/browser/profiles.json.
No Playwright imports — this module is independently testable.

Storage layout:

    ~/.ii-agent/browser/
    ├── profiles.json                       <- registry
    ├── <profile-name>/
    │   └── user-data/                      <- Chrome user-data-dir
    └── .trash/
        └── <profile-name>-<iso-ts>/        <- deleted profiles, recoverable

The registry file uses atomic writes (tmp + os.replace) so a crashed write
cannot corrupt the file.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_REGISTRY_VERSION = 1


class ProfileExistsError(Exception):
    """Raised when attempting to create a profile whose name is already taken."""


class ProfileNotFoundError(Exception):
    """Raised when a lookup or delete targets an unknown profile name."""


@dataclass
class ProfileInfo:
    name: str
    user_data_dir: Path
    created_at: str  # ISO 8601 UTC
    color: Optional[str] = None


def root_dir() -> Path:
    """Return ~/.ii-agent/browser. Overridden via monkeypatch in tests."""
    return Path.home() / ".ii-agent" / "browser"


def _registry_path() -> Path:
    return root_dir() / "profiles.json"


def _trash_dir() -> Path:
    return root_dir() / ".trash"


def _validate_name(name: str) -> None:
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise ValueError(
            f"Invalid profile name {name!r}: must be 1-64 chars, "
            f"alphanumerics plus '-' and '_' only."
        )


def _load_registry() -> dict:
    path = _registry_path()
    if not path.exists():
        return {"version": _REGISTRY_VERSION, "profiles": {}}
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    # Forward-compat defensive defaults
    data.setdefault("version", _REGISTRY_VERSION)
    data.setdefault("profiles", {})
    return data


def _save_registry(data: dict) -> None:
    path = _registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def _to_info(entry: dict) -> ProfileInfo:
    return ProfileInfo(
        name=entry["name"],
        user_data_dir=Path(entry["user_data_dir"]),
        created_at=entry["created_at"],
        color=entry.get("color"),
    )


def _from_info(info: ProfileInfo) -> dict:
    d = asdict(info)
    d["user_data_dir"] = str(info.user_data_dir)
    return d


def create(name: str, color: Optional[str] = None) -> ProfileInfo:
    """Create a new profile. Raises ProfileExistsError if name collides.
    Creates the user-data-dir directory. Will NOT overwrite an existing
    profile; caller uses get() to check."""
    _validate_name(name)
    data = _load_registry()
    if name in data["profiles"]:
        raise ProfileExistsError(f"Profile {name!r} already exists")

    user_data_dir = root_dir() / name / "user-data"
    user_data_dir.mkdir(parents=True, exist_ok=True)

    info = ProfileInfo(
        name=name,
        user_data_dir=user_data_dir,
        created_at=datetime.now(timezone.utc).isoformat(),
        color=color,
    )
    data["profiles"][name] = _from_info(info)
    _save_registry(data)
    return info


def get(name: str) -> ProfileInfo:
    """Return ProfileInfo for the named profile. Raises ProfileNotFoundError."""
    _validate_name(name)
    data = _load_registry()
    entry = data["profiles"].get(name)
    if entry is None:
        raise ProfileNotFoundError(f"Profile {name!r} not found")
    return _to_info(entry)


def list_profiles() -> list[ProfileInfo]:
    """Return all registered profiles sorted by name."""
    data = _load_registry()
    return [_to_info(e) for _, e in sorted(data["profiles"].items())]


def delete(name: str) -> Path:
    """Move user_data_dir to ~/.ii-agent/browser/.trash/<name>-<iso-ts>/
    and remove from registry. Returns the trash path."""
    _validate_name(name)
    data = _load_registry()
    entry = data["profiles"].get(name)
    if entry is None:
        raise ProfileNotFoundError(f"Profile {name!r} not found")

    user_data_dir = Path(entry["user_data_dir"])
    # Filesystem-safe timestamp (no colons — Windows rejects them in paths)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    trash_root = _trash_dir()
    trash_root.mkdir(parents=True, exist_ok=True)
    trash_path = trash_root / f"{name}-{ts}"

    if user_data_dir.exists():
        shutil.move(str(user_data_dir), str(trash_path))
        # Clean up the now-empty parent <root>/<name>/ dir if empty
        parent = user_data_dir.parent
        try:
            if parent.exists() and not any(parent.iterdir()):
                parent.rmdir()
        except OSError:
            pass
    else:
        # Registry had an entry but the dir was already gone; still record trash path.
        trash_path.mkdir(parents=True, exist_ok=True)

    del data["profiles"][name]
    _save_registry(data)
    return trash_path
