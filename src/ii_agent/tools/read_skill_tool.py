"""read_skill — Lazy-loading tool for on-demand skill retrieval.

Implements the OpenClaw pattern where the system prompt only lists skill
names + descriptions (lightweight catalog), and the agent calls `read_skill`
at runtime to fetch the full skill instructions when needed.

This avoids dumping every skill's full text into the prompt, saving context
window budget and supporting 50-150 skills per agent.

Two backends:
  1. **Database skills** (PgSkill) — the primary store.  Agent's skills are
     stored per-agent in the ``spinedb.skill`` table.  The tool fetches
     ``skill_text`` by name from the agent's skill list.
  2. **Filesystem skills** (SKILL.md) — fallback for workspace-level skills.
     Reads the file content from the path recorded during discovery.

Usage by the LLM:
    read_skill(name="bancs-dashboard")
    → Returns the full skill instructions markdown
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.ii_agent.llm.message_history import MessageHistory
from src.ii_agent.tools.base import LLMTool, ToolImplOutput, ToolInputSchema

logger = logging.getLogger(__name__)

# Limits (matching OpenClaw: 256KB max per skill file)
_MAX_SKILL_CHARS = 256_000


class ReadSkillTool(LLMTool):
    """Fetch the full instructions for a named skill.

    The system prompt lists available skills with names and descriptions only.
    When the agent decides a skill applies, it calls this tool to load
    the full instructions — matching OpenClaw's lazy-read pattern.
    """

    name = "read_skill"
    description = (
        "Read the full instructions for a named skill. "
        "The system prompt lists available skills (name + description). "
        "Call this tool BEFORE acting on a user request that matches a skill. "
        "Returns the complete skill instructions markdown."
    )
    input_schema: ToolInputSchema = {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": (
                    "The skill name to read (from the <available_skills> list)."
                ),
            },
        },
        "required": ["name"],
        "additionalProperties": False,
    }

    # Sentinel for tool discovery
    IS_READ_SKILL_TOOL = True

    def __init__(
        self,
        *,
        db_skills: Optional[List[Dict[str, Any]]] = None,
        filesystem_skills: Optional[List[Any]] = None,
    ):
        """Initialize with skill catalogs.

        Args:
            db_skills: List of skill dicts from PgSkill (with keys:
                name, description, skill_text, is_enabled, metadata).
                These are the agent's DB-stored skills.
            filesystem_skills: List of SkillEntry objects from
                skills/loader.py (filesystem-discovered skills).
        """
        # Build lookup indexes
        self._db_index: Dict[str, Dict[str, Any]] = {}
        if db_skills:
            for s in db_skills:
                if s.get("is_enabled", True):
                    self._db_index[s["name"].lower()] = s

        self._fs_index: Dict[str, Any] = {}
        if filesystem_skills:
            for s in filesystem_skills:
                self._fs_index[s.name.lower()] = s

        logger.info(
            "ReadSkillTool initialized: %d DB skills, %d filesystem skills",
            len(self._db_index),
            len(self._fs_index),
        )

    def get_tool_start_message(self, tool_input: ToolInputSchema) -> str:
        return f"Reading skill: {tool_input.get('name', '?')}"

    def run_impl(
        self,
        tool_input: dict[str, Any],
        message_history: Optional[MessageHistory] = None,
    ) -> ToolImplOutput:
        raw_name = tool_input.get("name", "")

        # Normalize skill name: spaces -> hyphens, underscores -> hyphens, lowercase
        normalized = raw_name.strip().lower().replace(' ', '-').replace('_', '-')
        if normalized != raw_name.strip().lower():
            logger.info("Normalized skill name: '%s' -> '%s'", raw_name, normalized)
        lookup_key = normalized

        # 1. Try DB skills first (primary store)
        if lookup_key in self._db_index:
            skill = self._db_index[lookup_key]
            skill_text = skill.get("skill_text", "")
            if skill_text:
                truncated = skill_text[:_MAX_SKILL_CHARS]
                return ToolImplOutput(
                    tool_output=truncated,
                    tool_result_message=f"Loaded DB skill '{lookup_key}' ({len(truncated)} chars)",
                )

        # 2. Try filesystem skills (fallback)
        if lookup_key in self._fs_index:
            fs_skill = self._fs_index[lookup_key]
            file_path = fs_skill.file_path
            try:
                content = Path(file_path).read_text(encoding="utf-8")
                truncated = content[:_MAX_SKILL_CHARS]
                return ToolImplOutput(
                    tool_output=truncated,
                    tool_result_message=f"Loaded filesystem skill '{lookup_key}' from {file_path} ({len(truncated)} chars)",
                )
            except Exception as e:
                logger.warning("Cannot read skill file %s: %s", file_path, e)
                return ToolImplOutput(
                    tool_output=f"Error reading skill '{lookup_key}': {e}",
                    tool_result_message=f"Failed to read skill '{lookup_key}'",
                )

        # 3. Not found — list available skills
        all_names = sorted(set(
            list(self._db_index.keys()) + list(self._fs_index.keys())
        ))
        return ToolImplOutput(
            tool_output=(
                f"Skill '{lookup_key}' not found. "
                f"Available skills: {', '.join(all_names) if all_names else '(none)'}"
            ),
            tool_result_message=f"Skill '{lookup_key}' not found",
        )

    def list_available(self) -> List[Dict[str, str]]:
        """Return lightweight catalog of all available skills (for prompt injection).

        Returns list of {name, description, source} dicts.
        """
        catalog: Dict[str, Dict[str, str]] = {}

        # Filesystem skills first (lower precedence)
        for key, fs_skill in self._fs_index.items():
            catalog[key] = {
                "name": fs_skill.name,
                "description": fs_skill.description or "",
                "source": f"filesystem:{fs_skill.file_path}",
            }

        # DB skills override (higher precedence)
        for key, db_skill in self._db_index.items():
            # Skip skills with disable_model_invocation (only available via /slash)
            _inv = db_skill.get("invocation_policy") or {}
            if isinstance(_inv, dict) and _inv.get("disable_model_invocation"):
                continue
            catalog[key] = {
                "name": db_skill["name"],
                "description": db_skill.get("description", ""),
                "source": "database",
            }

        return list(catalog.values())
