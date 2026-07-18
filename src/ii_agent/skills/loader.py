"""Skill loader — discovers SKILL.md files and builds system prompt section.

OpenClaw equivalent: src/agents/skills/workspace.ts + system-prompt.ts

Flow:
  1. Scan directories for SKILL.md files
  2. Parse YAML frontmatter for name, description, metadata
  3. Filter by eligibility (env vars, binary requirements)
  4. Build system prompt section listing available skills
  5. Agent reads specific SKILL.md files at runtime via read tool

The "Self-Evolving Agent" pattern: agent can write new SKILL.md files
during a session. Those files persist and appear in the NEXT session's
system prompt, so the agent accumulates learned procedures over time.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ── YAML frontmatter parser (no PyYAML dependency required) ──────────

_FRONTMATTER_RE = re.compile(
    r"^---\s*\n(.*?)\n---\s*\n",
    re.DOTALL,
)


def _parse_simple_yaml(text: str) -> Dict[str, Any]:
    """Parse simple YAML key-value pairs (no nested objects).

    Handles: name: value, description: multi-word value, tags arrays.
    For complex metadata, falls back to json if available.
    """
    result: Dict[str, Any] = {}
    current_key = None
    current_list: Optional[List[str]] = None

    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        # List item
        if stripped.startswith("- ") and current_key:
            if current_list is None:
                current_list = []
            current_list.append(stripped[2:].strip().strip("'\""))
            result[current_key] = current_list
            continue

        # Key: value
        if ":" in stripped:
            if current_list is not None:
                current_list = None

            colon_idx = stripped.index(":")
            key = stripped[:colon_idx].strip()
            val = stripped[colon_idx + 1 :].strip()

            if val == "" or val == "|":
                current_key = key
                result[key] = ""
            elif val.startswith("[") and val.endswith("]"):
                # Inline list
                items = [
                    v.strip().strip("'\"")
                    for v in val[1:-1].split(",")
                    if v.strip()
                ]
                result[key] = items
                current_key = key
            elif val.startswith('"') and val.endswith('"'):
                result[key] = val[1:-1]
                current_key = key
            elif val.startswith("'") and val.endswith("'"):
                result[key] = val[1:-1]
                current_key = key
            else:
                result[key] = val
                current_key = key
        elif current_key and result.get(current_key) == "":
            # Multiline continuation
            result[current_key] = stripped

    return result


# ── Skill entry dataclass ────────────────────────────────────────────


@dataclass
class SkillEntry:
    """A discovered skill from a SKILL.md file."""

    name: str
    description: str
    file_path: str  # Absolute path to SKILL.md
    tags: List[str] = field(default_factory=list)
    required_env: List[str] = field(default_factory=list)
    required_bins: List[str] = field(default_factory=list)
    emoji: str = ""
    source: str = "workspace"  # workspace | user | bundled

    @property
    def is_eligible(self) -> bool:
        """Check if all requirements are met for this skill."""
        # Check environment variables
        for env_var in self.required_env:
            if not os.environ.get(env_var):
                return False
        # Check binary availability (basic PATH check)
        for binary in self.required_bins:
            if not _binary_exists(binary):
                return False
        return True


def _binary_exists(name: str) -> bool:
    """Check if a binary exists on PATH."""
    import shutil
    return shutil.which(name) is not None


# ── Skill loading ────────────────────────────────────────────────────


def load_skills(
    workspace_dir: Optional[str] = None,
    extra_dirs: Optional[List[str]] = None,
) -> List[SkillEntry]:
    """Discover all SKILL.md files and return eligible SkillEntry objects.

    Scan order (highest precedence wins — later entries override earlier
    ones with the same name):
      1. Bundled skills (package-level)
      2. Extra directories (from config)
      3. User-level: ~/.ii-agent/skills/
      4. Workspace-level: <workspace_dir>/skills/
    """
    skills_by_name: Dict[str, SkillEntry] = {}

    # 1. Bundled skills (in the package's skills/ directory)
    package_skills_dir = Path(__file__).resolve().parent.parent.parent.parent / "skills"
    _scan_directory(package_skills_dir, skills_by_name, source="bundled")

    # 2. Extra directories
    if extra_dirs:
        for d in extra_dirs:
            _scan_directory(Path(d), skills_by_name, source="extra")

    # 3. User-level
    user_skills_dir = Path.home() / ".ii-agent" / "skills"
    _scan_directory(user_skills_dir, skills_by_name, source="user")

    # 4. Workspace-level (highest precedence)
    if workspace_dir:
        ws_skills_dir = Path(workspace_dir) / "skills"
        _scan_directory(ws_skills_dir, skills_by_name, source="workspace")

    # Filter by eligibility
    eligible = [s for s in skills_by_name.values() if s.is_eligible]
    ineligible = [s for s in skills_by_name.values() if not s.is_eligible]

    if ineligible:
        logger.info(
            "Filtered out %d ineligible skills: %s",
            len(ineligible),
            ", ".join(s.name for s in ineligible),
        )

    logger.info("Loaded %d eligible skills from %d total", len(eligible), len(skills_by_name))
    return eligible


def _scan_directory(
    directory: Path,
    skills_by_name: Dict[str, SkillEntry],
    source: str,
) -> None:
    """Scan a directory for SKILL.md files."""
    if not directory.exists() or not directory.is_dir():
        return

    # Pattern 1: skills/<name>/SKILL.md (subdirectory per skill)
    for subdir in sorted(directory.iterdir()):
        if subdir.is_dir():
            skill_file = subdir / "SKILL.md"
            if skill_file.exists():
                entry = _parse_skill_file(skill_file, source)
                if entry:
                    skills_by_name[entry.name] = entry

    # Pattern 2: skills/<name>.md (flat file)
    for md_file in sorted(directory.glob("*.md")):
        if md_file.name == "README.md":
            continue
        entry = _parse_skill_file(md_file, source)
        if entry:
            skills_by_name[entry.name] = entry


def _parse_skill_file(file_path: Path, source: str) -> Optional[SkillEntry]:
    """Parse a SKILL.md file into a SkillEntry."""
    try:
        text = file_path.read_text(encoding="utf-8")
    except Exception as e:
        logger.warning("Cannot read skill file %s: %s", file_path, e)
        return None

    # Parse frontmatter
    match = _FRONTMATTER_RE.match(text)
    if not match:
        logger.debug("No frontmatter in %s — skipping", file_path)
        return None

    frontmatter = _parse_simple_yaml(match.group(1))

    name = frontmatter.get("name", file_path.stem)
    description = frontmatter.get("description", "")

    # Extract metadata (may be nested under 'metadata.openclaw')
    tags = []
    required_env: List[str] = []
    required_bins: List[str] = []
    emoji = ""

    metadata = frontmatter.get("metadata", "")
    if isinstance(metadata, str):
        # Try to parse as JSON (for nested metadata blocks)
        try:
            import json
            metadata = json.loads(metadata)
        except (json.JSONDecodeError, ValueError):
            metadata = {}

    if isinstance(metadata, dict):
        openclaw = metadata.get("openclaw", metadata)
        if isinstance(openclaw, dict):
            emoji = openclaw.get("emoji", "")
            requires = openclaw.get("requires", {})
            if isinstance(requires, dict):
                required_env = requires.get("env", [])
                required_bins = requires.get("bins", [])
            tags_val = openclaw.get("tags", [])
            if isinstance(tags_val, list):
                tags = tags_val

    # Also check top-level tags
    if not tags:
        top_tags = frontmatter.get("tags", [])
        if isinstance(top_tags, list):
            tags = top_tags

    return SkillEntry(
        name=name,
        description=description,
        file_path=str(file_path.resolve()),
        tags=tags,
        required_env=required_env if isinstance(required_env, list) else [],
        required_bins=required_bins if isinstance(required_bins, list) else [],
        emoji=emoji,
        source=source,
    )


# ── System prompt builder ────────────────────────────────────────────


def build_skills_prompt(skills: List[SkillEntry]) -> str:
    """Build the system prompt section listing available filesystem skills.

    OpenClaw equivalent: buildSkillsSection() in system-prompt.ts.

    LAZY LOADING: Only name + description go into the prompt.  The agent
    calls ``read_skill(name=...)`` at runtime to load the full SKILL.md
    content on demand.  This keeps the prompt compact and supports 50-150
    skills per agent without blowing the context window.
    """
    if not skills:
        return ""

    lines = [
        "",
        "## Skills (mandatory)",
        "",
        "Before replying: scan <available_skills> <description> entries.",
        "- If exactly one skill clearly applies: call `read_skill(name=...)` to load its full instructions, then follow them.",
        "- If multiple could apply: choose the most specific one, then read and follow it.",
        "- If none clearly apply: do not call read_skill.",
        "Constraints: never read more than one skill up front; only read after selecting.",
        "",
        "<available_skills>",
    ]

    for skill in skills:
        emoji_prefix = f"{skill.emoji} " if skill.emoji else ""
        desc = skill.description or "(no description)"
        lines.append(f"  <skill>")
        lines.append(f"    <name>{emoji_prefix}{skill.name}</name>")
        lines.append(f"    <description>{desc}</description>")
        lines.append(f"  </skill>")

    lines.append("</available_skills>")
    lines.append("")

    return "\n".join(lines)


# ── Utility ──────────────────────────────────────────────────────────


def get_skill_path(skill_name: str, workspace_dir: Optional[str] = None) -> Optional[str]:
    """Get the file path for a named skill."""
    skills = load_skills(workspace_dir=workspace_dir)
    for skill in skills:
        if skill.name == skill_name:
            return skill.file_path
    return None
