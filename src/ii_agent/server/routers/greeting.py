"""
Greeting router — extracted from ws_server.py during Phase 2.

Owns 1 route:
  GET /api/greeting — AI-generated home-screen greeting + 4 prompt cards

Personalised by user profile, office context, and (when present)
single-agent soul + skills. Cached per (device_id, office_slug, agent_id,
hour, profile_signature) so cost stays negligible (~$0.001/user/hour
with Claude Haiku + prompt caching).

Source line ref in pre-Phase-2 ws_server.py: 3849
"""

from __future__ import annotations

import asyncio as _asyncio
import hashlib as _hashlib
import json as _json
import logging
import os
import re as _re
import uuid as _uuid_mod
from datetime import datetime as _dt

from fastapi import APIRouter

from .. import state
from ..deps import _get_agent_manager

logger = logging.getLogger(__name__)
router = APIRouter()


_GREETING_SYSTEM_PROMPT = (
    "You write the home-screen welcome for a banking-analytics chat app called chatGBP. "
    "You may receive a user bio with their role, interests, working style, or focus areas — "
    "use it to make the greeting and subtitle feel personally addressed (without being creepy "
    "or over-quoting it back). If the bio mentions a role like 'compliance officer' or "
    "'treasury analyst', tailor the subtitle accordingly. If interests are listed, tilt the "
    "hint toward those. Never paraphrase the bio verbatim — just let it inform tone.\n\n"
    "If office context is provided (office name, description, agent names), the user is in a "
    "specific multi-agent room. Tailor the SUBTITLE and PROMPTS to that room's purpose and "
    "available agents. Use @AgentName in prompts where it makes sense (e.g. @Vikram).\n\n"
    "If SINGLE-AGENT context is provided (agent name, soul, skills), the user is about to "
    "chat one-on-one with that agent. Tailor the SUBTITLE to the agent's purpose, and make "
    "EVERY prompt card exercise one of the listed skills — never suggest something outside "
    "the agent's scope. Do NOT use @AgentName in single-agent prompts (the agent is already "
    "the recipient). Each prompt should read like a realistic first request a user would "
    "send to that specific agent based on its skills.\n\n"
    "Return STRICT JSON only — no prose, no code fences — with four keys:\n"
    "  greeting  — a salutation (under 8 words). Use the user's name. Vary by time of day "
    "(morning/afternoon/evening/late-night) and day of week (Monday energy, Friday relief, "
    "weekend grind). Warm but professional. Examples: 'Good morning, Subrato', "
    "'Friday already, Subrato?', 'Burning the midnight oil, Subrato?'. No emojis.\n"
    "  subtitle  — a short tagline (under 14 words) inviting the user to start. "
    "Banking-themed and ideally tilted toward role/interests AND office context if known.\n"
    "  hint      — one specific suggestion (under 25 words) referencing recent sessions "
    "OR the user's stated focus areas. If neither is available, return an empty string.\n"
    "  prompts   — array of EXACTLY 4 starter-prompt cards. Each item: "
    "{\"title\": \"<3-5 words>\", \"prompt\": \"<full prompt the user could send>\"}. "
    "Tailor to the office's purpose and the agents in the room. If no office context, "
    "return generic-but-useful banking analyst prompts. Use @AgentName when sensible. "
    "Example for a Digital Banking Team office with @Vikram, @Priya: "
    "[{\"title\": \"Daily Anomalies\", \"prompt\": \"@Vikram show me yesterday's transaction "
    "anomalies and flag anything above $50k\"}, ...]. Keep titles distinct (no two starting "
    "the same way). Keep prompts actionable, not vague.\n\n"
    "Return ONLY a JSON object: "
    "{\"greeting\": \"...\", \"subtitle\": \"...\", \"hint\": \"...\", \"prompts\": [...]}"
)

_EMPTY_GREETING = {"greeting": "", "subtitle": "", "hint": "", "prompts": []}


@router.get("/api/greeting")
async def get_greeting_hint(
    device_id: str = "",
    office_slug: str = "",
    office_name: str = "",
    office_description: str = "",
    agent_names: str = "",
    agent_id: str = "",
):
    """Return an AI-generated greeting + subtitle + hint + 4 prompt cards.

    Optional office_* params let the office page get prompts tailored to the
    room's purpose and agents (passed as comma-separated `agent_names`).

    Optional `agent_id` makes the response single-agent-aware: the agent's
    soul_text + skill names/descriptions are injected so prompt cards
    exercise the agent's actual capabilities (e.g. Cut-off Concierge gets
    cut-off-window prompts, not generic banking ones).

    Frontend falls back to its static template for any field returned empty.
    """
    if not device_id:
        return _EMPTY_GREETING

    try:
        # Gather user context
        mgr = _get_agent_manager()
        profile = mgr.get_user_profile(device_id) or {}
        profile_data = profile.get("profile_data") or {} if isinstance(profile, dict) else {}
        user_md = (profile.get("user_md") or "") if isinstance(profile, dict) else ""

        name = profile_data.get("name", "") if isinstance(profile_data, dict) else ""
        role = profile_data.get("role", "") if isinstance(profile_data, dict) else ""
        extras = {}
        if isinstance(profile_data, dict):
            for k in ("title", "team", "department", "company", "timezone", "interests", "focus"):
                v = profile_data.get(k)
                if v and isinstance(v, (str, int, float)):
                    extras[k] = str(v)

        from src.ii_agent.db.memory_manager import MemoryManager
        mm = MemoryManager()
        sessions = mm.get_sessions_for_device(device_id) or []
        recent = sessions[:3]
        recent_titles = [
            (s.get("name") or s.get("title") or "Untitled") for s in recent if isinstance(s, dict)
        ]

        now_local = _dt.now()
        hour = now_local.hour
        weekday = now_local.strftime("%A")
        if 5 <= hour < 12:
            tod = "morning"
        elif 12 <= hour < 17:
            tod = "afternoon"
        elif 17 <= hour < 22:
            tod = "evening"
        else:
            tod = "late-night"

        agent_list = [a.strip() for a in agent_names.split(",") if a.strip()] if agent_names else []

        # Single-agent context (when agent_id is provided): pull the agent's
        # soul + skill names/descriptions so prompt cards exercise its actual
        # capabilities. Skills bodies are NOT included — names + descriptions
        # are enough for Haiku to write realistic starter prompts and keep the
        # token count tight.
        single_agent_name = ""
        single_agent_emoji = ""
        single_agent_soul = ""
        single_agent_skills: list[dict] = []
        if agent_id:
            try:
                a_def = mgr.get_agent(_uuid_mod.UUID(agent_id))
                if isinstance(a_def, dict):
                    identity = a_def.get("identity") or {}
                    single_agent_name = (identity.get("name") or a_def.get("name") or "").strip()
                    single_agent_emoji = (identity.get("emoji") or "").strip()
                    soul = a_def.get("soul_text") or a_def.get("description") or ""
                    if isinstance(soul, str):
                        soul = soul.strip()
                        if len(soul) > 600:
                            soul = soul[:600].rsplit(" ", 1)[0] + "…"
                        single_agent_soul = soul
                    raw_skills = mgr.list_skills_by_agent(_uuid_mod.UUID(agent_id), enabled_only=True) or []
                    for s in raw_skills[:12]:
                        if not isinstance(s, dict):
                            continue
                        sn = (s.get("name") or "").strip()
                        sd = (s.get("description") or "").strip()
                        if sn:
                            single_agent_skills.append({"name": sn, "description": sd})
            except Exception as _e:
                logger.debug(f"Greeting: failed to load agent {agent_id}: {_e}")

        # Cache key includes a hash of the profile-derived inputs AND the
        # office/agent context, so different agents/offices get different
        # prompts and a profile edit invalidates the cached greeting.
        profile_signature = _hashlib.md5(
            f"{name}|{role}|{sorted(extras.items())}|{user_md[:500]}|{recent_titles}|"
            f"{office_slug}|{office_name}|{office_description}|{agent_list}|"
            f"{agent_id}|{single_agent_name}|{[s['name'] for s in single_agent_skills]}".encode()
        ).hexdigest()[:10]
        cache_key = (
            device_id, office_slug, agent_id,
            _dt.utcnow().strftime("%Y-%m-%d-%H"), profile_signature,
        )
        if cache_key in state._GREETING_CACHE:
            cached = state._GREETING_CACHE[cache_key]
            if isinstance(cached, dict):
                return cached

        ctx_lines = [
            f"User name: {name or '(unknown)'}",
            f"Local time: {now_local.strftime('%H:%M')} ({tod})",
            f"Day: {weekday}",
        ]
        if role:
            ctx_lines.append(f"Role: {role}")
        for k, v in extras.items():
            ctx_lines.append(f"{k.capitalize()}: {v}")
        if user_md.strip():
            bio = user_md.strip()
            if len(bio) > 800:
                bio = bio[:800].rsplit(" ", 1)[0] + "…"
            ctx_lines.append(f"User bio / notes:\n{bio}")
        if recent_titles:
            ctx_lines.append(f"Recent sessions: {', '.join(recent_titles[:3])}")
        else:
            ctx_lines.append("Recent sessions: none")

        # Office context — when present, makes prompts and subtitle room-aware
        if office_name or office_slug:
            ctx_lines.append("")
            ctx_lines.append(f"Office: {office_name or office_slug}")
            if office_description:
                desc = office_description.strip()
                if len(desc) > 300:
                    desc = desc[:300].rsplit(" ", 1)[0] + "…"
                ctx_lines.append(f"Office purpose: {desc}")
            if agent_list:
                ctx_lines.append(f"Agents in this office: {', '.join(agent_list)}")
        elif single_agent_name:
            ctx_lines.append("")
            ctx_lines.append(
                f"Context: 1:1 chat with agent {single_agent_emoji} {single_agent_name}".strip()
            )
            if single_agent_soul:
                ctx_lines.append(f"Agent soul / purpose:\n{single_agent_soul}")
            if single_agent_skills:
                skill_lines = "\n".join(
                    f"  - {s['name']}" + (f": {s['description']}" if s['description'] else "")
                    for s in single_agent_skills
                )
                ctx_lines.append(f"Skills this agent can run:\n{skill_lines}")
            ctx_lines.append(
                "Generate 4 prompts the user is most likely to send to THIS agent. "
                "Each prompt must map to one of the listed skills. Do NOT use @AgentName "
                "(the agent is the recipient). Tailor the subtitle to this agent's purpose."
            )
        else:
            ctx_lines.append("")
            ctx_lines.append("Context: main chat (not in a specific office). "
                             "Generate generic banking-analyst starter prompts.")

        user_msg = "\n".join(ctx_lines) + "\n\nReturn the JSON object now."

        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            return _EMPTY_GREETING

        from anthropic import AsyncAnthropic
        client = AsyncAnthropic(api_key=api_key)
        try:
            resp = await _asyncio.wait_for(
                client.messages.create(
                    model="claude-haiku-4-5",
                    max_tokens=700,
                    system=[
                        {
                            "type": "text",
                            "text": _GREETING_SYSTEM_PROMPT,
                            "cache_control": {"type": "ephemeral"},
                        }
                    ],
                    messages=[{"role": "user", "content": user_msg}],
                ),
                timeout=3.0,
            )
        except _asyncio.TimeoutError:
            logger.info("Greeting LLM call timed out; returning empty payload")
            return _EMPTY_GREETING

        raw = ""
        if resp and getattr(resp, "content", None):
            for block in resp.content:
                if getattr(block, "type", None) == "text":
                    raw = (block.text or "").strip()
                    break

        # Parse JSON, tolerate stray code fences
        cleaned = _re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=_re.IGNORECASE).strip()
        result = {"greeting": "", "subtitle": "", "hint": "", "prompts": []}
        try:
            parsed = _json.loads(cleaned)
            if isinstance(parsed, dict):
                for k in ("greeting", "subtitle", "hint"):
                    v = parsed.get(k, "")
                    if isinstance(v, str):
                        result[k] = v.strip().strip('"').strip("'")
                # Parse prompts array — keep up to 4 well-formed entries
                raw_prompts = parsed.get("prompts", [])
                if isinstance(raw_prompts, list):
                    cleaned_prompts = []
                    for p in raw_prompts[:4]:
                        if not isinstance(p, dict):
                            continue
                        title = str(p.get("title", "")).strip().strip('"').strip("'")
                        prompt_text = str(p.get("prompt", "")).strip().strip('"').strip("'")
                        if title and prompt_text:
                            cleaned_prompts.append({"title": title, "prompt": prompt_text})
                    result["prompts"] = cleaned_prompts
        except Exception:
            logger.warning(f"Greeting JSON parse failed; raw response: {raw[:200]}")

        if len(state._GREETING_CACHE) >= state._GREETING_CACHE_MAX:
            state._GREETING_CACHE.clear()
        state._GREETING_CACHE[cache_key] = result
        return result
    except Exception as e:
        logger.warning(f"Greeting endpoint failed (returning empty): {e}")
        return _EMPTY_GREETING
