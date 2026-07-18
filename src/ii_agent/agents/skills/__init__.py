"""Skill eligibility system — ported from OpenClaw's src/agents/skills/.

This module provides:
- ``SkillMetadata`` / ``SkillInstallSpec`` — type definitions (from types.ts)
- ``parse_frontmatter`` / ``resolve_metadata`` — frontmatter parsing (from frontmatter.ts)
- ``should_include_skill`` — runtime eligibility checks (from config.ts)
"""

from .types import (
    SkillInstallSpec,
    SkillMetadata,
    SkillInvocationPolicy,
    SkillEligibilityContext,
)
from .frontmatter import parse_frontmatter, resolve_metadata, resolve_invocation_policy
from .config import should_include_skill, has_binary

__all__ = [
    "SkillInstallSpec",
    "SkillMetadata",
    "SkillInvocationPolicy",
    "SkillEligibilityContext",
    "parse_frontmatter",
    "resolve_metadata",
    "resolve_invocation_policy",
    "should_include_skill",
    "has_binary",
]
