"""Tests for the ii-mail email skill eligibility filtering.

Validates the OpenClaw ``gog`` pattern ported to ii-agent:
- Skills with ``requires.bins`` are excluded when binaries are missing
- Skills with ``requires.env`` are excluded when env vars are unset
- Skills with ``always: true`` bypass all checks
- The ``filter_skills_by_eligibility()`` function in agent_builder
  correctly filters email skills based on their metadata

Uses direct file-path imports to bypass the heavy agents/__init__.py chain.
"""
import importlib.util as _iu
import os
import sys
import types
import unittest.mock as mock

import pytest

# ---------------------------------------------------------------------------
# Bootstrap: load modules directly by file path
# ---------------------------------------------------------------------------
_SRC = os.path.join(os.path.dirname(__file__), os.pardir, "src")
sys.path.insert(0, os.path.abspath(_SRC))

_skills_dir = os.path.join(os.path.abspath(_SRC), "ii_agent", "agents", "skills")


def _load_module_from_file(name: str, filepath: str):
    """Load a single .py module by absolute file path."""
    spec = _iu.spec_from_file_location(name, filepath)
    mod = _iu.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# --- 1. Register minimal parent package stubs ---
for stub_name in (
    "src", "src.ii_agent", "src.ii_agent.agents",
    "src.ii_agent.agents.skills",
):
    if stub_name not in sys.modules:
        sys.modules[stub_name] = types.ModuleType(stub_name)

# --- 2. Load types.py (pure dataclasses, no deps) ---
try:
    _types_mod = _load_module_from_file(
        "src.ii_agent.agents.skills.types",
        os.path.join(_skills_dir, "types.py"),
    )
    SkillEntry = _types_mod.SkillEntry
    SkillMetadata = _types_mod.SkillMetadata
    SkillRequirements = _types_mod.SkillRequirements

    # Wire it into the stub package so relative imports in config.py resolve
    _pkg = sys.modules["src.ii_agent.agents.skills"]
    _pkg.types = _types_mod

    # --- 3. Load config.py (depends on .types) ---
    _config_mod = _load_module_from_file(
        "src.ii_agent.agents.skills.config",
        os.path.join(_skills_dir, "config.py"),
    )
    should_include_skill = _config_mod.should_include_skill
    has_binary = _config_mod.has_binary

    # Make the package's __init__ exports match what agent_builder expects
    _pkg.should_include_skill = should_include_skill
    _pkg.has_binary = has_binary

    SKILLS_AVAILABLE = True
except Exception as exc:
    SKILLS_AVAILABLE = False
    _skills_err = str(exc)

# --- 4. Stub heavy LLM / tools modules for agent_builder import ---
for mod_name in (
    "src.ii_agent.llm", "src.ii_agent.llm.base",
    "src.ii_agent.llm.context_manager",
    "src.ii_agent.llm.context_manager.base",
    "src.ii_agent.llm.context_manager.llm_summarizing",
    "src.ii_agent.llm.token_counter",
    "src.ii_agent.llm.message_history",
    "src.ii_agent.tools", "src.ii_agent.tools.base",
):
    if mod_name not in sys.modules:
        sys.modules[mod_name] = types.ModuleType(mod_name)

sys.modules["src.ii_agent.llm.base"].LLMClient = type("LLMClient", (), {})
sys.modules["src.ii_agent.tools.base"].LLMTool = type("LLMTool", (), {})

# --- 5. Load agent_builder.py directly ---
try:
    _ab_mod = _load_module_from_file(
        "agent_builder",
        os.path.join(os.path.abspath(_SRC), "ii_agent", "agents", "agent_builder.py"),
    )
    filter_skills_by_eligibility = _ab_mod.filter_skills_by_eligibility
    BUILDER_AVAILABLE = True
except Exception:
    BUILDER_AVAILABLE = False


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# The ii-mail skill metadata as stored in PostgreSQL
II_MAIL_METADATA = {
    "requires": {
        "bins": ["ii-mail"],
        "env": ["II_MAIL_USER"],
    },
}


_USE_DEFAULT = object()  # sentinel to distinguish "no arg" from "explicit None"


def _make_email_skill(
    name: str = "draft_email",
    metadata=_USE_DEFAULT,
    is_enabled: bool = True,
    skill_text: str = "Use ii-mail for email ops...",
) -> dict:
    return {
        "name": name,
        "description": "Email skill",
        "skill_text": skill_text,
        "is_enabled": is_enabled,
        "metadata": II_MAIL_METADATA if metadata is _USE_DEFAULT else metadata,
        "invocation_policy": None,
    }


# ---------------------------------------------------------------------------
# Tests — Low-level eligibility (skills module)
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not SKILLS_AVAILABLE, reason="skills module not importable")
class TestSkillEligibilityDirect:
    """Direct tests on should_include_skill / evaluate_runtime_eligibility."""

    def test_skill_excluded_when_binary_missing(self):
        """Skill with requires.bins should be excluded if ii-mail is not on PATH."""
        entry = SkillEntry(
            name="draft_email",
            skill_text="...",
            metadata=SkillMetadata(
                requires=SkillRequirements(bins=["ii-mail"]),
            ),
            is_enabled=True,
        )
        with mock.patch.object(_config_mod, "has_binary", return_value=False):
            assert should_include_skill(entry) is False

    def test_skill_included_when_binary_present(self):
        """Skill with requires.bins should be included if ii-mail is on PATH."""
        entry = SkillEntry(
            name="draft_email",
            skill_text="...",
            metadata=SkillMetadata(
                requires=SkillRequirements(bins=["ii-mail"]),
            ),
            is_enabled=True,
        )
        with mock.patch.object(_config_mod, "has_binary", return_value=True):
            assert should_include_skill(entry) is True

    def test_skill_excluded_when_env_missing(self):
        """Skill with requires.env should be excluded if env var is unset."""
        entry = SkillEntry(
            name="draft_email",
            skill_text="...",
            metadata=SkillMetadata(
                requires=SkillRequirements(
                    bins=["ii-mail"],
                    env=["II_MAIL_USER"],
                ),
            ),
            is_enabled=True,
        )
        with mock.patch.object(_config_mod, "has_binary", return_value=True), \
             mock.patch.dict(os.environ, {}, clear=True):
            assert should_include_skill(entry) is False

    def test_skill_included_when_both_bin_and_env_present(self):
        """Skill is included when both binary and env var are available."""
        entry = SkillEntry(
            name="draft_email",
            skill_text="...",
            metadata=SkillMetadata(
                requires=SkillRequirements(
                    bins=["ii-mail"],
                    env=["II_MAIL_USER"],
                ),
            ),
            is_enabled=True,
        )
        with mock.patch.object(_config_mod, "has_binary", return_value=True), \
             mock.patch.dict(os.environ, {"II_MAIL_USER": "test@example.com"}):
            assert should_include_skill(entry) is True

    def test_disabled_skill_always_excluded(self):
        """Skills with is_enabled=False are always excluded."""
        entry = SkillEntry(
            name="draft_email",
            skill_text="...",
            metadata=SkillMetadata(
                requires=SkillRequirements(bins=["ii-mail"]),
            ),
            is_enabled=False,
        )
        assert should_include_skill(entry) is False

    def test_always_flag_bypasses_bin_check(self):
        """Skills with always=True bypass requires.bins check."""
        entry = SkillEntry(
            name="draft_email",
            skill_text="...",
            metadata=SkillMetadata(
                always=True,
                requires=SkillRequirements(bins=["nonexistent-binary"]),
            ),
            is_enabled=True,
        )
        with mock.patch.object(_config_mod, "has_binary", return_value=False):
            assert should_include_skill(entry) is True

    def test_no_metadata_means_always_eligible(self):
        """Skills with no metadata are always eligible."""
        entry = SkillEntry(
            name="generic_skill",
            skill_text="...",
            metadata=None,
            is_enabled=True,
        )
        assert should_include_skill(entry) is True


# ---------------------------------------------------------------------------
# Tests — High-level filter (agent_builder)
# ---------------------------------------------------------------------------

@pytest.mark.skipif(
    not BUILDER_AVAILABLE or not SKILLS_AVAILABLE,
    reason="agent_builder or skills module not importable",
)
class TestFilterSkillsByEligibility:
    """Tests for filter_skills_by_eligibility() in agent_builder.py."""

    def test_email_skill_excluded_when_ii_mail_missing(self):
        """Email skill is filtered out when ii-mail binary is not installed."""
        skills = [_make_email_skill()]
        with mock.patch.object(_config_mod, "has_binary", return_value=False):
            result = filter_skills_by_eligibility(skills)
        assert len(result) == 0

    def test_email_skill_included_when_ii_mail_present(self):
        """Email skill passes filter when ii-mail binary is installed."""
        skills = [_make_email_skill()]
        with mock.patch.object(_config_mod, "has_binary", return_value=True), \
             mock.patch.dict(os.environ, {"II_MAIL_USER": "test@x.com"}):
            result = filter_skills_by_eligibility(skills)
        assert len(result) == 1
        assert result[0]["name"] == "draft_email"

    def test_mixed_skills_only_eligible_pass(self):
        """Only eligible skills from a mixed list should pass the filter."""
        skills = [
            _make_email_skill(name="email_skill", metadata=II_MAIL_METADATA),
            _make_email_skill(name="simple_skill", metadata=None),  # no requirements
            _make_email_skill(
                name="missing_bin_skill",
                metadata={"requires": {"bins": ["nonexistent999"]}},
            ),
        ]
        with mock.patch.object(
            _config_mod, "has_binary",
            side_effect=lambda b: b != "nonexistent999" and b != "ii-mail",
        ):
            result = filter_skills_by_eligibility(skills)
        # simple_skill has no requirements → eligible
        # email_skill requires ii-mail → not eligible
        # missing_bin_skill requires nonexistent999 → not eligible
        assert len(result) == 1
        assert result[0]["name"] == "simple_skill"

    def test_disabled_skills_filtered_out(self):
        """Disabled skills should never pass the filter."""
        skills = [_make_email_skill(is_enabled=False)]
        result = filter_skills_by_eligibility(skills)
        assert len(result) == 0
