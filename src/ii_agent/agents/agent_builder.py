"""Simplified agent builder — replaces the 28-layer init chain.

Four functions that create an agent from a PostgreSQL-persisted definition:

- ``build_system_prompt`` — wraps SOUL text + injects enabled skills
- ``create_client_from_config`` — maps model name to an LLM client
- ``assemble_tools_from_config`` — maps tool-category toggles to tool lists
- ``filter_skills_by_eligibility`` — checks skill requirements (ported from OpenClaw)

Inspired by OpenClaw's markdown-driven approach but adapted for a web
frontend + PostgreSQL persistence layer.
"""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import uuid
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from src.ii_agent.llm import get_client, ChutesOpenAIClient
from src.ii_agent.llm.base import LLMClient
from src.ii_agent.tools.base import LLMTool

logger = logging.getLogger(__name__)


# ======================================================================
# 0a. SKILL ENVIRONMENT INJECTION — ported from OpenClaw's env injection
# ======================================================================

def inject_skill_env_vars(
    skills: List[Dict[str, Any]],
    skill_secrets: Optional[Dict[str, str]] = None,
) -> Dict[str, Optional[str]]:
    """Inject environment variables required by skills.

    Ported from OpenClaw's environment injection pattern where each skill
    can declare ``primaryEnv`` (the env var for its API key) and
    ``requires.env`` (other env vars). Values come from:

    1. ``skill_secrets`` dict (per-skill API keys stored in agent config)
    2. Existing ``os.environ`` (already set by user)

    The function sets env vars in ``os.environ`` and returns a snapshot
    of previous values so they can be restored after the agent run.

    Args:
        skills: List of eligible skill dicts.
        skill_secrets: Optional mapping of skill_name → API key value.

    Returns:
        Dict of env_var_name → previous_value (None if was not set).
        Use ``restore_skill_env_vars()`` to undo.
    """
    previous: Dict[str, Optional[str]] = {}
    secrets = skill_secrets or {}

    for skill in skills:
        skill_name = skill.get("name", "")
        raw_meta = skill.get("metadata") or {}

        # 1. primaryEnv: inject API key from skill_secrets
        primary_env = raw_meta.get("primaryEnv")
        if primary_env and primary_env not in os.environ:
            # Try skill_secrets by skill name (case-insensitive)
            api_key = secrets.get(skill_name) or secrets.get(skill_name.lower())
            if api_key:
                previous[primary_env] = os.environ.get(primary_env)
                os.environ[primary_env] = api_key
                logger.info(
                    "Injected env var %s for skill '%s' (from skill_secrets)",
                    primary_env, skill_name,
                )

        # 2. env overrides from skill config
        skill_env = raw_meta.get("env") or {}
        if isinstance(skill_env, dict):
            for var_name, var_value in skill_env.items():
                if var_name not in os.environ:  # Don't override existing
                    previous[var_name] = os.environ.get(var_name)
                    os.environ[var_name] = str(var_value)
                    logger.debug(
                        "Injected env var %s for skill '%s' (from metadata.env)",
                        var_name, skill_name,
                    )

    return previous


def restore_skill_env_vars(previous: Dict[str, Optional[str]]) -> None:
    """Restore environment variables to their pre-injection state.

    Args:
        previous: Dict returned by ``inject_skill_env_vars()``.
    """
    for var_name, old_value in previous.items():
        if old_value is None:
            os.environ.pop(var_name, None)
        else:
            os.environ[var_name] = old_value


# ======================================================================
# 0b. SKILL ELIGIBILITY — ported from OpenClaw's skills/config.ts
# ======================================================================

def filter_skills_by_eligibility(
    skills: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Filter skills by runtime eligibility using OpenClaw's algorithm.

    Checks each skill's ``metadata`` dict (if present) for:
    - OS platform requirements
    - Required binaries on PATH
    - Required environment variables
    - Always-include flag

    Skills without metadata pass through unchanged.
    Skills with ``is_enabled=False`` are always excluded.

    Args:
        skills: List of skill dicts from the database.

    Returns:
        Filtered list of eligible skills.
    """
    try:
        from src.ii_agent.agents.skills import should_include_skill
        from src.ii_agent.agents.skills.types import (
            SkillEntry,
            SkillMetadata,
            SkillRequirements,
        )
    except ImportError:
        logger.warning("Skill eligibility module not available, returning all enabled skills")
        return [s for s in skills if s.get("is_enabled", True)]

    eligible = []
    for skill_dict in skills:
        if not skill_dict.get("is_enabled", True):
            continue

        # Build SkillEntry from dict
        metadata = None
        raw_meta = skill_dict.get("metadata")
        if isinstance(raw_meta, dict):
            requires = None
            raw_req = raw_meta.get("requires")
            if isinstance(raw_req, dict):
                requires = SkillRequirements(
                    bins=raw_req.get("bins"),
                    any_bins=raw_req.get("anyBins"),
                    env=raw_req.get("env"),
                    config=raw_req.get("config"),
                )
            metadata = SkillMetadata(
                always=raw_meta.get("always"),
                skill_key=raw_meta.get("skillKey"),
                primary_env=raw_meta.get("primaryEnv"),
                os=raw_meta.get("os"),
                requires=requires,
            )

        entry = SkillEntry(
            name=skill_dict.get("name", ""),
            description=skill_dict.get("description"),
            skill_text=skill_dict.get("skill_text", ""),
            metadata=metadata,
            is_enabled=True,
        )

        if should_include_skill(entry):
            eligible.append(skill_dict)
        else:
            logger.debug(
                "Skill '%s' excluded by eligibility check",
                skill_dict.get("name", "?"),
            )

    return eligible


# ======================================================================
# 1. BUILD SYSTEM PROMPT — SOUL + Skills injection
# ======================================================================

# Context mode types (ported from OpenClaw's bootstrap-files.ts:16-17)
BootstrapContextMode = Literal["full", "lightweight"]
BootstrapRunKind = Literal["default", "heartbeat", "cron"]

_MAX_BOOTSTRAP_FILE_CHARS = 20_000  # Per-file character limit (matches OpenClaw)
_MAX_BOOTSTRAP_TOTAL_CHARS = 150_000  # Total budget across all files

# Heartbeat prompt (ported from OpenClaw's src/auto-reply/heartbeat.ts:6)
_HEARTBEAT_PROMPT = (
    "Read HEARTBEAT.md if it exists (workspace context). Follow it strictly. "
    "Do not infer or repeat old tasks from prior chats. "
    "If nothing needs attention, reply exactly: HEARTBEAT_OK"
)

# All supported bootstrap file keys and their display labels
_BOOTSTRAP_FILE_LABELS = {
    "user_md": "USER.md",
    "bootstrap_md": "BOOTSTRAP.md",
    "heartbeat_md": "HEARTBEAT.md",
    "agents_md": "AGENTS.md",
    "tools_md": "TOOLS.md",
}


def _truncate_content(content: str, max_chars: int = _MAX_BOOTSTRAP_FILE_CHARS) -> str:
    """Truncate long content using head + tail strategy (70/20 split, matching OpenClaw)."""
    if not content or len(content) <= max_chars:
        return content
    head_budget = int(max_chars * 0.7)
    tail_budget = int(max_chars * 0.2)
    return (
        content[:head_budget]
        + f"\n\n... [{len(content) - head_budget - tail_budget} chars truncated] ...\n\n"
        + content[-tail_budget:]
    )


def _filter_bootstrap_by_context_mode(
    bootstrap_files: Dict[str, str],
    context_mode: BootstrapContextMode = "full",
    run_kind: BootstrapRunKind = "default",
) -> Dict[str, str]:
    """Filter bootstrap files based on context mode, matching OpenClaw.

    Ported from OpenClaw's ``applyContextModeFilter()``
    (src/agents/bootstrap-files.ts:47-62).

    Behavior:
    - ``full``: all files pass through unchanged
    - ``lightweight`` + ``heartbeat``: only heartbeat_md
    - ``lightweight`` + ``cron`` or ``default``: empty dict (no bootstrap)
    """
    if context_mode != "lightweight":
        return bootstrap_files  # full mode: everything

    if run_kind == "heartbeat":
        # Only HEARTBEAT.md survives (matching OpenClaw)
        hb = bootstrap_files.get("heartbeat_md", "")
        return {"heartbeat_md": hb} if hb else {}

    # cron / default lightweight: no bootstrap files at all
    return {}


def build_system_prompt(
    soul_text: str,
    skills: List[Dict[str, Any]],
    memory_summary: Optional[str] = None,
    identity: Optional[Dict[str, Any]] = None,
    bootstrap_files: Optional[Dict[str, str]] = None,
    *,
    context_mode: BootstrapContextMode = "full",
    run_kind: BootstrapRunKind = "default",
) -> str:
    """Build a system prompt from SOUL personality text, enabled skills, and memory.

    Matches OpenClaw's bootstrap-context pattern:
    - Identity preamble (from IDENTITY.md fields)
    - SOUL.md is loaded first (personality / identity)
    - Bootstrap context files (BOOTSTRAP.md, USER.md, HEARTBEAT.md, AGENTS.md, TOOLS.md)
    - Each enabled SKILL.md is appended as a labelled section
    - MEMORY.md equivalent is injected as persistent context (Gap 3)
    - The agent reads skills in context and follows their instructions

    Context modes (ported from OpenClaw's bootstrap-files.ts):
    - ``full`` + any run_kind: all files, all skills (interactive sessions)
    - ``lightweight`` + ``heartbeat``: only HEARTBEAT.md, no skills
    - ``lightweight`` + ``cron``/``default``: no bootstrap files, no skills

    Args:
        soul_text: Markdown personality text (the SOUL).
        skills: List of skill dicts with keys ``name``, ``description``,
            ``skill_text``, ``is_enabled``.  Only enabled skills are injected.
        memory_summary: Optional persistent scratchpad text (MEMORY.md equivalent).
        identity: Optional dict with keys ``name``, ``emoji``, ``creature``,
            ``vibe``, ``avatar`` (from IDENTITY.md concept).
        bootstrap_files: Optional dict of context files. Supported keys:
            ``bootstrap_md``, ``user_md``, ``heartbeat_md``, ``agents_md``,
            ``tools_md``.
        context_mode: ``"full"`` (default) or ``"lightweight"``.
        run_kind: ``"default"`` (default), ``"heartbeat"``, or ``"cron"``.

    Returns:
        Complete system prompt string.
    """
    sections: list[str] = []

    # 1. Minimal operational frame
    sections.append(
        f"Today is {date.today().isoformat()}. "
        f"Operating system: {platform.system()} {platform.release()}."
    )

    # 2. Identity preamble (from OpenClaw's IDENTITY.md concept)
    if identity:
        identity_parts: list[str] = []
        if identity.get("name"):
            identity_parts.append(f"Your name is {identity['name']}.")
        if identity.get("creature"):
            identity_parts.append(f"You are a {identity['creature']}.")
        if identity.get("vibe"):
            identity_parts.append(f"Your communication style is {identity['vibe']}.")
        if identity.get("emoji"):
            identity_parts.append(f"Your signature emoji is {identity['emoji']}.")
        if identity_parts:
            sections.append(" ".join(identity_parts))

    # 3. Skills (mandatory) — BEFORE soul text so LLM reads skill instructions first.
    #    Matches OpenClaw's system-prompt.ts buildSkillsSection() placement.
    #    When skills exist, the "Before replying: scan <available_skills>" instruction
    #    must appear before the soul text, otherwise the LLM sees soul text instructions
    #    (e.g. "you have access to system commands") and starts using bash tools directly,
    #    ignoring read_skill entirely.
    eligible_skills: List[Dict[str, Any]] = []
    if context_mode != "lightweight":
        eligible_skills = filter_skills_by_eligibility(skills)
        logger.info(
            "Skills: %d passed in, %d eligible → %s",
            len(skills), len(eligible_skills),
            [s.get("name") for s in eligible_skills],
        )
    else:
        logger.info(
            "Skills: skipped (context_mode=%s, run_kind=%s)",
            context_mode, run_kind,
        )
    if eligible_skills:
        skill_sections: list[str] = [
            "## Skills (mandatory)",
            "",
            "Before replying: scan <available_skills> <description> entries.",
            "- If exactly one skill clearly applies: call `read_skill(name=...)` to load its full instructions, then follow them.",
            "- If multiple could apply: choose the most specific one, then read_skill → follow it.",
            "- If none clearly apply: do not read any skill.",
            "- Constraint: never read more than one skill up front; only read after selecting.",
            "- NEVER fabricate data or build dashboards without first reading the applicable skill and calling real APIs.",
            "- When a skill drives external API writes, assume rate limits: prefer fewer larger writes, avoid tight one-item loops, serialize bursts when possible, and respect 429/Retry-After.",
            "",
            "<available_skills>",
        ]

        for skill in eligible_skills:
            _inv_policy = skill.get("invocation_policy") or {}
            if _inv_policy.get("disable_model_invocation"):
                continue
            s_name = skill.get("name", "unnamed")
            s_desc = skill.get("description", "")
            skill_sections.append(f"  <skill>")
            skill_sections.append(f"    <name>{s_name}</name>")
            skill_sections.append(f"    <description>{s_desc}</description>")
            skill_sections.append(f"  </skill>")

        skill_sections.append("</available_skills>")
        skill_sections.append("")
        sections.append("\n".join(skill_sections))

    # 4. SOUL — personality & identity (AFTER skills so LLM reads skill rules first)
    if soul_text and soul_text.strip():
        sections.append(soul_text.strip())

    # 4b. Heartbeat mode instruction (ported from OpenClaw auto-reply/heartbeat.ts)
    if run_kind == "heartbeat":
        sections.append(
            "## Heartbeat Mode\n\n" + _HEARTBEAT_PROMPT
        )

    # 4. Bootstrap context files (adapted from OpenClaw's hierarchy)
    #    Context-mode filtered: full → all files, lightweight+heartbeat → only
    #    HEARTBEAT.md, lightweight+cron → empty (matching OpenClaw's
    #    applyContextModeFilter from bootstrap-files.ts:47-62)
    if bootstrap_files:
        filtered = _filter_bootstrap_by_context_mode(
            bootstrap_files, context_mode, run_kind
        )
        if filtered:
            ctx_parts: list[str] = []
            total_chars = 0
            for key, label in _BOOTSTRAP_FILE_LABELS.items():
                content = (filtered.get(key) or "").strip()
                if content:
                    truncated = _truncate_content(content)
                    if total_chars + len(truncated) <= _MAX_BOOTSTRAP_TOTAL_CHARS:
                        ctx_parts.append(f"## {label}\n\n{truncated}")
                        total_chars += len(truncated)
                    else:
                        logger.warning(
                            "Bootstrap file %s skipped: total budget exceeded (%d/%d)",
                            label, total_chars, _MAX_BOOTSTRAP_TOTAL_CHARS,
                        )
            if ctx_parts:
                sections.append("# Project Context\n\n" + "\n\n".join(ctx_parts))

    # 5. Skills — MOVED to section 3 above (before soul text).
    #    See comment at section 3 for rationale.

    # 6. Persistent Memory — MEMORY.md equivalent (Gap 3: Bootstrap context)
    #    Matches OpenClaw's buildMemorySection() from system-prompt.ts
    if memory_summary and memory_summary.strip():
        sections.append(
            "## Persistent Memory\n\n"
            "The following is your persistent scratchpad from previous sessions. "
            "Use `simple_memory` to update it, and `memory_search` to find "
            "prior work, decisions, dates, people, preferences, or todos. "
            "**Always run `memory_search` before answering from memory.**\n\n"
            + memory_summary.strip()
        )

    return "\n\n".join(sections)


# ======================================================================
# 2. CREATE LLM CLIENT — Anthropic-first, supports all providers
# ======================================================================

def create_client_from_config(
    model_name: str,
    thinking_tokens: int = 0,
    *,
    content: Optional[Dict[str, Any]] = None,
) -> LLMClient:
    """Create an LLM client for the given model name.

    Reuses the existing provider detection logic from ``ws_server.py``'s
    ``map_model_name_to_client()``.  Anthropic models are preferred.

    Args:
        model_name: Model identifier (e.g. ``claude-sonnet-4@20250514``).
        thinking_tokens: Extended-thinking token budget (Claude only).
        content: Optional extra config dict (Chutes options, etc.).

    Returns:
        Configured LLM client.
    """
    if content is None:
        content = {}

    # Merge thinking_tokens into the content dict for downstream use
    if thinking_tokens and thinking_tokens > 0:
        content.setdefault("tool_args", {})["thinking_tokens"] = thinking_tokens

    # ---------- Chutes / DeepSeek / Qwen ----------
    chutes_prefixes = [
        "deepseek-ai/", "Qwen/", "chutesai/",
        "NVIDIA/", "openai/", "google/",
    ]
    is_chutes = any(model_name.startswith(p) for p in chutes_prefixes) or \
                "chutes" in content.get("provider", "").lower()

    if is_chutes:
        # ── Native tool-calling support ──────────────────────────────
        # Which models can handle the OpenAI `tools` parameter natively
        # via the Chutes proxy?
        #
        # NOTE (2026-03-09): DeepSeek V3/R1 models REMOVED from this
        # list.  The Chutes proxy for DeepSeek has a server-side bug
        # where it concatenates str + dict on the `parameters` JSON
        # Schema field, causing:
        #   BadRequestError: "can only concatenate str (not 'dict') to str"
        #
        # OpenClaw handles this differently — Venice marks DeepSeek V3.2
        # with `supportsTools: false`, and Together AI routes DeepSeek
        # through openai-completions without native tools.
        #
        # DeepSeek models still work via JSON workaround mode (tools
        # injected into the system prompt).  The raw-token parser in
        # chutes_openai.py handles DeepSeek's internal ｜tool▁call｜
        # format when the model emits it.
        #
        # Qwen models work fine with native tool calling on Chutes.
        native_tool_models = [
            "Qwen/Qwen3-235B-A22B-Thinking-2507",
            "Qwen/Qwen3-72B-Instruct",
            "Qwen/Qwen3-235B-A22B-fp8-tput",
        ]
        use_native = content.get(
            "use_native_tool_calling", model_name in native_tool_models
        )

        return ChutesOpenAIClient(
            model_name=model_name,
            max_retries=content.get("max_retries", 3),
            use_caching=content.get("use_caching", True),
            fallback_models=content.get("fallback_models"),
            use_native_tool_calling=use_native,
            thinking_tokens=thinking_tokens or None,
        )

    # ---------- Claude (Anthropic) — default ----------
    if "claude" in model_name.lower():
        return get_client(
            "anthropic-direct",
            model_name=model_name,
            use_caching=False,
            thinking_tokens=thinking_tokens or False,
        )

    # ---------- Gemini ----------
    if "gemini" in model_name.lower():
        return get_client("gemini-direct", model_name=model_name)

    # ---------- OpenAI / GPT ----------
    if model_name in ("o3", "o4-mini", "gpt-4.1", "gpt-4o"):
        return get_client("openai-direct", model_name=model_name)

    # ---------- Ollama (local) ----------
    if ":" in model_name and "/" not in model_name:
        # Ollama models use "name:tag" format (e.g. "llama3.1:8b")
        return get_client(
            "ollama",
            model_name=model_name,
            base_url=content.get("ollama_base_url", "http://localhost:11434"),
        )

    # Fallback — try as Anthropic
    logger.warning("Unknown model '%s', falling back to Anthropic client", model_name)
    return get_client(
        "anthropic-direct",
        model_name=model_name,
        use_caching=False,
        thinking_tokens=thinking_tokens or False,
    )


# ======================================================================
# 3. ASSEMBLE TOOLS — map tool_config toggles to tool lists
# ======================================================================

def assemble_tools_from_config(
    tool_config: Dict[str, bool],
    *,
    client: LLMClient,
    workspace_manager: Any,
    message_queue: Optional[asyncio.Queue] = None,
    mcp_wrapper: Optional[Any] = None,
    memory_manager: Optional[Any] = None,
    session_id: Optional[uuid.UUID] = None,
    memory_file: Optional[Path] = None,
    embedding_provider: Optional[Any] = None,
    skills: Optional[List[Dict[str, Any]]] = None,
    agent_manager: Optional[Any] = None,
    office_dir: Optional[Path] = None,
) -> List[LLMTool]:
    """Assemble a flat list of tools based on enabled tool categories.

    The ``tool_config`` dict maps category names to booleans:
    ``{"deep_research": false, "pdf": true, "browser": true, ...}``

    Core tools (MessageTool, SequentialThinkingTool, ChartTool) are always
    included.  Optional categories are only added when ``True``.

    Args:
        tool_config: Category toggles from the agent definition.
        client: LLM client (needed by some tools for context management).
        workspace_manager: Workspace manager for file-based tools.
        message_queue: Async queue for tool → frontend messaging.
        mcp_wrapper: Optional MCPClientWrapper for banking tools.
        memory_manager: Optional MemoryManager for memory tools.
        session_id: Session UUID for memory tool scoping.
        memory_file: Optional path to MEMORY.md for file-backed scratchpad.
        embedding_provider: Optional embedding provider for semantic vector search (P3).
        agent_manager: Optional AgentManager for DB persistence of subagent runs.

    Returns:
        Flat list of instantiated tool objects.
    """
    if message_queue is None:
        message_queue = asyncio.Queue()

    # --- Core tools (always on) ---
    # NOTE: ReturnControlToUserTool is NOT included here because
    # AgentToolManager automatically adds it as self.complete_tool
    # (see tool_manager.py line ~219). Including it here would cause
    # "Tool return_control_to_user is duplicated" validation errors.
    from src.ii_agent.tools.message_tool import MessageTool
    from src.ii_agent.tools.sequential_thinking_tool import SequentialThinkingTool
    from src.ii_agent.tools.chart_tool import ChartTool

    from src.ii_agent.tools.approval_tool import ApprovalTool

    tools: list[LLMTool] = [
        MessageTool(),
        SequentialThinkingTool(),
        ChartTool(),
        ApprovalTool(message_queue=message_queue),
    ]

    # --- Resolve memory directory (OpenClaw memory/*.md pattern) ---
    #     Order: II_MEMORY_DIR env → {workspace}/memory/ → ~/.ii-agent/memory/
    _env_mem_dir = os.environ.get("II_MEMORY_DIR")
    if _env_mem_dir:
        memory_dir = Path(_env_mem_dir)
    elif hasattr(workspace_manager, "root"):
        memory_dir = Path(workspace_manager.root) / "memory"
    else:
        memory_dir = Path.home() / ".ii-agent" / "memory"

    # --- Memory tools (always on if memory_manager available) ---
    #     Ported from OpenClaw: simple_memory (scratchpad) + memory_search + memory_get
    if memory_manager and session_id:
        from src.ii_agent.tools.memory.simple_memory import SimpleMemoryTool
        tools.append(SimpleMemoryTool(
            memory_manager=memory_manager,
            session_id=session_id,
            memory_file=memory_file,
        ))

        # Daily memory tool (filesystem — OpenClaw memory/*.md pattern)
        try:
            from src.ii_agent.tools.memory.daily_memory_tool import DailyMemoryTool
            tools.append(DailyMemoryTool(memory_dir=memory_dir))
            logger.info("Added daily_memory tool → %s", memory_dir)
        except Exception as e:
            logger.warning("daily_memory tool unavailable: %s", e)

        # Office shared memory tool — all agents in the same office share this
        # directory. Reuses DailyMemoryTool with a different name and path.
        if office_dir is not None:
            try:
                from src.ii_agent.tools.memory.daily_memory_tool import DailyMemoryTool
                _office_mem_dir = office_dir / "memory"
                office_daily = DailyMemoryTool(memory_dir=_office_mem_dir)
                office_daily.name = "office_memory"
                office_daily.description = (
                    "Record and retrieve office-shared daily notes that ALL agents "
                    "in this office can read and write. Use this tool (not daily_memory) "
                    "when you want to share findings, research results, decisions, or "
                    "context with other team members.\n\n"
                    "Actions: 'append' (add a timestamped entry), 'read' (today's notes), "
                    "'read_file' (specific date), 'create' (new topic file), 'list' (all files).\n\n"
                    "Files are stored as YYYY-MM-DD.md or YYYY-MM-DD-{slug}.md in the "
                    "shared office memory directory."
                )
                tools.append(office_daily)
                logger.info("Added office_memory tool → %s", _office_mem_dir)
            except Exception as e:
                logger.warning("office_memory tool unavailable: %s", e)

        # Add memory_search and memory_get tools (ported from OpenClaw memory-tool.ts)
        _office_memory_dir = (office_dir / "memory") if office_dir else None
        try:
            from src.ii_agent.tools.memory.memory_search_tool import (
                MemorySearchTool,
                MemoryGetTool,
            )
            from src.ii_agent.memory.search import MemorySearchManager
            from src.ii_agent.db.connection import get_session_factory

            search_manager = MemorySearchManager(
                session_factory=get_session_factory(),
                vector_weight=0.7,
                text_weight=0.3,
                memory_dir=memory_dir,
                embedding_provider=embedding_provider,
                office_memory_dir=_office_memory_dir,
            )
            tools.append(MemorySearchTool(
                search_manager=search_manager,
                session_id=session_id,
            ))
            tools.append(MemoryGetTool(
                search_manager=search_manager,
                session_id=session_id,
            ))
            logger.info("Added memory_search + memory_get tools (office_memory_dir=%s)", _office_memory_dir)
        except Exception as e:
            logger.warning("memory_search/memory_get tools unavailable: %s", e)

    # --- PDF ---
    if tool_config.get("pdf", False):
        from src.ii_agent.tools.conversation_report_tool import PrepareReportTool
        from src.ii_agent.tools.pdf_report_tool import PdfReportTool
        tools.append(PrepareReportTool())
        tools.append(PdfReportTool(workspace_manager=workspace_manager))

    # --- Browser ---
    if tool_config.get("browser", False):
        try:
            from src.ii_agent.browser.browser import Browser
            from src.ii_agent.tools.browser_tools import (
                BrowserNavigationTool,
                BrowserRestartTool,
                BrowserScrollDownTool,
                BrowserScrollUpTool,
                BrowserViewTool,
                BrowserWaitTool,
                BrowserSwitchTabTool,
                BrowserOpenNewTabTool,
                BrowserClickTool,
                BrowserEnterTextTool,
                BrowserPressKeyTool,
                BrowserGetSelectOptionsTool,
                BrowserSelectDropdownOptionTool,
                BrowserAriaSnapshotTool,
                BrowserGetCookiesTool,
                BrowserSetCookiesTool,
                BrowserArmDialogTool,
                BrowserArmFileChooserTool,
            )

            browser = Browser()
            tools.extend([
                BrowserNavigationTool(browser=browser),
                BrowserRestartTool(browser=browser),
                BrowserScrollDownTool(browser=browser),
                BrowserScrollUpTool(browser=browser),
                BrowserViewTool(browser=browser),
                BrowserWaitTool(browser=browser),
                BrowserSwitchTabTool(browser=browser),
                BrowserOpenNewTabTool(browser=browser),
                BrowserClickTool(browser=browser),
                BrowserEnterTextTool(browser=browser),
                BrowserPressKeyTool(browser=browser),
                BrowserGetSelectOptionsTool(browser=browser),
                BrowserSelectDropdownOptionTool(browser=browser),
                BrowserAriaSnapshotTool(browser=browser),
                BrowserGetCookiesTool(browser=browser),
                BrowserSetCookiesTool(browser=browser),
                BrowserArmDialogTool(browser=browser),
                BrowserArmFileChooserTool(browser=browser),
            ])
        except (ImportError, Exception) as e:
            logger.warning("Browser tools unavailable — %s", e)

    # --- Deep Research ---
    if tool_config.get("deep_research", False):
        try:
            from src.ii_agent.tools.deep_research_tool import DeepResearchTool
            tools.append(DeepResearchTool())
            logger.info("Added DeepResearchTool")
        except ImportError:
            logger.warning("DeepResearchTool unavailable — missing dependencies")

    # --- Media Generation (Google Vertex AI Imagen) ---
    if tool_config.get("media_generation", False):
        try:
            if os.environ.get("GOOGLE_CLOUD_PROJECT") and os.environ.get("GOOGLE_CLOUD_REGION"):
                from src.ii_agent.tools.advanced_tools.image_gen_tool import ImageGenerateTool
                tools.append(ImageGenerateTool(workspace_manager=workspace_manager))
                logger.info("Added ImageGenerateTool")
            else:
                logger.warning("Media generation skipped — GOOGLE_CLOUD_PROJECT/REGION not set")
        except ImportError:
            logger.warning("ImageGenerateTool unavailable — missing dependencies")

    # --- Audio Generation (OpenAI / Azure) ---
    if tool_config.get("audio_generation", False):
        try:
            if os.environ.get("OPENAI_API_KEY") or os.environ.get("AZURE_OPENAI_ENDPOINT"):
                from src.ii_agent.tools.advanced_tools.audio_tool import (
                    AudioTranscribeTool,
                    AudioGenerateTool as AudioGenTool,
                )
                tools.append(AudioTranscribeTool(workspace_manager=workspace_manager))
                tools.append(AudioGenTool(workspace_manager=workspace_manager))
                logger.info("Added Audio tools")
            else:
                logger.warning("Audio generation skipped — OPENAI_API_KEY/AZURE_OPENAI_ENDPOINT not set")
        except ImportError:
            logger.warning("Audio tools unavailable — missing dependencies")

    # --- Exec / Bash (OpenClaw ``exec`` tool equivalent) ---
    # Required by CLI-based skills (e.g. ii-mail, gog).  The bash tool
    # is intentionally opt-in: agents that need to run CLI commands set
    # ``"exec": true`` in their tool_config.
    if tool_config.get("exec", False):
        try:
            from src.ii_agent.tools.bash_tool import create_bash_tool
            bash_tool = create_bash_tool(
                ask_user_permission=True,
                cwd=getattr(workspace_manager, "root", None),
                message_queue=message_queue,
            )
            tools.append(bash_tool)
            logger.info("Added exec/bash tool (OpenClaw pattern for CLI-based skills)")
        except Exception as e:
            logger.warning("Bash/exec tool unavailable: %s", e)

    # --- Email (first-class LLM tools wrapping ii_mail.py) ---
    # When exec is enabled AND II_MAIL_USER/PASSWORD env vars are set,
    # register email_send, email_draft, email_search, email_read,
    # email_folders as proper LLM tools.  The LLM sees these in its
    # ``tools`` API parameter — no need to guess CLI syntax via bash.
    # email_send and email_draft use the same _message_queue + _pending
    # approval pattern as BashTool, so ws_server.py auto-discovers them.
    if tool_config.get("exec", False):
        try:
            from src.ii_agent.tools.email_tools import (
                email_tools_available,
                get_email_tools,
            )
            if email_tools_available():
                email_tools = get_email_tools(message_queue=message_queue)
                tools.extend(email_tools)
                logger.info(
                    "Added %d first-class email tools (wrapping ii_mail.py)",
                    len(email_tools),
                )
            else:
                logger.debug(
                    "Email tools skipped — II_MAIL_USER or II_MAIL_PASSWORD not set"
                )
        except Exception as e:
            logger.warning("Email tools unavailable: %s", e)

    # --- Pi Coding Agent (autonomous code execution via Pi RPC) ---
    #     Embeds Pi (github.com/badlogic/pi-mono) as a subprocess in RPC mode.
    #     Pi runs autonomously with its own LLM and tools (Read/Write/Edit/Bash/Grep/Find).
    #     The ii-agent LLM delegates coding tasks to Pi via the pi_code_execution tool.
    if tool_config.get("pi_coding", False):
        try:
            from src.ii_agent.tools.pi import PiSession, PiCodeExecutionTool

            pi_model = os.environ.get("PI_MODEL", "claude-sonnet-4-5")
            pi_thinking = os.environ.get("PI_THINKING_LEVEL", "medium")
            pi_timeout = int(os.environ.get("PI_TIMEOUT", "300"))
            pi_session = PiSession(
                model=pi_model,
                workspace_dir=Path(getattr(workspace_manager, "root", ".")),
                timeout=pi_timeout,
                thinking_level=pi_thinking,
            )
            tools.append(PiCodeExecutionTool(
                pi_session=pi_session,
                message_queue=message_queue,
            ))
            logger.info(
                "Added Pi code execution tool (model=%s, thinking=%s, timeout=%ds)",
                pi_model, pi_thinking, pi_timeout,
            )
        except Exception as e:
            logger.warning("Pi code execution tool unavailable: %s", e)

    # --- Sub-Agent Spawning (OpenClaw sessions_spawn equivalent) ---
    if tool_config.get("subagent", False):
        try:
            from src.ii_agent.agents.subagent import (
                SubagentRegistry,
                SpawnSubagentTool,
                ManageSubagentsTool,
            )

            _registry = SubagentRegistry.get_instance()
            _parent_session = str(session_id) if session_id else str(uuid.uuid4())

            def _make_child_tools_factory(
                _tc=tool_config, _client=client, _wm=workspace_manager,
                _mcp=mcp_wrapper, _mm=memory_manager, _mf=memory_file,
                _ep=embedding_provider,
            ):
                """Factory closure that creates fresh tool lists for children.

                Excludes 'subagent' from child tool_config at max depth
                to prevent infinite spawn chains.
                """
                def _factory():
                    child_tc = {k: v for k, v in _tc.items() if k != "subagent"}
                    return assemble_tools_from_config(
                        tool_config=child_tc,
                        client=_client,
                        workspace_manager=_wm,
                        message_queue=asyncio.Queue(),
                        mcp_wrapper=_mcp,
                        memory_manager=_mm,
                        session_id=None,
                        memory_file=_mf,
                        embedding_provider=_ep,
                    )
                return _factory

            _spawn_tool = SpawnSubagentTool(
                registry=_registry,
                parent_session_id=_parent_session,
                parent_client=client,
                parent_tools_factory=_make_child_tools_factory(),
                workspace_manager=workspace_manager,
                message_queue=message_queue,
                logger_inst=logging.getLogger("subagent"),
            )
            # Wire agent_manager for DB persistence of subagent runs
            if agent_manager and hasattr(_spawn_tool, '_agent_manager'):
                _spawn_tool._agent_manager = agent_manager
            tools.append(_spawn_tool)
            tools.append(ManageSubagentsTool(
                registry=_registry,
                parent_session_id=_parent_session,
            ))
            # Inter-agent messaging (sessions_send)
            from src.ii_agent.tools.sessions_send_tool import SessionsSendTool
            # session_registry will be wired up in ws_server.py post-construction
            _sessions_send = SessionsSendTool(
                session_id=_parent_session,
                session_registry={},  # Placeholder — wired in ws_server.py
            )
            # Wire A2A policy if configured
            if tool_config.get("a2a_policy"):
                _sessions_send.set_a2a_policy(tool_config["a2a_policy"])
            tools.append(_sessions_send)
            logger.info("Added sub-agent tools (spawn + manage) + sessions_send")
        except Exception as e:
            logger.warning("Sub-agent tools unavailable: %s", e)

    # --- Inter-agent messaging (sessions_send) — always available for @mention ---
    # If subagent toggle already added it, skip; otherwise add standalone.
    _has_sessions_send = any(
        getattr(t, 'name', '') == 'sessions_send' for t in tools
    )
    if not _has_sessions_send:
        try:
            from src.ii_agent.tools.sessions_send_tool import SessionsSendTool

            _ia_session_id = str(session_id) if session_id else str(uuid.uuid4())
            _sessions_send = SessionsSendTool(
                session_id=_ia_session_id,
                session_registry={},  # Placeholder — wired in ws_server.py
            )
            # Wire A2A policy if configured
            if tool_config.get("a2a_policy"):
                _sessions_send.set_a2a_policy(tool_config["a2a_policy"])
            tools.append(_sessions_send)
            logger.info("Added sessions_send tool (standalone, for @mention)")
        except Exception as e:
            logger.warning("sessions_send tool unavailable: %s", e)

    # --- Cron / Scheduled Tasks (OpenClaw cron equivalent) ---
    if tool_config.get("cron", False):
        try:
            from src.ii_agent.tools.cron_tool import CronTool

            _cron_session_id = str(session_id) if session_id else str(uuid.uuid4())
            tools.append(CronTool(
                session_id=_cron_session_id,
            ))
            logger.info("Added cron/scheduled tasks tool")
        except Exception as e:
            logger.warning("Cron tool unavailable: %s", e)

    # --- Canvas / Extended A2UI (eval, snapshot, rich components) ---
    # Always included when banking or pi_coding is enabled, since
    # canvas enhances the existing A2UI surface system.
    if tool_config.get("banking", False) or tool_config.get("pi_coding", False):
        try:
            from src.ii_agent.tools.canvas_tool import CanvasTool
            tools.append(CanvasTool(
                message_queue=message_queue,
            ))
            logger.info("Added canvas tool (eval, snapshot, rich components)")
        except Exception as e:
            logger.warning("Canvas tool unavailable: %s", e)

    # --- Read Skill (lazy-loading, OpenClaw pattern) ---
    #     Always included.  The tool is populated with skill catalogs in
    #     ws_server.py after both DB and filesystem skills are resolved.
    #     Here we add a placeholder instance that ws_server.py will replace
    #     or populate via .update_catalogs().
    try:
        from src.ii_agent.tools.read_skill_tool import ReadSkillTool
        tools.append(ReadSkillTool())
        logger.info("Added read_skill tool (lazy skill loading)")
    except Exception as e:
        logger.warning("ReadSkillTool unavailable: %s", e)

    # --- Banking (MCP) ---
    if tool_config.get("banking", False) and mcp_wrapper:
        try:
            from src.ii_agent.tools.mcp_tool_adapter import create_mcp_tool_adapters
            from src.ii_agent.tools.complete_tool import ReturnA2UIToUserTool

            mcp_tools = create_mcp_tool_adapters(
                mcp_wrapper=mcp_wrapper,
                banking_mode=True,
            )
            tools.extend(mcp_tools)
            tools.append(ReturnA2UIToUserTool())
            logger.info("Assembled %d banking/MCP tools", len(mcp_tools))
        except Exception as e:
            logger.error("Failed to assemble banking tools: %s", e)

    # --- A2UI return tool (for any agent that might build forms) ---
    # ReturnA2UIToUserTool is a UI tool, not banking-specific.
    # Add it if not already present (banking agents add it above).
    _has_a2ui = any(getattr(t, 'name', '') == 'return_a2ui_to_user' for t in tools)
    if not _has_a2ui:
        try:
            from src.ii_agent.tools.complete_tool import ReturnA2UIToUserTool
            tools.append(ReturnA2UIToUserTool())
            logger.info("Added return_a2ui_to_user tool (form rendering)")
        except Exception as e:
            logger.debug("ReturnA2UIToUserTool unavailable: %s", e)

    # --- Skill Dispatch Tools (command-dispatch: tool) ---
    # Create thin wrapper tools for skills that declare direct tool dispatch
    if skills:
        try:
            from src.ii_agent.tools.skill_dispatch_tool import create_dispatch_tools_from_skills
            dispatch_tools = create_dispatch_tools_from_skills(skills, tools)
            if dispatch_tools:
                tools.extend(dispatch_tools)
                logger.info("Created %d skill dispatch tools", len(dispatch_tools))
        except Exception as e:
            logger.debug("Skill dispatch tools unavailable: %s", e)

    return tools
