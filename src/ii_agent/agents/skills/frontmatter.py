"""Skill frontmatter parsing — ported from OpenClaw's src/agents/skills/frontmatter.ts.

Parses YAML frontmatter from skill markdown text and resolves metadata,
install specs, and invocation policies.  Adapted from OpenClaw's
``parseFrontmatter``, ``resolveOpenClawMetadata``, and
``resolveSkillInvocationPolicy``.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import yaml

from .types import (
    SkillInstallSpec,
    SkillMetadata,
    SkillInvocationPolicy,
    SkillRequirements,
)

# ---------------------------------------------------------------------------
# Validation patterns — ported from frontmatter.ts lines 26-28
# ---------------------------------------------------------------------------
BREW_FORMULA_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@+._/-]*$")
GO_MODULE_PATTERN = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._~+\-/]*(?:@[A-Za-z0-9][A-Za-z0-9._~+\-/]*)?$"
)
UV_PACKAGE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-\[\]=<>!~+,]*$")


# ---------------------------------------------------------------------------
# 1. Parse frontmatter block from markdown text
# ---------------------------------------------------------------------------
def parse_frontmatter(content: str) -> Dict[str, str]:
    """Parse YAML frontmatter from a markdown string.

    Ported from OpenClaw ``parseFrontmatter`` (frontmatter.ts:22-24).

    Supports the standard ``---`` delimited YAML block at the start of
    a markdown file.  Returns a flat dict of string key-value pairs.
    """
    content = content.strip()
    if not content.startswith("---"):
        return {}

    end = content.find("---", 3)
    if end == -1:
        return {}

    yaml_block = content[3:end].strip()
    if not yaml_block:
        return {}

    try:
        parsed = yaml.safe_load(yaml_block)
        if not isinstance(parsed, dict):
            return {}
        # Flatten to string values (matching OpenClaw's ParsedSkillFrontmatter)
        return {str(k): str(v) for k, v in parsed.items() if v is not None}
    except yaml.YAMLError:
        return {}


# ---------------------------------------------------------------------------
# 2. Normalize helpers — ported from shared/frontmatter.ts
# ---------------------------------------------------------------------------
def _normalize_string_list(raw: Any) -> List[str]:
    """Convert a raw value to a list of stripped non-empty strings."""
    if isinstance(raw, str):
        return [raw.strip()] if raw.strip() else []
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    return []


def _parse_bool(raw: Any, default: bool = False) -> bool:
    """Parse a value into a boolean, with a default."""
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.lower() in ("true", "yes", "1", "on")
    return default


# ---------------------------------------------------------------------------
# 3. Validate install spec components — ported from frontmatter.ts:30-108
# ---------------------------------------------------------------------------
def _normalize_safe_brew_formula(raw: Any) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    formula = raw.strip()
    if not formula or formula.startswith("-") or "\\" in formula or ".." in formula:
        return None
    if not BREW_FORMULA_PATTERN.match(formula):
        return None
    return formula


def _normalize_safe_go_module(raw: Any) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    module_spec = raw.strip()
    if (
        not module_spec
        or module_spec.startswith("-")
        or "\\" in module_spec
        or "://" in module_spec
    ):
        return None
    if not GO_MODULE_PATTERN.match(module_spec):
        return None
    return module_spec


def _normalize_safe_uv_package(raw: Any) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    pkg = raw.strip()
    if not pkg or pkg.startswith("-") or "\\" in pkg or "://" in pkg:
        return None
    if not UV_PACKAGE_PATTERN.match(pkg):
        return None
    return pkg


def _normalize_safe_download_url(raw: Any) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    value = raw.strip()
    if not value or re.search(r"\s", value):
        return None
    try:
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https"):
            return None
        return value
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 4. Parse install spec — ported from frontmatter.ts:110-190
# ---------------------------------------------------------------------------
VALID_INSTALL_KINDS = {"brew", "node", "go", "uv", "download"}


def _parse_install_spec(raw: Any) -> Optional[SkillInstallSpec]:
    """Parse a single install spec dict into a SkillInstallSpec."""
    if not isinstance(raw, dict):
        return None

    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in VALID_INSTALL_KINDS:
        return None

    spec = SkillInstallSpec(kind=kind)

    if isinstance(raw.get("id"), str):
        spec.id = raw["id"]
    if isinstance(raw.get("label"), str):
        spec.label = raw["label"]

    bins = _normalize_string_list(raw.get("bins"))
    if bins:
        spec.bins = bins

    os_list = _normalize_string_list(raw.get("os"))
    if os_list:
        spec.os = os_list

    # brew formula
    formula = _normalize_safe_brew_formula(raw.get("formula"))
    if formula:
        spec.formula = formula
    cask = _normalize_safe_brew_formula(raw.get("cask"))
    if not spec.formula and cask:
        spec.formula = cask

    # node / uv package
    if kind == "node":
        pkg = raw.get("package")
        if isinstance(pkg, str) and pkg.strip() and not pkg.strip().startswith("-"):
            spec.package = pkg.strip()
    elif kind == "uv":
        pkg = _normalize_safe_uv_package(raw.get("package"))
        if pkg:
            spec.package = pkg

    # go module
    module = _normalize_safe_go_module(raw.get("module"))
    if module:
        spec.module = module

    # download URL
    url = _normalize_safe_download_url(raw.get("url"))
    if url:
        spec.url = url

    if isinstance(raw.get("archive"), str):
        spec.archive = raw["archive"]
    if isinstance(raw.get("extract"), bool):
        spec.extract = raw["extract"]
    if isinstance(raw.get("stripComponents"), int):
        spec.strip_components = raw["stripComponents"]
    if isinstance(raw.get("targetDir"), str):
        spec.target_dir = raw["targetDir"]

    # Validate required fields per kind — frontmatter.ts:173-187
    if kind == "brew" and not spec.formula:
        return None
    if kind == "node" and not spec.package:
        return None
    if kind == "go" and not spec.module:
        return None
    if kind == "uv" and not spec.package:
        return None
    if kind == "download" and not spec.url:
        return None

    return spec


# ---------------------------------------------------------------------------
# 5. Resolve full metadata — ported from frontmatter.ts:192-212
# ---------------------------------------------------------------------------
def resolve_metadata(frontmatter: Dict[str, str]) -> Optional[SkillMetadata]:
    """Resolve OpenClaw skill metadata from parsed frontmatter.

    Ported from ``resolveOpenClawMetadata`` (frontmatter.ts:192-212).
    """
    # Try to re-parse YAML from the raw frontmatter to get structured data
    # In practice, the frontmatter dict has string values from parse_frontmatter,
    # but we also support direct structured dicts (from DB JSONB)
    raw = frontmatter

    # Parse the openclaw block if present
    openclaw = raw.get("openclaw", raw.get("x-openclaw"))
    if isinstance(openclaw, str):
        try:
            openclaw = yaml.safe_load(openclaw)
        except yaml.YAMLError:
            openclaw = None

    metadata_obj = openclaw if isinstance(openclaw, dict) else raw

    # Build requires
    requires_raw = metadata_obj.get("requires")
    requires = None
    if isinstance(requires_raw, dict):
        requires = SkillRequirements(
            bins=_normalize_string_list(requires_raw.get("bins")) or None,
            any_bins=_normalize_string_list(requires_raw.get("anyBins")) or None,
            env=_normalize_string_list(requires_raw.get("env")) or None,
            config=_normalize_string_list(requires_raw.get("config")) or None,
        )

    # Build install specs
    install_raw = metadata_obj.get("install")
    install = None
    if isinstance(install_raw, list):
        specs = [_parse_install_spec(x) for x in install_raw]
        install = [s for s in specs if s is not None] or None

    # Build OS list
    os_list = _normalize_string_list(metadata_obj.get("os")) or None

    return SkillMetadata(
        always=_parse_bool(metadata_obj.get("always")) if "always" in metadata_obj else None,
        emoji=str(metadata_obj["emoji"]) if isinstance(metadata_obj.get("emoji"), str) else None,
        homepage=str(metadata_obj["homepage"]) if isinstance(metadata_obj.get("homepage"), str) else None,
        skill_key=str(metadata_obj["skillKey"]) if isinstance(metadata_obj.get("skillKey"), str) else None,
        primary_env=str(metadata_obj["primaryEnv"]) if isinstance(metadata_obj.get("primaryEnv"), str) else None,
        os=os_list,
        requires=requires,
        install=install,
    )


# ---------------------------------------------------------------------------
# 6. Resolve invocation policy — ported from frontmatter.ts:214-224
# ---------------------------------------------------------------------------
def resolve_invocation_policy(
    frontmatter: Dict[str, str],
) -> SkillInvocationPolicy:
    """Resolve skill invocation policy from frontmatter.

    Ported from ``resolveSkillInvocationPolicy`` (frontmatter.ts:214-224).
    """
    return SkillInvocationPolicy(
        user_invocable=_parse_bool(
            frontmatter.get("user-invocable", frontmatter.get("user_invocable")),
            default=True,
        ),
        disable_model_invocation=_parse_bool(
            frontmatter.get(
                "disable-model-invocation",
                frontmatter.get("disable_model_invocation"),
            ),
            default=False,
        ),
    )


# ---------------------------------------------------------------------------
# 7. Resolve skill key — ported from frontmatter.ts:226-228
# ---------------------------------------------------------------------------
def resolve_skill_key(name: str, metadata: Optional[SkillMetadata] = None) -> str:
    """Resolve a skill's unique key.

    Ported from ``resolveSkillKey`` (frontmatter.ts:226-228).
    """
    if metadata and metadata.skill_key:
        return metadata.skill_key
    return name
