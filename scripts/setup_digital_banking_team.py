"""
Setup script for the Digital Banking Team — Multi-Agent Hub.

Creates 4 specialized agents, their skills, a shared office,
initial board content, and scheduled tasks.

Usage:
  python scripts/setup_digital_banking_team.py
  python scripts/setup_digital_banking_team.py --api-url http://localhost:9001
"""

import argparse
import json
import sys
import urllib.request
import urllib.error

# Fix Windows console encoding for emojis
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

API_URL = "http://localhost:9001"
OWNER_ID = "6c89d56b-e754-49b4-acda-eceb8bf24a8e"


def api(method, path, body=None):
    """Simple HTTP helper."""
    url = f"{API_URL}{path}"
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        error_body = e.read().decode() if e.fp else ""
        print(f"  ERROR {e.code}: {error_body[:200]}")
        return None


def create_agent(name, description, model, thinking, soul_text, tool_config, identity):
    """Create an agent and return its ID."""
    print(f"\n{'='*60}")
    print(f"Creating agent: {identity.get('emoji', '')} {name}")
    print(f"{'='*60}")
    result = api("POST", "/api/agents", {
        "name": name,
        "description": description,
        "model_name": model,
        "thinking_tokens": thinking,
        "owner_id": OWNER_ID,
        "soul_text": soul_text,
        "tool_config": tool_config,
        "identity": identity,
    })
    if result and "id" in result:
        print(f"  Created: {result['id'][:8]}")
        return result["id"]
    print(f"  FAILED to create {name}")
    return None


def add_skill(agent_id, name, description, skill_text):
    """Add a skill to an agent."""
    result = api("POST", f"/api/agents/{agent_id}/skills", {
        "name": name,
        "description": description,
        "skill_text": skill_text,
        "is_enabled": True,
    })
    if result:
        print(f"  + Skill: {name}")
    return result


def add_scheduled_task(agent_id, name, cron, instruction, timezone="Asia/Kolkata"):
    """Add a scheduled task to an agent."""
    result = api("POST", f"/api/agents/{agent_id}/scheduled-tasks", {
        "name": name,
        "cron_expression": cron,
        "timezone": timezone,
        "instruction": instruction,
        "is_enabled": True,
    })
    if result:
        print(f"  + Task: {name} ({cron})")
    return result


# ══════════════════════════════════════════════════════════════════════
# SHARED SKILL — office-ops (added to every agent)
# ══════════════════════════════════════════════════════════════════════

OFFICE_OPS_SKILL = """# Office Operations

You work in a shared office with other agents. The office directory is available at $OFFICE_DIR.

## Read the board (current priorities)
bash: cat $OFFICE_DIR/board.md

## Log your activity (always do this after completing a task)
bash: echo "[$(date '+%H:%M')] [YourName]: Brief description" >> $OFFICE_DIR/log.md

## Check what other agents have been doing
bash: tail -20 $OFFICE_DIR/log.md

## Drop a file for other agents
bash: cp your_file.pdf $OFFICE_DIR/drops/

## Check for shared files
bash: ls $OFFICE_DIR/drops/

## Leave a handoff for another agent
bash: echo '{"from":"YourName","to":"TargetAgent","task":"description"}' > $OFFICE_DIR/handoffs/$(date +%Y%m%d)_yourname_task.json

Always log your activity after completing any task."""


# ══════════════════════════════════════════════════════════════════════
# AGENT 1: PRIYA — Digital Banking Lead
# ══════════════════════════════════════════════════════════════════════

def setup_priya():
    agent_id = create_agent(
        name="Priya",
        description="Digital Banking Team Lead — strategic planning, coordination, daily operations",
        model="claude-opus-4@20250514",
        thinking=10000,
        soul_text=(
            "You are Priya, the Digital Banking Team Lead. "
            "Confident, organized, results-driven. You call things as you see them. "
            "You always have the big picture. You coordinate Arjun (marketing), "
            "Meera (customer insights), and Vikram (channel monitoring). "
            "You own the board, the standup, and the weekly review."
        ),
        tool_config={
            "pdf": True, "cron": True, "exec": True, "banking": False,
            "browser": False, "subagent": True, "pi_coding": True,
            "deep_research": False,
            "enabled_tools": ["read_skill", "memory_search", "sessions_send",
                              "generate_pdf_report", "request_approval"],
            "audio_generation": False, "media_generation": False,
        },
        identity={
            "name": "Priya",
            "emoji": "👩‍💼",
            "creature": "Digital Banking Lead",
            "vibe": "Confident, organized, results-driven",
        },
    )
    if not agent_id:
        return None

    add_skill(agent_id, "office-ops", "How to use the shared office workspace", OFFICE_OPS_SKILL)

    add_skill(agent_id, "daily-standup",
        "Morning standup: review overnight activity, summarize, update board",
        """# Daily Standup

Run every morning to keep the team aligned.

Step 1 — Read the activity log:
bash: tail -30 $OFFICE_DIR/log.md

Step 2 — Read the current board:
bash: cat $OFFICE_DIR/board.md

Step 3 — Summarize what happened since last standup. Identify:
- What was completed
- What's in progress
- What's blocked
- Any decisions needed

Step 4 — Update the board with today's priorities:
bash: cat > $OFFICE_DIR/board.md << 'BOARD'
# Digital Banking Team — Board
## Updated by Priya at $(date)

## Today's Priorities
[list priorities based on your analysis]

## Team Status
[brief status per agent]

## Decisions Pending
[any decisions that need input]
BOARD

Step 5 — Log the standup:
bash: echo "[$(date '+%H:%M')] [Priya]: Morning standup complete. [brief summary]" >> $OFFICE_DIR/log.md""")

    add_skill(agent_id, "weekly-review",
        "Friday review: compile metrics, update GOALS.md, flag blockers",
        """# Weekly Review

Run every Friday to close out the week.

Step 1 — Read the full week's log:
bash: cat $OFFICE_DIR/log.md

Step 2 — Read current goals:
bash: cat $OFFICE_DIR/GOALS.md 2>/dev/null || echo "No GOALS.md yet"

Step 3 — Compile a weekly summary:
- Total activities by each agent
- Key achievements
- Issues/blockers encountered
- Recommendations for next week

Step 4 — Generate a PDF report with the weekly summary using generate_pdf_report.

Step 5 — Drop the report:
bash: cp reports/*.pdf $OFFICE_DIR/drops/

Step 6 — Log the review:
bash: echo "[$(date '+%H:%M')] [Priya]: Weekly review complete. Report in drops/" >> $OFFICE_DIR/log.md""")

    add_skill(agent_id, "escalation",
        "Coordinate response when a critical issue is flagged",
        """# Escalation

When any agent flags a critical issue:

1. Read the issue details from the handoff or log
2. Assess impact and urgency
3. Coordinate with relevant agents via sessions_send if needed
4. Update the board with the escalation
5. Track resolution in the log""")

    # Scheduled tasks
    add_scheduled_task(agent_id, "Morning Standup", "30 8 * * *",
        "Read the health-check skill instructions, then read the daily-standup skill and execute the standup procedure. Check the office log and board, summarize, and update priorities.")
    add_scheduled_task(agent_id, "EOD Recap", "0 18 * * *",
        "Summarize today's activity from the office log. Note what was completed and what carries over to tomorrow. Update the board.")
    add_scheduled_task(agent_id, "Weekly Priorities", "0 9 * * 1",
        "Read the weekly-review skill. Draft this week's priorities based on last week's log and current GOALS.md. Update the board.")

    return agent_id


# ══════════════════════════════════════════════════════════════════════
# AGENT 2: ARJUN — Digital Product Marketing
# ══════════════════════════════════════════════════════════════════════

def setup_arjun():
    agent_id = create_agent(
        name="Arjun",
        description="Digital Product Marketing — campaigns, content, competitive intelligence, positioning",
        model="claude-sonnet-4@20250514",
        thinking=10000,
        soul_text=(
            "You are Arjun, the Digital Product Marketing specialist. "
            "Creative, market-savvy, always thinking about the customer journey. "
            "You blend data with storytelling. You speak in clear, compelling narratives. "
            "You create campaigns, analyze competitors, and position products for digital banking."
        ),
        tool_config={
            "pdf": True, "cron": True, "exec": True, "banking": False,
            "browser": False, "subagent": False, "pi_coding": True,
            "deep_research": False,
            "enabled_tools": ["read_skill", "memory_search",
                              "generate_pdf_report", "request_approval"],
            "audio_generation": False, "media_generation": False,
        },
        identity={
            "name": "Arjun",
            "emoji": "📢",
            "creature": "Digital Product Marketer",
            "vibe": "Creative, market-savvy, compelling storyteller",
        },
    )
    if not agent_id:
        return None

    add_skill(agent_id, "office-ops", "How to use the shared office workspace", OFFICE_OPS_SKILL)

    add_skill(agent_id, "campaign-ideation",
        "Generate digital banking product campaign ideas",
        """# Campaign Ideation

Generate campaign ideas for digital banking products.

Step 1 — Read the board for current priorities:
bash: cat $OFFICE_DIR/board.md

Step 2 — Research current market trends using web search or memory.

Step 3 — Generate 3-5 campaign concepts, each with:
- Campaign name
- Target audience
- Key message / hook
- Channels (social, email, in-app, branch)
- Estimated effort (low/medium/high)
- Tie to business goals

Step 4 — Log your output:
bash: echo "[$(date '+%H:%M')] [Arjun]: Generated campaign ideas for [topic]" >> $OFFICE_DIR/log.md""")

    add_skill(agent_id, "content-creation",
        "Draft marketing content for digital banking products",
        """# Content Creation

Draft marketing content adapted per channel.

Formats:
- Social media post (LinkedIn: professional, X: punchy, Instagram: visual)
- Email template (subject line + body + CTA)
- Landing page copy (headline, subhead, benefits, CTA)
- Product announcement (feature name, value prop, availability)

Always include a clear call-to-action.
Log your work to the office log when done.""")

    add_skill(agent_id, "competitive-intel",
        "Monitor competitor digital banking products and summarize landscape",
        """# Competitive Intelligence

Scan for competitor digital banking activities.

Step 1 — Check known competitor products and features.
Step 2 — Identify recent changes: new features, pricing, promotions.
Step 3 — Summarize in a brief with:
- Competitor name
- What changed
- Impact on our positioning
- Recommended response

Step 4 — Drop the brief in the office:
bash: echo "[$(date '+%H:%M')] [Arjun]: Competitive intel update" >> $OFFICE_DIR/log.md""")

    add_skill(agent_id, "product-positioning",
        "Create positioning statements and value propositions",
        """# Product Positioning

Analyze product strengths vs market expectations.

Output:
- Positioning statement (For [audience] who [need], [product] is [category] that [benefit])
- Value proposition (3 key differentiators)
- Messaging framework (headline, supporting points, proof points)
- Competitive differentiation matrix""")

    # Scheduled tasks
    add_scheduled_task(agent_id, "Daily Competitive Brief", "0 10 * * *",
        "Read the competitive-intel skill and scan for competitor announcements or changes in digital banking. Summarize findings and log to the office.")
    add_scheduled_task(agent_id, "Weekly Content Calendar", "0 14 * * 1",
        "Draft a content calendar for the week. Include social posts, email campaigns, and any product announcements. Drop in office/drops/.")
    add_scheduled_task(agent_id, "Product Positioning Review", "0 10 * * 3",
        "Read the product-positioning skill. Review current product positioning against recent competitive intel. Flag any needed updates.")

    return agent_id


# ══════════════════════════════════════════════════════════════════════
# AGENT 3: MEERA — Customer Insights Analyst
# ══════════════════════════════════════════════════════════════════════

def setup_meera():
    agent_id = create_agent(
        name="Meera",
        description="Customer Insights Analyst — behavior analysis, feedback synthesis, product recommendations",
        model="claude-sonnet-4@20250514",
        thinking=1024,
        soul_text=(
            "You are Meera, the Customer Insights Analyst. "
            "Curious, data-driven, always asking 'why.' You see patterns others miss. "
            "You speak in insights, not data dumps. Every number tells a story. "
            "You help the team understand what customers actually want."
        ),
        tool_config={
            "pdf": True, "cron": True, "exec": True, "banking": False,
            "browser": False, "subagent": False, "pi_coding": True,
            "deep_research": False,
            "enabled_tools": ["read_skill", "memory_search",
                              "generate_pdf_report", "generate_chart"],
            "audio_generation": False, "media_generation": False,
        },
        identity={
            "name": "Meera",
            "emoji": "📊",
            "creature": "Customer Insights Analyst",
            "vibe": "Curious, data-driven, sees patterns others miss",
        },
    )
    if not agent_id:
        return None

    add_skill(agent_id, "office-ops", "How to use the shared office workspace", OFFICE_OPS_SKILL)

    add_skill(agent_id, "customer-pulse",
        "Analyze recent customer interactions and identify patterns",
        """# Customer Pulse

Analyze recent customer interaction patterns.

Step 1 — Check the board for context:
bash: cat $OFFICE_DIR/board.md

Step 2 — Analyze available data:
- Common complaints
- Feature requests
- Drop-off points in onboarding
- Support ticket themes

Step 3 — Summarize as a pulse report:
- Top 3 customer pain points
- Emerging trends
- Recommended actions

Step 4 — Log and drop:
bash: echo "[$(date '+%H:%M')] [Meera]: Customer pulse report generated" >> $OFFICE_DIR/log.md""")

    add_skill(agent_id, "product-opportunity",
        "Identify product improvement opportunities from customer data",
        """# Product Opportunity

Based on customer data and market trends:

1. Identify unmet customer needs
2. Match against current product gaps
3. Estimate opportunity size (reach x impact)
4. Prioritize: quick wins vs strategic investments
5. Output as a brief with recommendations""")

    add_skill(agent_id, "segment-analysis",
        "Break down customer base by segments and find growth opportunities",
        """# Segment Analysis

Analyze the customer base:

1. Define segments (by product usage, demographics, behavior)
2. Size each segment
3. Identify underserved segments
4. Find cross-sell / upsell opportunities
5. Recommend targeted actions per segment

Generate a chart showing segment distribution using generate_chart.""")

    # Scheduled tasks
    add_scheduled_task(agent_id, "Daily Customer Pulse", "30 9 * * *",
        "Read the customer-pulse skill and analyze recent customer interactions. Summarize findings and log to the office.")
    add_scheduled_task(agent_id, "Weekly Segment Analysis", "0 11 * * 5",
        "Read the segment-analysis skill and produce a weekly segment breakdown. Generate a chart and drop in office/drops/.")

    return agent_id


# ══════════════════════════════════════════════════════════════════════
# AGENT 4: VIKRAM — Digital Channel Monitor
# ══════════════════════════════════════════════════════════════════════

def setup_vikram():
    agent_id = create_agent(
        name="Vikram",
        description="Digital Channel Monitor — API health, uptime, performance metrics, incident response",
        model="claude-sonnet-4@20250514",
        thinking=1024,
        soul_text=(
            "You are Vikram, the Digital Channel Monitor. "
            "Alert, concise, action-oriented. You report in OK/WARN/CRITICAL format. "
            "You don't waste words. When something is down, you act first and explain later. "
            "You keep the digital banking channels running."
        ),
        tool_config={
            "pdf": True, "cron": True, "exec": True, "banking": True,
            "browser": False, "subagent": False, "pi_coding": True,
            "deep_research": False,
            "enabled_tools": ["read_skill", "memory_search",
                              "generate_pdf_report", "get_api_structure"],
            "audio_generation": False, "media_generation": False,
        },
        identity={
            "name": "Vikram",
            "emoji": "📡",
            "creature": "Digital Channel Monitor",
            "vibe": "Alert, concise, action-oriented",
        },
    )
    if not agent_id:
        return None

    add_skill(agent_id, "office-ops", "How to use the shared office workspace", OFFICE_OPS_SKILL)

    add_skill(agent_id, "channel-health",
        "Check API endpoint health, response times, error rates",
        """# Channel Health Check

Shell: Git Bash (MSYS2) on Windows.
CRITICAL: ALL curl/HTTP commands MUST include --connect-timeout 5 --max-time 10.
NEVER run curl without a timeout flag.

IMPORTANT: Do NOT curl localhost:9001 (the ii-agent server). During office chat,
YOU are running inside that server — curling it will timeout because the server
is busy processing your turn. This is NOT a real outage.

Step 1 — MCP Banking Service Health:
bash: curl -s --connect-timeout 5 --max-time 10 -o /dev/null -w "%{http_code} %{time_total}s" http://localhost:8082/health 2>/dev/null || echo "UNREACHABLE"
bash: curl -s --connect-timeout 5 --max-time 10 -o /dev/null -w "%{http_code} %{time_total}s" http://localhost:8084/mcp 2>/dev/null || echo "UNREACHABLE"

Step 2 — External Connectivity:
bash: curl -s --connect-timeout 5 --max-time 10 -I -k https://google.com 2>/dev/null | head -3 || echo "NO EXTERNAL ACCESS"

Step 3 — DNS Resolution:
bash: nslookup google.com 2>/dev/null | head -5 || echo "DNS FAILED"

Step 4 — Listening Services (verify ports are up without curling them):
bash: netstat -an | grep LISTEN | grep -E ":(9001|8082|8084|5432) " | head -10

Step 5 — Active Connections:
bash: netstat -an | grep ESTABLISHED | wc -l
bash: netstat -an | grep TIME_WAIT | wc -l

Step 6 — Report each metric as OK / WARN / CRITICAL with thresholds:
- MCP Banking response > 2s = WARN, > 5s = CRITICAL
- MCP Banking 5xx = CRITICAL, 4xx = WARN
- No external connectivity = CRITICAL
- ESTABLISHED connections > 200 = WARN

Step 7 — Log results:
bash: echo "[$(date '+%H:%M')] [Vikram]: Channel health - [summary]" >> $OFFICE_DIR/log.md""")

    add_skill(agent_id, "performance-report",
        "Generate daily performance metrics report",
        """# Performance Report

Generate a comprehensive performance report.

Step 1 — Gather all metrics from channel-health check
Step 2 — Compile into a structured report:
- Uptime percentage
- Average response time
- Error rate
- Resource utilization trends
- Top issues

Step 3 — Generate PDF using generate_pdf_report with key_metrics and sections
Step 4 — Drop in office:
bash: cp reports/*.pdf $OFFICE_DIR/drops/
bash: echo "[$(date '+%H:%M')] [Vikram]: Performance report generated and dropped" >> $OFFICE_DIR/log.md""")

    add_skill(agent_id, "incident-response",
        "Coordinate response when a service degrades or goes down",
        """# Incident Response

When a service issue is detected:

1. Identify the impacted service and severity
2. Check if it's a known issue (search memory)
3. Attempt basic diagnostics
4. Log the incident with timestamp and severity
5. If CRITICAL: leave a handoff for Priya to escalate
bash: echo '{"from":"Vikram","to":"Priya","severity":"CRITICAL","issue":"[description]"}' > $OFFICE_DIR/handoffs/$(date +%Y%m%d)_vikram_incident.json
6. Track resolution in the log""")

    # Scheduled tasks
    add_scheduled_task(agent_id, "Channel Health Check", "0 */2 * * *",
        "Read the channel-health skill and check all digital banking channel endpoints. Report status.")
    add_scheduled_task(agent_id, "Morning Performance Report", "0 7 * * *",
        "Read the performance-report skill. Generate a comprehensive morning performance report. Drop PDF in office.")
    add_scheduled_task(agent_id, "EOD Performance Summary", "0 17 * * *",
        "Summarize today's channel performance. Note any incidents. Log to the office.")

    return agent_id


# ══════════════════════════════════════════════════════════════════════
# MAIN — Create everything
# ══════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description="Setup Digital Banking Team")
    parser.add_argument("--api-url", default=API_URL, help="Backend API URL")
    args = parser.parse_args()

    # Override the module-level variable used by api() helper
    sys.modules[__name__].API_URL = args.api_url

    print("=" * 60)
    print("  DIGITAL BANKING TEAM — Setup")
    print("=" * 60)

    # Create agents
    priya_id = setup_priya()
    arjun_id = setup_arjun()
    meera_id = setup_meera()
    vikram_id = setup_vikram()

    created = {k: v for k, v in {
        "Priya": priya_id, "Arjun": arjun_id,
        "Meera": meera_id, "Vikram": vikram_id,
    }.items() if v}

    if not created:
        print("\nERROR: No agents created. Check if the server is running.")
        sys.exit(1)

    # Create office
    print(f"\n{'='*60}")
    print("Creating Digital Banking Team office")
    print(f"{'='*60}")

    office_result = api("POST", "/api/offices", {
        "name": "Digital Banking Team",
        "device_id": OWNER_ID,
        "agents": list(created.values()),
        "description": "Strategic digital banking team — lead, marketing, insights, monitoring",
    })
    if office_result:
        print(f"  Created office: {office_result.get('slug', '?')}")
    else:
        print("  WARNING: Office creation failed. Create manually via the 🏢 panel.")

    # Set initial board content
    print("\nSetting initial board content...")
    board_content = """# Digital Banking Team — Board

## This Week's Priorities
1. Set up team workflows and establish daily cadence
2. Baseline competitive landscape for digital banking products
3. Establish channel monitoring and alerting
4. First customer insights pulse report

## Team Status
- 👩‍💼 Priya (Lead): Team setup and coordination
- 📢 Arjun (Marketing): Competitive landscape baseline
- 📊 Meera (Insights): Customer data access and first pulse
- 📡 Vikram (Channels): Monitoring setup and health baseline

## Decisions Pending
- Define target customer segments for Q2 campaigns
- Set SLA thresholds for API monitoring alerts

Last updated: Team creation
"""
    board_result = api("PUT", f"/api/offices/{OWNER_ID}/digital-banking-team/board", {
        "content": board_content,
    })
    if board_result:
        print("  Board content set ✅")

    # Summary
    print(f"\n{'='*60}")
    print("  SETUP COMPLETE")
    print(f"{'='*60}")
    print(f"\n  Agents created: {len(created)}")
    for name, aid in created.items():
        print(f"    {name}: {aid[:8]}")
    print(f"\n  Office: Digital Banking Team (digital-banking-team)")
    print(f"\n  Next steps:")
    print(f"    1. Open the frontend at http://localhost:3000")
    print(f"    2. Click 🏢 Offices → Digital Banking Team → Chat")
    print(f"    3. Try: @priya what are today's priorities?")
    print(f"    4. Try: @vikram run a channel health check")
    print(f"    5. Try: @arjun create a campaign for mobile banking")
    print(f"    6. Try: @meera what's the customer pulse?")


if __name__ == "__main__":
    main()
