import logging
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)

# MEMORY.md template — written on first workspace init
_MEMORY_MD_TEMPLATE = "<!-- Persistent agent scratchpad — survives across sessions -->\n"

# Safety caps for file reads
_MAX_MEMORY_CHARS = 50_000  # MEMORY.md scratchpad
_MAX_BOOTSTRAP_FILE_CHARS = 20_000  # Per-bootstrap file (matches agent_builder.py)

# Bootstrap file key → filename mapping (matches _BOOTSTRAP_FILE_LABELS in agent_builder.py)
_BOOTSTRAP_FILE_MAP = {
    "user_md": "USER.md",
    "bootstrap_md": "BOOTSTRAP.md",
    "heartbeat_md": "HEARTBEAT.md",
    "agents_md": "AGENTS.md",
    "tools_md": "TOOLS.md",
}


class WorkspaceManager:
    root: Path

    def __init__(self, root: Path, container_workspace: Optional[Path] = None):
        self.root = root.absolute()
        self.container_workspace = container_workspace

    def workspace_path(self, path: Path | str) -> Path:
        """Given a path, possibly in a container workspace, return the absolute local path."""
        path = Path(path)
        if not path.is_absolute():
            return self.root / path
        if self.container_workspace and path.is_relative_to(self.container_workspace):
            return self.root / path.relative_to(self.container_workspace)
        return path

    def container_path(self, path: Path | str) -> Path:
        """Given a path, possibly in the local workspace, return the absolute container path.
        If there is no container workspace, return the absolute local path.
        """
        path = Path(path)
        if not path.is_absolute():
            if self.container_workspace:
                return self.container_workspace / path
            else:
                return self.root / path
        if self.container_workspace and path.is_relative_to(self.root):
            return self.container_workspace / path.relative_to(self.root)
        return path

    def relative_path(self, path: Path | str) -> Path:
        """Given a path, return the relative path from the workspace root.
        If the path is not under the workspace root, returns the absolute path.
        """
        path = Path(path)
        abs_path = self.workspace_path(path)
        try:
            return abs_path.relative_to(self.root.absolute())
        except ValueError:
            return abs_path

    # ------------------------------------------------------------------
    # Workspace initialisation (ported from OpenClaw's workspace init)
    # ------------------------------------------------------------------

    def init_workspace(self) -> None:
        """Create workspace directory structure on first run.

        Idempotent — safe to call on every session start.
        Creates:
          - {root}/                   workspace root
          - {root}/memory/            daily memory files (P1)
          - {root}/MEMORY.md          persistent scratchpad
        """
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "memory").mkdir(exist_ok=True)

        memory_md = self.root / "MEMORY.md"
        if not memory_md.exists():
            memory_md.write_text(_MEMORY_MD_TEMPLATE, encoding="utf-8")
            logger.info("Created MEMORY.md in %s", self.root)

    # ------------------------------------------------------------------
    # MEMORY.md — persistent scratchpad (OpenClaw pattern)
    # ------------------------------------------------------------------

    def load_memory_md(self) -> str:
        """Read MEMORY.md from workspace root.

        Returns the file content (capped at _MAX_MEMORY_CHARS), or empty
        string if the file doesn't exist.
        """
        memory_md = self.root / "MEMORY.md"
        if memory_md.exists():
            try:
                return memory_md.read_text(encoding="utf-8")[:_MAX_MEMORY_CHARS]
            except OSError as e:
                logger.warning("Failed to read MEMORY.md: %s", e)
        return ""

    def save_memory_md(self, content: str) -> None:
        """Write MEMORY.md to workspace root. Creates file if needed."""
        memory_md = self.root / "MEMORY.md"
        try:
            memory_md.write_text(content, encoding="utf-8")
        except OSError as e:
            logger.warning("Failed to write MEMORY.md: %s", e)

    # ------------------------------------------------------------------
    # Bootstrap files — load from workspace disk
    # ------------------------------------------------------------------

    def load_bootstrap_files(self) -> Dict[str, str]:
        """Load bootstrap .md files from workspace root if they exist on disk.

        Returns dict with keys matching ``_BOOTSTRAP_FILE_LABELS`` in
        ``agent_builder.py``: user_md, bootstrap_md, heartbeat_md,
        agents_md, tools_md.

        Only files that exist on disk are included. Each file is capped at
        ``_MAX_BOOTSTRAP_FILE_CHARS`` characters.
        """
        result: Dict[str, str] = {}
        for key, filename in _BOOTSTRAP_FILE_MAP.items():
            filepath = self.root / filename
            if filepath.exists():
                try:
                    result[key] = filepath.read_text(
                        encoding="utf-8"
                    )[:_MAX_BOOTSTRAP_FILE_CHARS]
                except OSError as e:
                    logger.warning("Failed to read %s: %s", filename, e)
        return result
