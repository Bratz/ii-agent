"""One-shot script: update Vikram's channel-health skill with timeout-safe commands.

Run after server restart:
    python scripts/update_vikram_skill.py
"""
import requests
import json

API = "http://localhost:9001"
DEVICE_ID = "6c89d56b-e754-49b4-acda-eceb8bf24a8e"
VIKRAM_AGENT_ID = "53d42170-b5fc-4e67-b20a-ca21c0495cce"

SKILL_TEXT = """# Channel Health Check

Shell: Git Bash (MSYS2) on Windows.
CRITICAL: ALL curl/HTTP commands MUST include --connect-timeout 5 --max-time 10 to prevent hanging.
NEVER run curl without a timeout flag.

IMPORTANT: Do NOT curl localhost:9001 (the ii-agent server). During office chat,
YOU are running inside that server — curling it will timeout because the server
is busy processing your turn. This is NOT a real outage.

Run these checks in order:

Step 1 - MCP Banking Service Health:
bash: curl -s --connect-timeout 5 --max-time 10 -o /dev/null -w "%{http_code} %{time_total}s" http://localhost:8082/health 2>/dev/null || echo "UNREACHABLE"
bash: curl -s --connect-timeout 5 --max-time 10 -o /dev/null -w "%{http_code} %{time_total}s" http://localhost:8084/mcp 2>/dev/null || echo "UNREACHABLE"

Step 2 - External Connectivity:
bash: curl -s --connect-timeout 5 --max-time 10 -I -k https://google.com 2>/dev/null | head -3 || echo "NO EXTERNAL ACCESS"

Step 3 - DNS Resolution:
bash: nslookup google.com 2>/dev/null | head -5 || echo "DNS FAILED"

Step 4 - Listening Services (verify ports are up):
bash: netstat -an | grep LISTEN | grep -E ":(9001|8082|8084|5432) " | head -10

Step 5 - Active Connections Summary:
bash: netstat -an | grep ESTABLISHED | wc -l
bash: netstat -an | grep TIME_WAIT | wc -l

Step 6 - Process Count:
bash: tasklist | wc -l

Thresholds:
- MCP Banking response > 2s = WARN, > 5s = CRITICAL
- MCP Banking 5xx = CRITICAL, 4xx = WARN
- No external connectivity = CRITICAL
- ESTABLISHED connections > 200 = WARN
- Process count > 400 = WARN

Report each endpoint as OK / WARN / CRITICAL with HTTP status code and response time.
Include a summary with overall channel health rating.

After completing, if OFFICE_DIR is set:
bash: echo "[$(date +%H:%M)] Vikram: Channel health check complete" >> $OFFICE_DIR/log.md
"""

def main():
    # Find the channel-health skill ID
    r = requests.get(f"{API}/api/agents/{VIKRAM_AGENT_ID}")
    r.raise_for_status()
    agent = r.json()

    skill_id = None
    for s in agent.get("skills", []):
        if s["name"] == "channel-health":
            skill_id = s["id"]
            break

    if not skill_id:
        print("ERROR: channel-health skill not found on Vikram")
        return

    # Update the skill
    r = requests.put(
        f"{API}/api/agents/{VIKRAM_AGENT_ID}/skills/{skill_id}",
        json={"skill_text": SKILL_TEXT},
    )
    r.raise_for_status()
    result = r.json()
    print(f"Updated: {result.get('name')} — text length: {len(result.get('skill_text', ''))}")

if __name__ == "__main__":
    main()
