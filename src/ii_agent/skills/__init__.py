"""Skill loader — scans skills/ directory and injects into system prompt.

OpenClaw-equivalent: src/agents/skills/workspace.ts
Pattern: Skills are Markdown files with YAML frontmatter. They are NOT
executable tools — they are teaching documents that the agent reads and
follows using its existing tools.

Directory scan order (highest precedence wins):
  1. <workspace>/skills/       (project-level skills)
  2. ~/.ii-agent/skills/       (user-level skills)
  3. <package>/skills/         (bundled skills)
"""

from src.ii_agent.skills.loader import (
    SkillEntry,
    load_skills,
    build_skills_prompt,
    get_skill_path,
)

__all__ = [
    "SkillEntry",
    "load_skills",
    "build_skills_prompt",
    "get_skill_path",
]
