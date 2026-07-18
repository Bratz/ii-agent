"""Skill type definitions — ported from OpenClaw's src/agents/skills/types.ts.

Mirrors OpenClaw's SkillInstallSpec, OpenClawSkillMetadata,
SkillInvocationPolicy, and SkillEligibilityContext as Python dataclasses.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional


@dataclass
class SkillInstallSpec:
    """Package manager install spec for a skill dependency.

    Ported from OpenClaw ``SkillInstallSpec`` (types.ts:3-17).
    """

    kind: str  # "brew" | "node" | "go" | "uv" | "download"
    id: Optional[str] = None
    label: Optional[str] = None
    bins: Optional[List[str]] = None
    os: Optional[List[str]] = None
    # brew
    formula: Optional[str] = None
    # node / uv
    package: Optional[str] = None
    # go
    module: Optional[str] = None
    # download
    url: Optional[str] = None
    archive: Optional[str] = None
    extract: Optional[bool] = None
    strip_components: Optional[int] = None
    target_dir: Optional[str] = None


@dataclass
class SkillRequirements:
    """Runtime requirements a skill declares.

    Ported from ``OpenClawSkillMetadata.requires`` (types.ts:26-31).
    """

    bins: Optional[List[str]] = None
    any_bins: Optional[List[str]] = None
    env: Optional[List[str]] = None
    config: Optional[List[str]] = None


@dataclass
class SkillMetadata:
    """Metadata parsed from a skill's YAML frontmatter.

    Ported from OpenClaw ``OpenClawSkillMetadata`` (types.ts:19-33).
    """

    always: Optional[bool] = None
    skill_key: Optional[str] = None
    primary_env: Optional[str] = None
    emoji: Optional[str] = None
    homepage: Optional[str] = None
    os: Optional[List[str]] = None
    requires: Optional[SkillRequirements] = None
    install: Optional[List[SkillInstallSpec]] = None


@dataclass
class SkillInvocationPolicy:
    """Controls how a skill may be invoked.

    Ported from OpenClaw ``SkillInvocationPolicy`` (types.ts:35-38).
    """

    user_invocable: bool = True
    disable_model_invocation: bool = False


@dataclass
class SkillEligibilityContext:
    """Runtime context for checking skill eligibility.

    Ported from OpenClaw ``SkillEligibilityContext`` (types.ts:73-80).
    """

    remote_platforms: Optional[List[str]] = None
    has_bin: Optional[Callable[[str], bool]] = None
    has_any_bin: Optional[Callable[[List[str]], bool]] = None
    note: Optional[str] = None


@dataclass
class SkillEntry:
    """A fully resolved skill with parsed frontmatter and metadata.

    Ported from OpenClaw ``SkillEntry`` (types.ts:66-71).
    """

    name: str
    description: Optional[str] = None
    skill_text: str = ""
    frontmatter: Optional[Dict[str, str]] = None
    metadata: Optional[SkillMetadata] = None
    invocation: Optional[SkillInvocationPolicy] = None
    is_enabled: bool = True
    # DB fields
    id: Optional[str] = None
    agent_id: Optional[str] = None
