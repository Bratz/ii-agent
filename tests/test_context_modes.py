"""Tests for context-mode filtering in the agent builder.

Validates that the context-mode system (ported from OpenClaw's
bootstrap-files.ts ``applyContextModeFilter``) correctly filters
bootstrap files based on ``context_mode`` and ``run_kind``.

NOTE: We import agent_builder directly (not via ii_agent.agents) to
avoid triggering the heavy __init__.py import chain that pulls in
anthropic, tools, etc.  The functions under test only depend on stdlib.
"""
import importlib
import sys
import os

import pytest

# Direct module import to avoid ii_agent.agents.__init__.py import chain
_SRC = os.path.join(os.path.dirname(__file__), os.pardir, "src")
sys.path.insert(0, os.path.abspath(_SRC))

# Import the module directly by file path to avoid __init__.py
import importlib.util as _iu

_spec = _iu.spec_from_file_location(
    "agent_builder",
    os.path.join(_SRC, "ii_agent", "agents", "agent_builder.py"),
)
_mod = _iu.module_from_spec(_spec)

# Provide a stub for the skill eligibility import that agent_builder
# uses at runtime.  The functions under test handle ImportError gracefully.
sys.modules.setdefault("src", type(sys)("src"))
sys.modules.setdefault("src.ii_agent", type(sys)("src.ii_agent"))
sys.modules.setdefault("src.ii_agent.llm", type(sys)("src.ii_agent.llm"))
sys.modules.setdefault("src.ii_agent.tools", type(sys)("src.ii_agent.tools"))

# Provide stubs for LLMClient / LLMTool so agent_builder.py can import
_llm_base = type(sys)("src.ii_agent.llm.base")

class _StubLLMClient:
    pass

_llm_base.LLMClient = _StubLLMClient
sys.modules["src.ii_agent.llm.base"] = _llm_base

_tools_base = type(sys)("src.ii_agent.tools.base")

class _StubLLMTool:
    pass

_tools_base.LLMTool = _StubLLMTool
sys.modules["src.ii_agent.tools.base"] = _tools_base

# Stub for get_client and ChutesOpenAIClient
_llm_init = sys.modules["src.ii_agent.llm"]

def _stub_get_client(*a, **kw):
    return None

_llm_init.get_client = _stub_get_client
_llm_init.ChutesOpenAIClient = type("ChutesOpenAIClient", (), {})

_spec.loader.exec_module(_mod)

_filter_bootstrap_by_context_mode = _mod._filter_bootstrap_by_context_mode
build_system_prompt = _mod.build_system_prompt
BootstrapContextMode = _mod.BootstrapContextMode
BootstrapRunKind = _mod.BootstrapRunKind
_HEARTBEAT_PROMPT = _mod._HEARTBEAT_PROMPT


# ──────────────────────────────────────────────────────────────────────
# Fixtures
# ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def all_bootstrap_files():
    """Full set of bootstrap files with realistic content."""
    return {
        "user_md": "# User Info\nName: Test User\nRole: Developer",
        "bootstrap_md": "# Bootstrap\nWelcome to the system.",
        "heartbeat_md": (
            "# Heartbeat Checklist\n"
            "- [ ] Check inbox for urgent emails\n"
            "- [ ] Review PR queue\n"
            "- [ ] Check CI status"
        ),
        "agents_md": "# Available Agents\n- Banking Specialist\n- Research Agent",
        "tools_md": "# Tool Usage Guide\n- Use `web_search` for research\n- Use `bash` for commands",
    }


@pytest.fixture
def sample_skills():
    """Minimal skill list for testing."""
    return [
        {
            "name": "git-workflow",
            "description": "Git operations",
            "skill_text": "When the user asks about git, use these steps...",
            "is_enabled": True,
            "metadata": None,
            "invocation_policy": None,
        },
        {
            "name": "banking-api",
            "description": "Banking API queries",
            "skill_text": "For banking queries, call the MCP tool...",
            "is_enabled": True,
            "metadata": None,
            "invocation_policy": None,
        },
    ]


@pytest.fixture
def sample_identity():
    return {
        "name": "TestBot",
        "emoji": "\U0001f916",
        "creature": "Test Assistant",
        "vibe": "Helpful",
    }


# ──────────────────────────────────────────────────────────────────────
# _filter_bootstrap_by_context_mode tests
# ──────────────────────────────────────────────────────────────────────

class TestFilterBootstrapByContextMode:
    """Tests for the low-level filter function."""

    def test_full_mode_returns_all_files(self, all_bootstrap_files):
        """Full mode: all files pass through unchanged."""
        result = _filter_bootstrap_by_context_mode(
            all_bootstrap_files, context_mode="full", run_kind="default"
        )
        assert result == all_bootstrap_files

    def test_full_mode_with_heartbeat_run_kind_still_returns_all(self, all_bootstrap_files):
        """Full mode ignores run_kind — always returns everything."""
        result = _filter_bootstrap_by_context_mode(
            all_bootstrap_files, context_mode="full", run_kind="heartbeat"
        )
        assert result == all_bootstrap_files

    def test_full_mode_with_cron_run_kind_still_returns_all(self, all_bootstrap_files):
        """Full mode ignores run_kind — always returns everything."""
        result = _filter_bootstrap_by_context_mode(
            all_bootstrap_files, context_mode="full", run_kind="cron"
        )
        assert result == all_bootstrap_files

    def test_lightweight_heartbeat_returns_only_heartbeat(self, all_bootstrap_files):
        """Lightweight + heartbeat: only heartbeat_md survives."""
        result = _filter_bootstrap_by_context_mode(
            all_bootstrap_files, context_mode="lightweight", run_kind="heartbeat"
        )
        assert result == {"heartbeat_md": all_bootstrap_files["heartbeat_md"]}
        assert "user_md" not in result
        assert "bootstrap_md" not in result
        assert "agents_md" not in result
        assert "tools_md" not in result

    def test_lightweight_heartbeat_empty_when_no_heartbeat_md(self):
        """Lightweight + heartbeat with no heartbeat_md: returns empty."""
        files = {"user_md": "some user info", "bootstrap_md": "some bootstrap"}
        result = _filter_bootstrap_by_context_mode(
            files, context_mode="lightweight", run_kind="heartbeat"
        )
        assert result == {}

    def test_lightweight_cron_returns_empty(self, all_bootstrap_files):
        """Lightweight + cron: empty dict (no bootstrap context at all)."""
        result = _filter_bootstrap_by_context_mode(
            all_bootstrap_files, context_mode="lightweight", run_kind="cron"
        )
        assert result == {}

    def test_lightweight_default_returns_empty(self, all_bootstrap_files):
        """Lightweight + default: empty dict (same as cron)."""
        result = _filter_bootstrap_by_context_mode(
            all_bootstrap_files, context_mode="lightweight", run_kind="default"
        )
        assert result == {}

    def test_empty_input_returns_empty(self):
        """Empty input returns empty regardless of mode."""
        assert _filter_bootstrap_by_context_mode({}, "full", "default") == {}
        assert _filter_bootstrap_by_context_mode({}, "lightweight", "heartbeat") == {}

    def test_defaults_to_full_mode(self, all_bootstrap_files):
        """Default parameters should use full mode."""
        result = _filter_bootstrap_by_context_mode(all_bootstrap_files)
        assert result == all_bootstrap_files


# ──────────────────────────────────────────────────────────────────────
# build_system_prompt context mode integration tests
# ──────────────────────────────────────────────────────────────────────

class TestBuildSystemPromptContextModes:
    """Tests for build_system_prompt with context_mode and run_kind."""

    def test_full_mode_includes_all_sections(
        self, all_bootstrap_files, sample_skills, sample_identity
    ):
        """Full mode prompt contains all sections: identity, soul, bootstrap, skills."""
        prompt = build_system_prompt(
            soul_text="You are a helpful test assistant.",
            skills=sample_skills,
            memory_summary="Previous session: user prefers dark mode.",
            identity=sample_identity,
            bootstrap_files=all_bootstrap_files,
            context_mode="full",
            run_kind="default",
        )

        # Identity
        assert "TestBot" in prompt
        assert "Test Assistant" in prompt
        # Soul
        assert "helpful test assistant" in prompt
        # Bootstrap files
        assert "## USER.md" in prompt
        assert "## BOOTSTRAP.md" in prompt
        assert "## HEARTBEAT.md" in prompt
        assert "## AGENTS.md" in prompt
        assert "## TOOLS.md" in prompt
        # Skills
        assert "### Skill: git-workflow" in prompt
        assert "### Skill: banking-api" in prompt
        # Memory
        assert "Persistent Memory" in prompt
        assert "dark mode" in prompt

    def test_heartbeat_mode_only_heartbeat_and_instruction(
        self, all_bootstrap_files, sample_skills, sample_identity
    ):
        """Heartbeat mode: heartbeat instruction + only HEARTBEAT.md, no skills."""
        prompt = build_system_prompt(
            soul_text="You are a helpful test assistant.",
            skills=sample_skills,
            identity=sample_identity,
            bootstrap_files=all_bootstrap_files,
            context_mode="lightweight",
            run_kind="heartbeat",
        )

        # Heartbeat instruction present
        assert "Heartbeat Mode" in prompt
        assert "HEARTBEAT_OK" in prompt
        # HEARTBEAT.md content present
        assert "## HEARTBEAT.md" in prompt
        assert "Check inbox" in prompt
        # Other bootstrap files absent
        assert "## USER.md" not in prompt
        assert "## BOOTSTRAP.md" not in prompt
        assert "## AGENTS.md" not in prompt
        assert "## TOOLS.md" not in prompt
        # Skills absent in lightweight mode
        assert "### Skill:" not in prompt
        assert "git-workflow" not in prompt

    def test_cron_mode_no_bootstrap_no_skills(
        self, all_bootstrap_files, sample_skills, sample_identity
    ):
        """Cron mode: no bootstrap files, no skills."""
        prompt = build_system_prompt(
            soul_text="You are a cron task runner.",
            skills=sample_skills,
            identity=sample_identity,
            bootstrap_files=all_bootstrap_files,
            context_mode="lightweight",
            run_kind="cron",
        )

        # Soul still present
        assert "cron task runner" in prompt
        # Identity still present
        assert "TestBot" in prompt
        # No bootstrap files
        assert "## USER.md" not in prompt
        assert "## BOOTSTRAP.md" not in prompt
        assert "## HEARTBEAT.md" not in prompt
        assert "## AGENTS.md" not in prompt
        assert "## TOOLS.md" not in prompt
        # No skills
        assert "### Skill:" not in prompt
        # No heartbeat instruction
        assert "Heartbeat Mode" not in prompt

    def test_backward_compatibility_no_context_mode(
        self, sample_skills, sample_identity
    ):
        """Without context_mode args, behavior matches previous default (full)."""
        old_style_files = {
            "user_md": "# User\nTest user",
            "bootstrap_md": "# Bootstrap\nWelcome",
        }
        prompt = build_system_prompt(
            soul_text="You are a test assistant.",
            skills=sample_skills,
            identity=sample_identity,
            bootstrap_files=old_style_files,
        )

        # Old-style files still injected
        assert "## USER.md" in prompt
        assert "## BOOTSTRAP.md" in prompt
        # Skills still injected
        assert "### Skill: git-workflow" in prompt

    def test_heartbeat_prompt_text_matches_openclaw(self):
        """Ensure the heartbeat prompt text matches OpenClaw's constant."""
        assert "HEARTBEAT_OK" in _HEARTBEAT_PROMPT
        assert "Follow it strictly" in _HEARTBEAT_PROMPT

    def test_full_mode_with_no_bootstrap_files(self, sample_skills):
        """Full mode with no bootstrap files should work fine."""
        prompt = build_system_prompt(
            soul_text="Minimal soul.",
            skills=sample_skills,
            context_mode="full",
        )
        assert "Minimal soul" in prompt
        assert "### Skill: git-workflow" in prompt
        assert "# Project Context" not in prompt

    def test_lightweight_mode_still_includes_soul_and_identity(
        self, all_bootstrap_files, sample_skills, sample_identity
    ):
        """Even in lightweight mode, SOUL and identity are always included."""
        prompt = build_system_prompt(
            soul_text="Core identity text.",
            skills=sample_skills,
            identity=sample_identity,
            bootstrap_files=all_bootstrap_files,
            context_mode="lightweight",
            run_kind="cron",
        )
        assert "Core identity text" in prompt
        assert "TestBot" in prompt
        assert "Test Assistant" in prompt

    def test_new_bootstrap_files_in_full_mode(self, sample_skills):
        """New files (heartbeat_md, agents_md, tools_md) appear in full mode."""
        files = {
            "heartbeat_md": "# Heartbeat\nCheck CI",
            "agents_md": "# Agents\n- Agent A",
            "tools_md": "# Tools\n- Use web_search",
        }
        prompt = build_system_prompt(
            soul_text="Test soul.",
            skills=sample_skills,
            bootstrap_files=files,
            context_mode="full",
        )
        assert "## HEARTBEAT.md" in prompt
        assert "## AGENTS.md" in prompt
        assert "## TOOLS.md" in prompt
