"""Skill eligibility checking — ported from OpenClaw's src/agents/skills/config.ts.

Provides ``should_include_skill()`` which evaluates whether a skill should
be included for a given agent based on:
- OS platform matching
- Required binary availability
- Required environment variables
- Required config paths
- Always-include flag

Adapted from OpenClaw's ``shouldIncludeSkill`` + ``evaluateRuntimeEligibility``.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
from typing import Any, Callable, Dict, List, Optional

from .types import SkillEligibilityContext, SkillEntry, SkillMetadata

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Platform helpers — ported from shared/config-eval.ts
# ---------------------------------------------------------------------------

def resolve_runtime_platform() -> str:
    """Return the current OS platform in OpenClaw's format.

    Ported from ``resolveRuntimePlatform`` (config-eval.ts).
    Maps Python's ``platform.system()`` to OpenClaw's os names:
    darwin, linux, windows.
    """
    system = platform.system().lower()
    if system == "darwin":
        return "darwin"
    if system == "linux":
        return "linux"
    if system in ("windows", "win32"):
        return "windows"
    return system


def has_binary(bin_name: str) -> bool:
    """Check if a binary is available on PATH.

    Ported from ``hasBinary`` (config-eval.ts).
    """
    return shutil.which(bin_name) is not None


def has_any_binary(bin_names: List[str]) -> bool:
    """Check if ANY of the listed binaries is available."""
    return any(has_binary(b) for b in bin_names)


def has_env_var(env_name: str) -> bool:
    """Check if an environment variable is set and non-empty."""
    val = os.environ.get(env_name, "")
    return bool(val.strip())


# ---------------------------------------------------------------------------
# Core eligibility evaluation — ported from config-eval.ts
# ---------------------------------------------------------------------------

def evaluate_runtime_eligibility(
    *,
    os_filter: Optional[List[str]] = None,
    remote_platforms: Optional[List[str]] = None,
    always: Optional[bool] = None,
    requires: Optional[Any] = None,
    has_bin_fn: Callable[[str], bool] = has_binary,
    has_remote_bin: Optional[Callable[[str], bool]] = None,
    has_any_remote_bin: Optional[Callable[[List[str]], bool]] = None,
    has_env_fn: Callable[[str], bool] = has_env_var,
    is_config_path_truthy: Optional[Callable[[str], bool]] = None,
) -> bool:
    """Evaluate whether a skill's runtime requirements are met.

    Ported from ``evaluateRuntimeEligibility`` (config-eval.ts).

    Returns True if the skill should be included.
    """
    # 1. Always-include skills bypass all checks
    if always:
        return True

    # 2. OS platform check
    if os_filter:
        current_platform = resolve_runtime_platform()
        platforms_to_check = list(os_filter)
        if remote_platforms:
            platforms_to_check.extend(remote_platforms)

        if current_platform not in [p.lower() for p in platforms_to_check]:
            return False

    # 3. Requirements checks
    if requires is None:
        return True

    # 3a. Required binaries (ALL must be present)
    if hasattr(requires, "bins") and requires.bins:
        for bin_name in requires.bins:
            local_ok = has_bin_fn(bin_name)
            remote_ok = has_remote_bin(bin_name) if has_remote_bin else False
            if not local_ok and not remote_ok:
                return False

    # 3b. Any-bins (at least ONE must be present)
    if hasattr(requires, "any_bins") and requires.any_bins:
        local_ok = any(has_bin_fn(b) for b in requires.any_bins)
        remote_ok = (
            has_any_remote_bin(requires.any_bins) if has_any_remote_bin else False
        )
        if not local_ok and not remote_ok:
            return False

    # 3c. Required environment variables (ALL must be set)
    if hasattr(requires, "env") and requires.env:
        for env_name in requires.env:
            if not has_env_fn(env_name):
                return False

    # 3d. Required config paths (ALL must be truthy)
    if hasattr(requires, "config") and requires.config and is_config_path_truthy:
        for config_path in requires.config:
            if not is_config_path_truthy(config_path):
                return False

    return True


# ---------------------------------------------------------------------------
# Main entry point — ported from config.ts:70-102
# ---------------------------------------------------------------------------

def should_include_skill(
    entry: SkillEntry,
    *,
    eligibility: Optional[SkillEligibilityContext] = None,
    config: Optional[Dict[str, Any]] = None,
) -> bool:
    """Determine whether a skill should be included for an agent.

    Ported from OpenClaw ``shouldIncludeSkill`` (config.ts:70-102).

    Args:
        entry: The skill entry with metadata.
        eligibility: Optional remote eligibility context.
        config: Optional agent/app config dict.

    Returns:
        True if the skill should be included.
    """
    # 1. Check explicit enabled flag
    if not entry.is_enabled:
        return False

    # 2. Check config-level disable
    if config:
        skill_key = entry.metadata.skill_key if entry.metadata else entry.name
        skill_config = config.get("skills", {}).get(skill_key, {})
        if isinstance(skill_config, dict) and skill_config.get("enabled") is False:
            return False

    # 3. Evaluate runtime eligibility
    metadata = entry.metadata
    if metadata is None:
        return True  # No metadata = no restrictions

    return evaluate_runtime_eligibility(
        os_filter=metadata.os,
        remote_platforms=eligibility.remote_platforms if eligibility else None,
        always=metadata.always,
        requires=metadata.requires,
        has_bin_fn=has_binary,
        has_remote_bin=eligibility.has_bin if eligibility else None,
        has_any_remote_bin=eligibility.has_any_bin if eligibility else None,
        has_env_fn=has_env_var,
    )


def filter_eligible_skills(
    skills: List[SkillEntry],
    *,
    eligibility: Optional[SkillEligibilityContext] = None,
    config: Optional[Dict[str, Any]] = None,
) -> List[SkillEntry]:
    """Filter a list of skills to only those that are eligible.

    Convenience wrapper around ``should_include_skill`` for lists.
    """
    result = []
    for skill in skills:
        if should_include_skill(skill, eligibility=eligibility, config=config):
            result.append(skill)
        else:
            reason = _explain_exclusion(skill)
            logger.debug("Excluding skill '%s': %s", skill.name, reason)
    return result


def _explain_exclusion(entry: SkillEntry) -> str:
    """Generate a human-readable reason why a skill was excluded."""
    if not entry.is_enabled:
        return "disabled"

    metadata = entry.metadata
    if not metadata:
        return "unknown"

    if metadata.os:
        current = resolve_runtime_platform()
        if current not in [p.lower() for p in metadata.os]:
            return f"OS mismatch (need {metadata.os}, have {current})"

    if metadata.requires:
        if metadata.requires.bins:
            missing = [b for b in metadata.requires.bins if not has_binary(b)]
            if missing:
                return f"missing binaries: {missing}"
        if metadata.requires.env:
            missing = [e for e in metadata.requires.env if not has_env_var(e)]
            if missing:
                return f"missing env vars: {missing}"

    return "unknown"
