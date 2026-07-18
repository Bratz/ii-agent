"""
Headless Agent Bootstrap — OpenClaw-parity layered bootstrap system.

Replaces hardcoded wake instructions in sessions_send_tool.py and headless_factory.py
with a configurable, per-agent bootstrap that resolves from:
  Layer 1: Bootstrap files (soul_text, agents_md, tools_md, headless_wake_md from agent def)
  Layer 2: Generic system prompt template (no hardcoded tool names)
  Layer 3: Dynamic task message from parent agent
  Layer 4: Bootstrap hooks for programmatic mutation
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_WAKE_MD_CHARS: int = 20_000
"""Per-file character limit for headless bootstrap files."""

MAX_TOTAL_BOOTSTRAP_CHARS: int = 150_000
"""Total character budget across all bootstrap files."""

HEADLESS_BOOTSTRAP_V2_ENV: str = "HEADLESS_BOOTSTRAP_V2"
"""Environment variable controlling the v2 bootstrap feature gate."""


# ---------------------------------------------------------------------------
# Feature gate
# ---------------------------------------------------------------------------

def is_bootstrap_v2_enabled() -> bool:
    """Check whether the v2 headless bootstrap system is enabled.

    Reads the ``HEADLESS_BOOTSTRAP_V2`` environment variable.
    Defaults to **True** (new behaviour); set to ``"false"`` / ``"0"`` /
    ``"no"`` to roll back to the legacy hardcoded wake instructions.

    Returns:
        ``True`` if v2 bootstrap is active.
    """
    return os.environ.get(HEADLESS_BOOTSTRAP_V2_ENV, "true").lower() in (
        "true",
        "1",
        "yes",
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _build_skills_summary(agent_def: Dict[str, Any]) -> str:
    """Extract skill names from *agent_def* and format them as a bullet list.

    Each skill dict is expected to carry at least a ``"name"`` key.

    Args:
        agent_def: Agent definition dict (as stored in / fetched from the DB).

    Returns:
        A newline-separated bullet list of skill names, or an empty string
        if there are no skills.

    Example output::

        \u2022 customer-onboarding
        \u2022 customer-lookup
        \u2022 compliance-check
    """
    skills: List[Dict[str, Any]] = agent_def.get("skills", [])
    if not skills:
        return ""
    names = [s.get("name", "unnamed-skill") for s in skills if isinstance(s, dict)]
    if not names:
        return ""
    return "\n".join(f"\u2022 {n}" for n in names)


def _truncate_with_warning(content: str, max_chars: int, label: str) -> str:
    """Truncate *content* to *max_chars* using a 70/20 head/tail split.

    Mirrors the truncation strategy already used by
    :func:`agent_builder._truncate_content`.

    Args:
        content: Raw text to truncate.
        max_chars: Maximum allowed characters.
        label: Human-readable label for the log warning.

    Returns:
        Truncated string (or original if within limits).
    """
    if not content or len(content) <= max_chars:
        return content

    logger.warning(
        "[HEADLESS:Bootstrap] %s exceeds %d chars (%d). Truncating.",
        label,
        max_chars,
        len(content),
    )
    head_len = int(max_chars * 0.70)
    tail_len = int(max_chars * 0.20)
    separator = (
        f"\n\n... [{label} truncated — {len(content) - max_chars:,} chars removed] ...\n\n"
    )
    return content[:head_len] + separator + content[-tail_len:]


def _run_hook(hook_name: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke bootstrap hooks registered under *hook_name* via the registry.

    Uses the ``ii_agent.hooks.bootstrap_hooks`` registry-based system
    (OpenClaw ``triggerInternalHook`` parity).  If the hooks module is not
    available the call is silently skipped so that hooks remain optional.

    Args:
        hook_name: Event key, e.g. ``"headless:wake"``.
        payload: Mutable dict containing the fields hooks may inspect/mutate.

    Returns:
        The *payload* dict (possibly mutated by hooks).
    """
    try:
        from src.ii_agent.hooks.bootstrap_hooks import (
            trigger_bootstrap_hook,
            HeadlessBootstrapHookContext,
        )
    except ImportError:
        try:
            from ii_agent.hooks.bootstrap_hooks import (
                trigger_bootstrap_hook,
                HeadlessBootstrapHookContext,
            )
        except ImportError:
            logger.debug(
                "[HEADLESS:Bootstrap] hooks module not found — "
                "skipping hook '%s'",
                hook_name,
            )
            return payload

    try:
        # Build a HeadlessBootstrapHookContext from the payload dict
        ctx = HeadlessBootstrapHookContext(
            agent_def=payload.get("agent_def", {}),
            bootstrap_files=payload.get("bootstrap_files", {}),
            wake_instruction=payload.get("instruction", payload.get("hint", "")),
            system_hint=payload.get("hint", payload.get("instruction", "")),
            session_id=payload.get("session_id"),
            run_kind=payload.get("context", {}).get("run_kind", "auto-wake") if isinstance(payload.get("context"), dict) else "auto-wake",
            sender_label=payload.get("sender_label", payload.get("context", {}).get("sender") if isinstance(payload.get("context"), dict) else None),
        )
        ctx = trigger_bootstrap_hook(hook_name, ctx)

        # Write mutated values back to payload
        if "instruction" in payload:
            payload["instruction"] = ctx.wake_instruction
        if "hint" in payload:
            payload["hint"] = ctx.system_hint
        if "bootstrap_files" in payload:
            payload["bootstrap_files"] = ctx.bootstrap_files

        logger.debug("[HEADLESS:Bootstrap] Hook '%s' executed", hook_name)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "[HEADLESS:Bootstrap] Hook '%s' raised %s: %s",
            hook_name,
            type(exc).__name__,
            exc,
        )
    return payload


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_GENERIC_WAKE_TEMPLATE = (
    "You have been auto-woken to handle inter-agent messages.\n"
    "Use your available tools to complete the task.\n"
    "Read relevant skills first, then execute the task.\n"
    "Do NOT just describe what you would do — actually call the tools.\n"
)


def build_headless_wake_instruction(
    agent_def: Dict[str, Any],
    context: Dict[str, Any],
) -> str:
    """Build the initial wake instruction for a headless agent session.

    Resolution order:

    1. If the agent definition contains a non-empty ``headless_wake_md`` field,
       use it as a template and interpolate ``{sender}``, ``{agent_name}``,
       ``{skills_list}``, and ``{run_kind}``.
    2. Otherwise fall back to a **generic** template that deliberately avoids
       naming specific tools.

    The ``headless:wake`` hook is always invoked (if available) to allow
    programmatic mutation before the string is returned.

    Args:
        agent_def: Agent definition dict.
        context: Dict with keys ``run_kind`` (str, e.g. ``"auto-wake"``) and
            ``sender`` (str, the sender agent label).

    Returns:
        Assembled wake-instruction string.
    """
    run_kind: str = context.get("run_kind", "auto-wake")
    sender: str = context.get("sender", "Unknown Agent")
    agent_name: str = agent_def.get("name", "Headless Agent")
    skills_list: str = _build_skills_summary(agent_def)

    headless_wake_md: Optional[str] = agent_def.get("headless_wake_md")

    if headless_wake_md and headless_wake_md.strip():
        # Layer 1: custom template from agent definition
        try:
            instruction = headless_wake_md.format(
                sender=sender,
                agent_name=agent_name,
                skills_list=skills_list,
                run_kind=run_kind,
            )
        except (KeyError, ValueError, IndexError) as exc:
            logger.warning(
                "[HEADLESS:Bootstrap] headless_wake_md template error (%s: %s) "
                "— falling back to generic template",
                type(exc).__name__,
                exc,
            )
            instruction = None
    else:
        instruction = None

    if instruction is None:
        # Layer 2: generic fallback (no hardcoded tool names)
        parts: List[str] = [_GENERIC_WAKE_TEMPLATE]
        if skills_list:
            parts.append(f"Your available skills:\n{skills_list}\n")
        parts.append(f"You were woken by: {sender} (run_kind={run_kind}).")
        instruction = "\n".join(parts)

    logger.info(
        "[HEADLESS:Bootstrap] Wake instruction built for '%s' "
        "(custom_template=%s, len=%d)",
        agent_name,
        bool(headless_wake_md and headless_wake_md.strip()),
        len(instruction),
    )

    # Layer 4: hook
    hook_payload = _run_hook(
        "headless:wake",
        {
            "instruction": instruction,
            "agent_def": agent_def,
            "context": context,
        },
    )
    return hook_payload.get("instruction", instruction)


def build_headless_system_hint(
    agent_def: Dict[str, Any],
    sender_label: str,
) -> str:
    """Build the per-turn ``_extra_system_hint`` for a headless agent.

    The hint is deliberately generic — it tells the agent to *use its tools*
    without naming any specific tool, keeping the system decoupled from tool
    inventory changes.

    Args:
        agent_def: Agent definition dict.
        sender_label: Display label of the agent that sent the message.

    Returns:
        System-hint string to be set as ``agent._extra_system_hint``.
    """
    lines: List[str] = [
        "EXECUTE the task using your available tools.",
        "Do NOT just describe what you would do — actually call the tools.",
        "Read the relevant skill first, then call the API with the payload from the skill.",
        "NEVER call sessions_send — it has been removed from your tools.",
        f"Your final text response is automatically routed back to {sender_label}.",
    ]

    # Append execution hints from custom headless_wake_md if present
    headless_wake_md: Optional[str] = agent_def.get("headless_wake_md")
    if headless_wake_md and headless_wake_md.strip():
        # Extract lines that look like execution hints (prefixed with "HINT:" or
        # inside a ```hints``` fenced block).  For now, a simple heuristic:
        # any line starting with "HINT:" is treated as an execution hint.
        for raw_line in headless_wake_md.splitlines():
            stripped = raw_line.strip()
            if stripped.upper().startswith("HINT:"):
                lines.append(stripped[5:].strip())

    hint = " ".join(lines)

    logger.debug(
        "[HEADLESS:Bootstrap] System hint built for sender '%s' (len=%d)",
        sender_label,
        len(hint),
    )

    # Hook
    hook_payload = _run_hook(
        "headless:hint",
        {
            "hint": hint,
            "agent_def": agent_def,
            "sender_label": sender_label,
        },
    )
    return hook_payload.get("hint", hint)


def resolve_headless_bootstrap_context(
    agent_def: Dict[str, Any],
    run_kind: str,
    sender_label: str = "Parent Agent",
    context_mode: str = "default",
) -> Dict[str, Any]:
    """Orchestrate full bootstrap resolution for a headless agent session.

    This is the **single entry point** for the entire bootstrap pipeline:

    1. **Layer 1** — Collects bootstrap files (``soul_text``, ``agents_md``,
       ``tools_md``, ``headless_wake_md``) from the agent definition and
       enforces per-file + total size limits.
    2. **Layer 2+3** — Builds the wake instruction and per-turn system hint
       (generic templates; no hardcoded tool names).
    3. **Layer 4** — Fires the ``headless:bootstrap`` hook so registered
       handlers can programmatically mutate any bootstrap artifact.

    Both wiring points (``sessions_send_tool.py`` and ``headless_factory.py``)
    should call this function rather than ``build_headless_wake_instruction``
    / ``build_headless_system_hint`` directly, so that Layer 1 file
    collection and the ``headless:bootstrap`` hook are never bypassed.

    Args:
        agent_def: Agent definition dict (DB row serialised to dict).
        run_kind: E.g. ``"auto-wake"``, ``"cron"``, ``"heartbeat"``.
        sender_label: Display name of the agent / user that triggered the
            wake.  Passed through to the wake instruction and system hint.
        context_mode: ``"default"`` or ``"lightweight"`` — reserved for
            future filtering of bootstrap files for sub-agents.

    Returns:
        Dict with keys:

        - ``wake_instruction`` (str)
        - ``system_hint`` (str)
        - ``bootstrap_files`` (dict of key -> content)
        - ``truncated`` (bool) — ``True`` if any file was truncated
    """
    truncated = False

    # ------------------------------------------------------------------
    # Layer 1: Collect bootstrap files from agent_def
    # ------------------------------------------------------------------
    file_keys = {
        "soul_text": "SOUL.md",
        "agents_md": "AGENTS.md",
        "tools_md": "TOOLS.md",
        "headless_wake_md": "HEADLESS_WAKE.md",
    }

    # In "lightweight" context mode (sub-agents), only inject AGENTS.md
    # and TOOLS.md — matching OpenClaw's sub-agent bootstrap filtering.
    if context_mode == "lightweight":
        file_keys = {
            k: v for k, v in file_keys.items()
            if k in ("agents_md", "tools_md")
        }

    bootstrap_files: Dict[str, str] = {}
    total_chars = 0

    for key, label in file_keys.items():
        content: Optional[str] = agent_def.get(key)
        if not content or not content.strip():
            continue

        # Per-file limit
        if len(content) > MAX_WAKE_MD_CHARS:
            content = _truncate_with_warning(content, MAX_WAKE_MD_CHARS, label)
            truncated = True

        # Total budget check
        if total_chars + len(content) > MAX_TOTAL_BOOTSTRAP_CHARS:
            overshoot = (total_chars + len(content)) - MAX_TOTAL_BOOTSTRAP_CHARS
            allowed = len(content) - overshoot
            if allowed > 0:
                content = _truncate_with_warning(content, allowed, f"{label} (budget)")
                truncated = True
            else:
                logger.warning(
                    "[HEADLESS:Bootstrap] Skipping %s — total bootstrap budget "
                    "(%d chars) exhausted.",
                    label,
                    MAX_TOTAL_BOOTSTRAP_CHARS,
                )
                continue

        bootstrap_files[key] = content
        total_chars += len(content)

    logger.info(
        "[HEADLESS:Bootstrap] Collected %d bootstrap files (%d chars, truncated=%s, mode=%s)",
        len(bootstrap_files),
        total_chars,
        truncated,
        context_mode,
    )

    # ------------------------------------------------------------------
    # Layer 2 + 3: Build wake instruction and system hint
    # ------------------------------------------------------------------
    context_dict: Dict[str, Any] = {
        "run_kind": run_kind,
        "sender": sender_label,
    }
    wake_instruction = build_headless_wake_instruction(agent_def, context_dict)
    system_hint = build_headless_system_hint(
        agent_def,
        sender_label=sender_label,
    )

    # ------------------------------------------------------------------
    # Layer 4: Bootstrap hook (headless:bootstrap fires here)
    # ------------------------------------------------------------------
    result: Dict[str, Any] = {
        "wake_instruction": wake_instruction,
        "system_hint": system_hint,
        "bootstrap_files": bootstrap_files,
        "truncated": truncated,
        "agent_def": agent_def,
    }

    result = _run_hook(
        "headless:bootstrap",
        result,
    )

    # Remove agent_def from result (callers don't need it back)
    result.pop("agent_def", None)

    return result
