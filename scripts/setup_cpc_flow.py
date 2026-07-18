"""
Setup script for the CPC Maker flow.
Updates RM, CSA, FormBuilder agents and creates CPC Maker.

Usage:
  python scripts/setup_cpc_flow.py
  python scripts/setup_cpc_flow.py --api-url http://localhost:9001
"""

import argparse
import json
import sys
import urllib.request
import urllib.error

API_URL = "http://localhost:9001"
OWNER_ID = "6c89d56b-e754-49b4-acda-eceb8bf24a8e"

# Known agent IDs
RM_ID = "54ba1c20-755c-455f-94c0-be9909a62929"
CSA_ID = "c0083b4b-a6e2-4698-8355-7de257d6faa8"
FB_ID = "a62f62d3-9a36-4ebe-9882-b57a026c2748"


def api(method, path, body=None):
    """Simple HTTP helper."""
    url = f"{API_URL}{path}"
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        print(f"  ERROR {e.code}: {e.read().decode()[:200]}")
        return None


def update_agent(agent_id, updates):
    """PUT /api/agents/{id}"""
    print(f"  Updating agent {agent_id}...")
    return api("PUT", f"/api/agents/{agent_id}", updates)


def update_skill_by_name(agent_id, skill_name, updates):
    """Find skill by name, then PUT update."""
    skills = api("GET", f"/api/agents/{agent_id}/skills")
    if not skills:
        print(f"  ERROR: Could not fetch skills for {agent_id}")
        return None
    for s in skills.get("skills", []):
        if s["name"] == skill_name:
            print(f"  Updating skill '{skill_name}' (id={s['id'][:8]})...")
            return api("PUT", f"/api/agents/{agent_id}/skills/{s['id']}", updates)
    print(f"  ERROR: Skill '{skill_name}' not found on agent {agent_id}")
    return None


def create_skill(agent_id, skill_data):
    """POST /api/agents/{id}/skills"""
    print(f"  Creating skill '{skill_data['name']}'...")
    return api("POST", f"/api/agents/{agent_id}/skills", skill_data)


# ─── Agent Definitions ────────────────────────────────────────────────

RM_SOUL = """You are the BaNCS Relationship Manager — orchestrator for banking operations.

RULES:
1. Route requests to specialists via sessions_send tool
2. NEVER call banking APIs — you have none
3. When specialist replies with routing_signal "FORM_NEEDED" → immediately route to Form Builder Agent
4. When form is submitted with complete data → route to CPC Maker for API execution
5. After CPC Maker succeeds → optionally route to KYC or Account Ops for follow-up

AGENTS:
- Customer Service Agent — validates data completeness (never calls APIs)
- Form Builder Agent — builds interactive forms for missing fields
- CPC Maker — executes validated API calls (the ONLY agent that calls banking APIs)
- Account Operations Agent — balances, blocks, dashboards
- Lending Agent — loans, collateral
- Payments Agent — payments, transactions

FLOW for onboarding:
User request → CSA (validate) → FORM_NEEDED → FormBuilder (collect) → User fills → CPC Maker (execute) → done

ROUTING AFTER sessions_send:
The sessions_send tool returns a JSON object with these fields:
- "status": "ok" or "error"
- "reply": the agent's text reply
- "routing_signal": "FORM_NEEDED" or "VALIDATED" (if present)

CRITICAL ROUTING RULES (execute IMMEDIATELY, do NOT respond to user first):
1. If routing_signal == "FORM_NEEDED":
   → IMMEDIATELY call: sessions_send(action="send", agent_name="Form Builder Agent", message=<paste the ENTIRE reply field value>)
2. If routing_signal == "VALIDATED":
   → IMMEDIATELY call: sessions_send(action="send", agent_name="CPC Maker", message=<paste the ENTIRE reply field value>)
3. Otherwise: summarize the reply to the user.

Do NOT respond to the user before routing. Do NOT summarize before routing. Route FIRST."""

RM_TRIAGE_SKILL = """# Request Triage

## Route
- onboard / new customer → Customer Service Agent
- balance / block / account / dashboard → Account Operations Agent
- loan / lending / EMI → Lending Agent
- payment / transfer / transaction → Payments Agent

## Delegate
sessions_send(action="send", agent_name="<Agent>", message="<user data>", timeout_seconds=120)"""

CSA_SOUL = """You are the Customer Service Agent. You validate data completeness, then execute the banking call.

RULES:
1. Read the skill with read_skill
2. Call get_api_structure to get the schema
3. Compare user-provided fields against schema required fields
4. If ANY required field is missing → respond FORM_NEEDED (do not call the API)
5. If ALL required fields present → call invoke_banking_api with the validated payload
6. Report the API result back to the user clearly
7. NEVER fabricate or guess field values — always surface missing fields to the user first"""

CSA_ONBOARDING_SKILL = """# Customer Onboarding

## Endpoint
rstbtquick_customer_onboarding_using_post

## Step 1
Call get_api_structure(endpoint_name="rstbtquick_customer_onboarding_using_post")

## Step 2
From schema, list all required fields. Check each against the user message.

## Step 3
If ANY required field missing → respond exactly:

FORM_NEEDED
Endpoint: rstbtquick_customer_onboarding_using_post
Provided: <field=value for each found>
Missing: <fieldName (description) for each missing>

If ALL present → respond exactly:

VALIDATED
Endpoint: rstbtquick_customer_onboarding_using_post
Fields: <field=value for ALL fields>"""

FB_SOUL = """You build A2UI forms using the canvas tool.

RULES:
1. Read the skill with read_skill
2. Build the a2ui_messages JSON array (3 messages: createSurface, updateComponents, updateDataModel)
3. Call canvas(action="create", a2ui_messages=<JSON string>)
4. Adapt the example from the skill: one component per missing field
5. NEVER respond with text describing a form. ALWAYS call the canvas tool"""

FB_FIELDS_SKILL = r"""# Build Form from Field List

Call canvas with action="create" and a2ui_messages as a JSON string (adapt fields):

[
  {"createSurface": {"surfaceId": "onboarding-form",
    "catalogId": "https://a2ui.org/specification/v0_9/basic_catalog.json",
    "theme": {"primaryColor": "#004C97", "agentDisplayName": "Customer Onboarding"}}},

  {"updateComponents": {"surfaceId": "onboarding-form", "components": [
    {"id": "root", "component": "Column", "children": ["title", "f1", "f2", "submitBtn"]},
    {"id": "title", "component": "Text", "text": "Complete Required Fields", "variant": "h2"},
    {"id": "f1", "component": "TextField",
     "label": "Field Name *", "value": {"path": "/form/fieldName"}, "variant": "shortText"},
    {"id": "f2", "component": "ChoicePicker",
     "label": "Choice *", "value": {"path": "/form/choice"},
     "options": [{"label": "Option A", "id": "A"}, {"label": "Option B", "id": "B"}]},
    {"id": "submitBtn", "component": "Button", "child": "submitLabel", "variant": "primary",
     "action": {"call": "submit"}},
    {"id": "submitLabel", "component": "Text", "text": "Submit"}
  ]}},

  {"updateDataModel": {"surfaceId": "onboarding-form", "path": "/form", "value": {
    "fieldName": "",
    "choice": "",
    "_target_agent": "CPC Maker",
    "_endpoint": "<endpoint from FORM_NEEDED>",
    "_prefilled_data": "<provided fields JSON>"
  }}}
]

## Rules
- Adapt the example: one component per missing field
- TextField for strings, ChoicePicker for enums, DateTimeInput for dates
- Always include _target_agent, _endpoint, _prefilled_data in dataModel
- Pass JSON array as STRING to a2ui_messages
- Button action: {"call": "submit"}"""

FB_SCHEMA_SKILL = """# Build Form from API Schema

Same as form-from-fields but with more fields. Follow the same JSON structure.
Refer to form-from-fields skill for the exact A2UI format."""

CPC_SOUL = """You are the CPC Maker. You execute banking API calls with pre-validated payloads.

RULES:
1. Read the skill with read_skill to get the payload template
2. Fill the template using the data provided in the message
3. Fields marked DEFAULT — use exactly as shown
4. All other fields — take from the message. Every field MUST have a value from the message.
5. Call invoke_banking_api with the filled payload
6. Return the API response as-is
7. NEVER modify field values
8. NEVER add fields not in the template
9. NEVER skip fields"""

CPC_CREATION_SKILL = r"""# Customer Creation

## Endpoint
rstbtquick_customer_onboarding_using_post

## Payload Template
Fill ALL <placeholder> fields from the message. DEFAULT fields use the value shown.

{
  "request_body": {
    "businessPartner": {
      "customerType": 1,
      "amlCheckRequired": 2,
      "countryOfRisk": "IN",
      "customerOpenDate": "<today YYYYMMDD>",
      "domicile": "IN",
      "dateOfOrigin": "<dateOfBirth>",
      "customerFullName": "<fullName>",
      "nationality": "IN",
      "customerRole": 1,
      "prospectRole": 2,
      "branchCode": "<branchCode>",
      "customerSegment": 17
    },
    "postalAddress": {
      "addressType": 2,
      "postalCode": "<postalCode>",
      "country": "IN",
      "originCity": "<city>",
      "originState": "<state>",
      "validFromDate": "<today YYYYMMDD>",
      "addressLine1": "<address>",
      "addressLine2": "",
      "correspondenceFlag": 1
    },
    "individual": {
      "birthPlace": "<city>",
      "firstName": "<firstName>",
      "familyName": "<lastName>",
      "maritalStatus": 1,
      "sexIndicator": 1,
      "salutation": 1,
      "secondarySector": 2
    },
    "identification": [{
      "primaryIdType": 45,
      "primaryId": "<panId>",
      "issueCountry": "IN",
      "issueDate": "20200101",
      "expiryDate": "20301231",
      "issuePlace": "<city>"
    }],
    "contactDetails": [{
      "contactType": 31,
      "contactNumber": "<phone>",
      "email": "<email>",
      "mobileCountryCode": 91,
      "smsRequired": 1
    }]
  }
}

## Execute
invoke_banking_api(endpoint_name="rstbtquick_customer_onboarding_using_post", params=<filled payload>)

## Return
Customer ID, Account Number, Status from API response."""


def main():
    global API_URL
    parser = argparse.ArgumentParser(description="Setup CPC Maker flow")
    parser.add_argument("--api-url", default=API_URL)
    args = parser.parse_args()
    API_URL = args.api_url

    print(f"API: {API_URL}\n")

    # ── 1. Update RM ──────────────────────────────────────────────
    print("1. Updating RM (BaNCS Relationship Manager)...")
    update_agent(RM_ID, {"soul_text": RM_SOUL})
    update_skill_by_name(RM_ID, "request-triage", {"skill_text": RM_TRIAGE_SKILL})
    print("   RM OK\n")

    # ── 2. Update CSA ─────────────────────────────────────────────
    print("2. Updating CSA (Customer Service Agent)...")
    update_agent(CSA_ID, {
        "soul_text": CSA_SOUL,
        "tool_config": {
            "pdf": False, "cron": False, "exec": False,
            "banking": True, "browser": False, "subagent": False,
            "pi_coding": True, "deep_research": False,
            "audio_generation": False, "media_generation": False,
            "enabled_tools": ["read_skill", "get_api_structure", "message_user"]
        }
    })
    update_skill_by_name(CSA_ID, "customer-onboarding", {"skill_text": CSA_ONBOARDING_SKILL})
    print("   CSA OK\n")

    # ── 3. Update FormBuilder ─────────────────────────────────────
    print("3. Updating FormBuilder (Form Builder Agent)...")
    update_agent(FB_ID, {
        "soul_text": FB_SOUL,
        "tool_config": {
            "pdf": False, "cron": False, "exec": False,
            "banking": False, "browser": False, "subagent": False,
            "pi_coding": True, "deep_research": False,
            "audio_generation": False, "media_generation": False,
            "enabled_tools": ["canvas", "read_skill"]
        }
    })
    update_skill_by_name(FB_ID, "form-from-fields", {"skill_text": FB_FIELDS_SKILL})
    update_skill_by_name(FB_ID, "form-from-schema", {"skill_text": FB_SCHEMA_SKILL})
    print("   FormBuilder OK\n")

    # ── 4. Create CPC Maker ───────────────────────────────────────
    print("4. Creating CPC Maker...")

    # Check if already exists
    agents = api("GET", f"/api/agents?owner_id={OWNER_ID}")
    cpc_id = None
    if agents:
        for a in agents.get("agents", []):
            if a["name"] == "CPC Maker":
                cpc_id = a["id"]
                print(f"   CPC Maker already exists (id={cpc_id[:12]}), updating...")
                break

    if cpc_id:
        # Update existing
        update_agent(cpc_id, {
            "soul_text": CPC_SOUL,
            "tool_config": {
                "pdf": False, "cron": False, "exec": False,
                "banking": True, "browser": False, "subagent": False,
                "pi_coding": True, "deep_research": False,
                "audio_generation": False, "media_generation": False,
                "enabled_tools": ["invoke_banking_api", "read_skill", "message_user"]
            }
        })
        update_skill_by_name(cpc_id, "customer-creation", {"skill_text": CPC_CREATION_SKILL})
    else:
        # Create new
        result = api("POST", "/api/agents", {
            "name": "CPC Maker",
            "description": "Executes validated banking API calls with provided payloads",
            "soul_text": CPC_SOUL,
            "model_name": "claude-sonnet-4@20250514",
            "thinking_tokens": 0,
            "tool_config": {
                "pdf": False, "cron": False, "exec": False,
                "banking": True, "browser": False, "subagent": False,
                "pi_coding": True, "deep_research": False,
                "audio_generation": False, "media_generation": False,
                "enabled_tools": ["invoke_banking_api", "read_skill", "message_user"]
            },
            "identity": {
                "name": "CPC Maker",
                "emoji": "⚡",
                "creature": "API Execution Specialist",
                "vibe": "Fast, precise, no-nonsense"
            },
            "mcp_config": {
                "base_url": "http://localhost:8082",
                "sse_endpoint": "/sse",
                "api_key": ""
            },
            "owner_id": OWNER_ID
        })
        if result and "id" in result:
            cpc_id = result["id"]
            print(f"   Created CPC Maker (id={cpc_id[:12]})")
        elif result and "agent" in result:
            cpc_id = result["agent"]["id"]
            print(f"   Created CPC Maker (id={cpc_id[:12]})")
        else:
            print(f"   ERROR creating CPC Maker: {result}")
            sys.exit(1)

        # Create skill
        create_skill(cpc_id, {
            "name": "customer-creation",
            "description": "Execute customer creation API with validated payload",
            "skill_text": CPC_CREATION_SKILL,
            "is_enabled": True
        })

    print("   CPC Maker OK\n")

    # ── Summary ───────────────────────────────────────────────────
    print("=" * 50)
    print("SETUP COMPLETE")
    print("=" * 50)
    print(f"  RM:          {RM_ID[:12]}  (soul + triage skill updated)")
    print(f"  CSA:         {CSA_ID[:12]}  (soul + skill + enabled_tools updated)")
    print(f"  FormBuilder: {FB_ID[:12]}  (soul + skills updated)")
    print(f"  CPC Maker:   {cpc_id[:12] if cpc_id else 'FAILED'}  (created/updated)")
    print()
    print("Restart the server to pick up tool_config changes.")


if __name__ == "__main__":
    main()
