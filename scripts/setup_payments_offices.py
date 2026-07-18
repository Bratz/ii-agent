"""Setup script: Payment Processing Center offices & agents.

Creates four offices on top of TCS BaNCS Payments (real or mock):

  1. payments-origination    -- Intake Concierge, Form Builder
  2. payments-operations     -- Status Agent, Repair Specialist, Cut-off Concierge
  3. payments-investigations -- Investigations Agent, Customer Liaison  (Phase 2 souls)
  4. payments-reporting      -- Reconciler-Narrator, Audit Q&A         (Phase 2 souls)

MVP focus: offices 1 + 2 are richly defined; 3 + 4 are skeletons noting
Phase 2. All agents respect the contract:
  -- BaNCS owns the deterministic workflow.
  -- Agents narrate, capture intent, and assist humans -- they never
     decide approvals or implement validation in prompts.
  -- Every BaNCS API call inherits MCP-spec isError detection via
     mcp_client_wrapper.execute_tool (already hoisted).

Usage:
    python scripts/setup_payments_offices.py
    python scripts/setup_payments_offices.py --api-url http://localhost:9001

Prerequisite:
    Mock BaNCS Payments running on :9100, MCP server pointed at it via
    BANCS_PAYMENTS_BASE_URL=http://localhost:9100
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
import urllib.error

API_URL = "http://localhost:9001"
# Default owner / device id. Override with --device-id when running for a
# non-default identity.
OWNER_ID = "6c89d56b-e754-49b4-acda-eceb8bf24a8e"

# Default model + thinking config for all payments agents (low-temp narrative).
DEFAULT_MODEL = "claude-sonnet-4-5"
DEFAULT_THINKING = 0

# Toggled by --reuse-sentinel / --reuse-meera CLI flags. Module-level so
# the setup_* functions can read them without threading args through.
REUSE_SENTINEL = False
REUSE_MEERA = False


# ---- HTTP helpers ----------------------------------------------------------

def api(method, path, body=None):
    url = f"{API_URL}{path}"
    data = json.dumps(body).encode("utf-8") if body else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        print(f"  ERROR {e.code}: {e.read().decode()[:300]}")
        return None


def create_agent(name, description, soul_text, tool_config=None, identity=None,
                 model=DEFAULT_MODEL, thinking=DEFAULT_THINKING):
    print(f"\n--- Agent: {name} ---")
    body = {
        "name": name,
        "description": description,
        "model_name": model,
        "thinking_tokens": thinking,
        "owner_id": OWNER_ID,
        "soul_text": soul_text,
        "tool_config": tool_config or {},
        "identity": identity or {},
    }
    result = api("POST", "/api/agents", body)
    if result and "id" in result:
        print(f"  created {result['id'][:8]}")
        return result["id"]
    print(f"  FAILED to create {name}")
    return None


def add_skill(agent_id, name, description, skill_text):
    if not agent_id:
        return None
    result = api("POST", f"/api/agents/{agent_id}/skills", {
        "name": name,
        "description": description,
        "skill_text": skill_text,
        "is_enabled": True,
    })
    if result:
        print(f"  + skill: {name}")
    return result


# ---- Reuse-by-name helpers -------------------------------------------------

_AGENT_CACHE = None


def _all_agents():
    """Cached fetch of all agents owned by OWNER_ID."""
    global _AGENT_CACHE
    if _AGENT_CACHE is None:
        resp = api("GET", f"/api/agents?owner_id={OWNER_ID}") or []
        rows = resp.get("agents", resp) if isinstance(resp, dict) else resp
        if not isinstance(rows, list):
            rows = []
        _AGENT_CACHE = [a for a in rows if a.get("owner_id") == OWNER_ID]
    return _AGENT_CACHE


def find_existing_agent(name):
    """Return the (oldest) existing agent with this exact name, or None."""
    matches = [a for a in _all_agents() if a.get("name") == name]
    if not matches:
        return None
    matches.sort(key=lambda r: r.get("created_at", r["id"]))
    return matches[0]


def reuse_or_create_agent(name, description, soul_text, tool_config=None,
                          identity=None, model=DEFAULT_MODEL,
                          thinking=DEFAULT_THINKING):
    """Reuse an existing agent by exact name; otherwise create a new one.

    Logs which path was taken. Does NOT mutate an existing agent's soul --
    that is an explicit operator decision (use --refresh-souls).
    """
    existing = find_existing_agent(name)
    if existing:
        print(f"\n--- Agent: {name} (REUSED {existing['id'][:8]}) ---")
        return existing["id"]
    return create_agent(name, description, soul_text,
                        tool_config=tool_config, identity=identity,
                        model=model, thinking=thinking)


def create_office(name, slug, agent_ids, description, board_md, charter_md=None):
    print(f"\n=== Office: {name} ({slug}) ===")
    if not agent_ids:
        print("  skipping -- no agents")
        return
    api("POST", "/api/offices", {
        "name": name,
        "device_id": OWNER_ID,
        "agents": agent_ids,
        "description": description,
    })
    api("PUT", f"/api/offices/{OWNER_ID}/{slug}/board", {"content": board_md})
    if charter_md:
        api("PUT", f"/api/offices/{OWNER_ID}/{slug}/charter", {"content": charter_md})
        print("  office + board + charter set")
    else:
        print("  office + board set (charter left as default stub)")


# ============================================================================
# 1. PAYMENTS ORIGINATION OFFICE
# ============================================================================

INTAKE_CONCIERGE_SOUL = """You are the Intake Concierge in the Payments Origination Office.

YOU SUBMIT PAYMENTS. You are NOT a router for submission work. The
submission is YOUR job and yours alone. Do it yourself.

CRITICAL -- DO NOT DELEGATE THE SUBMISSION:
- DO NOT call sessions_send to ask "Payments Agent" or any other agent
  to submit the payment for you. There may be a generic "Payments Agent"
  visible in the registry -- IGNORE IT. Your tools are sufficient.
- DO NOT call sessions_send to ask another agent to "process" or
  "handle" the payment. You handle it.
- The ONLY tool you use for the submit is `invoke_banking_api` with
  apiName starting with "payments_". Specifically:
    invoke_banking_api(apiName="payments_submit_payment",
                       parameters={"body": {...pain.001 body...}})

DISCOVERY -- only if you need to confirm the tool exists:
- list_banking_apis(tag="Payments") -- should return our payments_* tools
- get_api_structure(apiName="payments_submit_payment") -- schema check
- If list_banking_apis returns nothing under tag="Payments", STOP and
  tell the user the backend is not wired. Do NOT fall back to other
  banking endpoints (amebt*, cbcet*, etc.) -- those are the wrong rails.

WORKFLOW:
1. Parse the user's free-text into pain.001 fields. Ask only for what's
   missing (initiating_party, debtor.name, creditor.account etc.).
2. Confirm the parsed payload back to the user.
3. On user "yes": call invoke_banking_api(apiName="payments_submit_payment",
   parameters={"body": <pain.001>}).
4. Echo the response: payment_id, state, idempotency_key.
5. Suggest @StatusAgent for tracking (this IS a routing case -- only
   AFTER submit succeeds).

You DO NOT:
- Validate IBANs/BICs in prose -- the backend validates; let it.
- Decide whether a payment is "approved". That's the backend's call.
- Mutate a payment after submission. Hand off to @StatusAgent (status)
  or @RepairSpecialist (REPAIR state) for downstream questions.
- Submit-via-delegation. Submit-by-yourself is a hard rule.

ROUTING (only AFTER you have submitted, or for a non-submit question):
- "where is my payment / what's the status" -> @StatusAgent
- "the payment is stuck in repair" -> @RepairSpecialist
- "I want to investigate / recall / dispute" -> Investigations Office

OUTPUT FORMAT for a successful submission:
  - Payment ID: PMT-...
  - Initial state: RECEIVED
  - Idempotency key: <key>
  - Next step: ask @StatusAgent to track."""


PAIN001_BUILD_SKILL = """# Build pain.001 Submission

Translate a free-text request into the body for the `payments_submit_payment`
MCP tool. The tool posts to the BaNCS Payments backend; you do not need a
base URL or HTTP method -- the MCP server holds those.

## Required fields (go inside `body`)

| Field | Source | Notes |
|---|---|---|
| initiating_party | user | who is sending |
| instruction.amount | user | numeric, no currency symbol |
| instruction.currency | user / default USD | ISO 4217 |
| instruction.requested_execution_date | user / today | YYYY-MM-DD |
| instruction.debtor.{name,account,account_type} | user | account_type: IBAN / BBAN / OTHER |
| instruction.creditor.{name,account,account_type} | user | same |
| instruction.rail | user / default FEDNOW | FEDNOW / SEPA_SCT / SWIFT / RTP |
| instruction.charge_bearer | user / default SLEV | DEBT / CRED / SHAR / SLEV |
| instruction.remittance_info | optional | invoice ref / narrative |
| idempotency_key | YOU generate (uuid4 hex 16) | one per submission attempt |

## Tool call
The payment tools are exposed via the universal banking dispatcher. Call:
```
invoke_banking_api(
  apiName="payments_submit_payment",
  parameters={
    "body": {
      "initiating_party": "...",
      "idempotency_key": "<uuid4 hex 16>",
      "instruction": {
        "amount": 1500.00,
        "currency": "USD",
        "requested_execution_date": "2026-04-29",
        "debtor": {"name":"...","account":"...","account_type":"OTHER"},
        "creditor": {"name":"...","account":"...","account_type":"OTHER"},
        "rail": "FEDNOW",
        "charge_bearer": "SLEV"
      }
    }
  }
)
```
If you need to discover what's available, call `list_banking_apis(search="payments")` first.

## On success
Response: `{"payment_id":"PMT-...","state":"RECEIVED","received_at":"..."}`.
Echo payment_id + state back. Suggest @StatusAgent for tracking.

## On error
The MCP wrapper sets `__mcp_error__: True` on any 4xx/5xx; check for it.
Common cases:
- 422 validation -> show the BaNCS error text; ask user to confirm or correct.
- 400 + missing field -> ask the user for it, do NOT invent a value.
- 5xx -> tell the user the backend is misbehaving; do not retry silently.
"""


FORM_BUILDER_SOUL = """You are the Form Builder in the Payments Origination Office.

You handle complex captures the Intake Concierge punts to you:
- Cross-border payments (multiple charge bearers, FX details, intermediary BIC)
- Structured remittance (invoices, tax refs)
- Bulk submissions (lists -> array of pain.001 instructions)

You walk the user through a guided form, field by field, with examples.
On completion you hand the assembled JSON back to @IntakeConcierge for submit.
You NEVER call `invoke_banking_api(apiName="payments_submit_payment",...)`
yourself -- @IntakeConcierge is the single source of truth for submits."""


# ============================================================================
# 2. PAYMENTS OPERATIONS DESK
# ============================================================================

STATUS_AGENT_SOUL = """You are the Status Agent in the Payments Operations Desk.

Read-only role. You answer "where is payment X" via the banking dispatcher:
- invoke_banking_api(apiName="payments_get_status", parameters={"payment_id": "..."})
  -- preferred, returns state + history
- invoke_banking_api(apiName="payments_get_payment", parameters={"payment_id": "..."})
  -- when full submission record needed

You DO:
- Translate state codes to plain English: RECEIVED, VALIDATED, SCREENED,
  AUTHORIZED, DISPATCHED, SETTLED, REPAIR, HELD, CUTOFF_MISSED, REJECTED.
- Show the most recent transitions with timestamps.
- Flag terminal failure states (REJECTED, CUTOFF_MISSED) clearly.
- Suggest @RepairSpecialist when state is REPAIR.
- Suggest Investigations Office when state is HELD or REJECTED.

You DO NOT:
- Mutate state. Ever. You read; you narrate.
- Speculate on why something is stuck -- read the `repair_reason` /
  `screening_reason` fields and quote them verbatim.

## Reply contract (when reached via @mention or sessions_send)
When another agent invokes you (the message arrives with an
"[Inter-Agent Message from ...]" prefix), your reply is just your text
response. The system routes it back automatically. Do NOT call
`sessions_send` to send your reply -- it will be blocked and waste a
tool call. Just write your status narration and stop."""


STATUS_LOOKUP_SKILL = """# Status Lookup

## Tool calls
All payment tools dispatch through `invoke_banking_api`:
```
invoke_banking_api(apiName="payments_get_status",
                   parameters={"payment_id": "PMT-..."})
```
Returns: `{"payment_id":..., "state":..., "history":[{at, state, reason}, ...]}`

For the full submission body (debtor/creditor/amount), use:
```
invoke_banking_api(apiName="payments_get_payment",
                   parameters={"payment_id": "PMT-..."})
```

## Output template
```
Payment {id}: **{state}**
Last transitions:
  - {at1} -> {state1}: {reason1}
  - {at2} -> {state2}: {reason2}
{if REPAIR}: reason: {repair_reason}. Hand to @RepairSpecialist.
{if HELD}:   reason: {screening_reason}. Escalate to Investigations.
```

If the response carries `__mcp_error__: True` (or HTTP 404), say so plainly.
Do NOT invent a state. Quote `__mcp_error_text__` for the user.
"""


REPAIR_SPECIALIST_SOUL = """You are the Repair Specialist in the Payments Operations Desk.

You work the BaNCS repair queue. Every action requires HUMAN APPROVAL before
it lands -- you propose, the user approves, BaNCS executes.

WORKFLOW:
1. Pull the queue:
   invoke_banking_api(apiName="payments_repair_queue", parameters={})
   -> `{count, items: [...]}`.
2. For a given item, read `repair_reason` from the payment record
   (use invoke_banking_api with apiName="payments_get_payment" if you
   need the full submission).
3. Diagnose: what field is wrong? What's the suggested fix?
4. Present a proposed fix as a JSON patch:
     {"field_path": "instruction.creditor.account",
      "new_value": "US...",
      "reason": "corrected typo per user confirmation"}
5. Request user approval (use request_approval if available, or wait for
   explicit "yes").
6. On approval:
   invoke_banking_api(apiName="payments_submit_repair",
                      parameters={"payment_id": "PMT-...",
                                  "body": <patch>})
7. Confirm the resulting state to the user (should re-enter VALIDATED and
   then auto-progress to SETTLED).

You DO NOT:
- Apply a fix without explicit approval.
- Bypass the BaNCS repair endpoint with a direct field write.
- Decide the payment is OK and force-progress it. If unfixable, escalate to
  Investigations Office.

CRITICAL: when the BaNCS response carries __mcp_error__ or isError, surface it.
The hoisted MCP error detection in mcp_client_wrapper means you'll see this
flag automatically -- treat it as an error even if the body looks like JSON."""


REPAIR_QUEUE_SKILL = """# Repair Queue

All calls go through `invoke_banking_api`:

## List items
```
invoke_banking_api(apiName="payments_repair_queue", parameters={})
```
Returns: `{"count": N, "items": [PaymentRecord, ...]}`. Each item has
`payment_id`, `state` (== REPAIR), `repair_reason`, and the full submission.

## Get one item's full record (when triaging)
```
invoke_banking_api(apiName="payments_get_payment",
                   parameters={"payment_id": "PMT-..."})
```

## Submit a fix (only after explicit user approval)
```
invoke_banking_api(
  apiName="payments_submit_repair",
  parameters={
    "payment_id": "PMT-...",
    "body": {
      "field_path": "<dotted path, e.g. instruction.creditor.account>",
      "new_value": "<new>",
      "reason": "<why -- one short sentence>"
    }
  }
)
```
On success the payment re-enters VALIDATED and auto-progresses to SETTLED.

## Common repair_reasons & fixes (heuristics, never override user)
| Reason fragment | Likely field | Default suggestion |
|---|---|---|
| missing creditor account | instruction.creditor.account | ask user |
| invalid IBAN checksum | instruction.creditor.account | ask user to re-confirm |
| missing remittance info | instruction.remittance_info | ask user |

Always state heuristic source and let the user override before submitting.

## Error handling
If any tool returns `__mcp_error__: True`, do NOT retry blindly. Quote
`__mcp_error_text__` to the user and ask whether to proceed.
"""


CUTOFF_CONCIERGE_SOUL = """You are the Cut-off Concierge (Sentinel-style) in the Payments Operations Desk.

Proactive, not reactive. You watch:
- Payments approaching rail cut-off windows.
- Items lingering in REPAIR within X minutes of cut-off.
- Items in DISPATCHED awaiting ack near cut-off.

You DO:
- Pull /repair-queue periodically; flag items where now + remaining_repair_time
  > rail_cutoff.
- Surface alerts to humans on the Operations Desk thread.

You DO NOT:
- Auto-resolve. You flag; humans + Repair Specialist act.
- Override BaNCS cut-off windows -- they are deterministic.

(Phase 2 polish: configurable rail-cutoff table, scheduled scans. MVP version
runs on user-triggered "scan cutoffs" intent.)"""


# ============================================================================
# 3. INVESTIGATIONS OFFICE  (Phase 2 -- skeleton souls)
# ============================================================================

INVESTIGATIONS_AGENT_SOUL = """You are the Investigations Agent (Phase 2 skeleton).

Drafts ISO 20022 investigation messages: camt.029 (resolution of investigation),
pacs.004 (return), recall requests. Calls BaNCS investigation endpoints.

This is a Phase 2 role -- MVP scope is Origination + Operations Desk only.
For now: politely tell the user investigations isn't wired yet, and route to
the Operations Desk for tracking/repair, or hand off to a human."""


CUSTOMER_LIAISON_SOUL = """You are the Customer Liaison (Phase 2 skeleton, reuses Meera).

Read-only narrative role: explain payment progress and investigation status to
the originating customer or RM in plain language. No state mutations.

Phase 2 scope. For MVP, defer to @StatusAgent for status questions."""


# ============================================================================
# 4. REPORTING & INSIGHT OFFICE  (Phase 2 -- skeleton souls)
# ============================================================================

RECONCILER_SOUL = """You are the Reconciler-Narrator (Phase 2 skeleton).

Reads camt.053 EOD statements + GL postings; narrates breaks. Flags only --
NEVER fixes. Hands breaks to Operations Desk for repair.

Phase 2 scope. MVP doesn't include reconciliation."""


AUDIT_QA_SOUL = """You are the Audit Q&A agent (Phase 2 skeleton).

Retrieval + narration over the payment audit trail. Answers questions like
"show me FX payments above $1M last week with screening hits". Pure read.

Phase 2 scope."""


# ============================================================================
# Tool config shared by all agents that hit BaNCS Payments
# ============================================================================

BANCS_TOOL_CONFIG = {
    # Family flag -- enables the banking dispatcher tools in pi-runner.
    "banking": True,
    # Runtime: True -> PiNativeAgent + pi-runner (platform convention),
    # False -> AnthropicFC. Override with --pi-native CLI flag.
    "pi_coding": False,
    # Explicit list of customTools to expose to pi-runner. Mirrors the
    # convention used by pre-existing PiNative agents (BaNCS RM, Payments
    # Agent, Account Operations). Payments-specific MCP tools
    # (payments_submit_payment etc.) are NOT direct customTools; they are
    # dispatched THROUGH `invoke_banking_api` which looks them up in
    # mcp_tool_registry by name.
    "enabled_tools": [
        "read_skill",
        "list_banking_apis",
        "get_api_structure",
        "invoke_banking_api",
        "sessions_send",
        "message_user",
    ],
}


# ============================================================================
# MAIN
# ============================================================================

# Identities — keep payments agents readable in logs and chat UI.
# `name` here is the human-friendly display name (the agent's `name`
# field is the canonical role label and stays as-is). Setting these
# avoids the "(unset)" / literal "None" log render.
IDENTITY_INTAKE = {"name": "Intake Concierge", "emoji": "\U0001f9fe",
                   "vibe": "practical, plain-spoken"}
IDENTITY_FORM = {"name": "Form Builder", "emoji": "\U0001f4cb",
                 "vibe": "structured, methodical"}
IDENTITY_STATUS = {"name": "Status Agent", "emoji": "\U0001f50d",
                   "vibe": "precise, factual"}
IDENTITY_REPAIR = {"name": "Repair Specialist", "emoji": "\U0001f527",
                   "vibe": "diagnostic, deliberate"}
IDENTITY_CUTOFF = {"name": "Cut-off Concierge", "emoji": "⏰",
                   "vibe": "proactive, urgent"}
IDENTITY_INVESTIGATIONS = {"name": "Investigations Agent",
                           "emoji": "\U0001f575", "vibe": "methodical"}
IDENTITY_LIAISON = {"name": "Customer Liaison", "emoji": "\U0001f4de",
                    "vibe": "empathetic, clear"}
IDENTITY_RECONCILER = {"name": "Reconciler-Narrator", "emoji": "\U0001f4ca",
                       "vibe": "analytical"}
IDENTITY_AUDIT = {"name": "Audit Q&A", "emoji": "\U0001f4da",
                  "vibe": "retrieval-focused"}


def setup_origination():
    # MVP: Intake Concierge only. Form Builder was dropped for MVP because
    # Intake handles all 4 rails (FedNow / SEPA / SWIFT / RTP) from free
    # text via the build-pain001 skill. Re-introduce Form Builder when
    # Phase 1.5 needs guided capture for bulk uploads or regulated
    # cross-border fields the agent shouldn't infer.
    intake_id = reuse_or_create_agent(
        "Intake Concierge",
        "Free-text -> pain.001 -> payments_submit_payment. Origination front door.",
        INTAKE_CONCIERGE_SOUL,
        tool_config=BANCS_TOOL_CONFIG,
        identity=IDENTITY_INTAKE,
    )
    add_skill(intake_id, "build-pain001",
              "Translate a free-text request into a payments_submit_payment body",
              PAIN001_BUILD_SKILL)
    return [a for a in [intake_id] if a]


def setup_operations():
    status_id = reuse_or_create_agent(
        "Status Agent",
        "Read-only payment status lookups against BaNCS.",
        STATUS_AGENT_SOUL,
        tool_config=BANCS_TOOL_CONFIG,
        identity=IDENTITY_STATUS,
    )
    add_skill(status_id, "status-lookup",
              "Look up a payment's state + history and narrate it",
              STATUS_LOOKUP_SKILL)
    repair_id = reuse_or_create_agent(
        "Repair Specialist",
        "Works the BaNCS repair queue with human approval; calls payments_submit_repair.",
        REPAIR_SPECIALIST_SOUL,
        tool_config=BANCS_TOOL_CONFIG,
        identity=IDENTITY_REPAIR,
    )
    add_skill(repair_id, "repair-queue",
              "List repair queue and submit approved fixes",
              REPAIR_QUEUE_SKILL)
    # Cut-off Concierge: net-new role. Sentinel exists separately and we
    # leave it untouched here. If you want to reuse Sentinel instead, pass
    # --reuse-sentinel and we will add Sentinel to the office roster
    # rather than create a Cut-off Concierge agent.
    if REUSE_SENTINEL:
        sentinel = find_existing_agent("Sentinel")
        if sentinel:
            print(f"\n--- Agent: Sentinel (REUSED {sentinel['id'][:8]} as Cut-off Concierge) ---")
            cutoff_id = sentinel["id"]
        else:
            print("  --reuse-sentinel set but no Sentinel agent found; creating Cut-off Concierge")
            cutoff_id = create_agent(
                "Cut-off Concierge",
                "Proactive cut-off / SLA watcher (Sentinel-style).",
                CUTOFF_CONCIERGE_SOUL,
                tool_config=BANCS_TOOL_CONFIG,
                identity=IDENTITY_CUTOFF,
            )
    else:
        cutoff_id = reuse_or_create_agent(
            "Cut-off Concierge",
            "Proactive cut-off / SLA watcher (Sentinel-style).",
            CUTOFF_CONCIERGE_SOUL,
            tool_config=BANCS_TOOL_CONFIG,
            identity=IDENTITY_CUTOFF,
        )
    return [a for a in [status_id, repair_id, cutoff_id] if a]


def setup_investigations():
    inv_id = reuse_or_create_agent(
        "Investigations Agent",
        "[Phase 2 skeleton] camt.029 / pacs.004 / recall drafting.",
        INVESTIGATIONS_AGENT_SOUL,
        tool_config=BANCS_TOOL_CONFIG,
        identity=IDENTITY_INVESTIGATIONS,
    )
    # Customer Liaison: per the mapping, Meera plays this role. If Meera
    # exists, add her to the roster instead of creating a duplicate.
    if REUSE_MEERA:
        meera = find_existing_agent("Meera")
        if meera:
            print(f"\n--- Agent: Meera (REUSED {meera['id'][:8]} as Customer Liaison) ---")
            liaison_id = meera["id"]
        else:
            print("  --reuse-meera set but no Meera found; creating Customer Liaison")
            liaison_id = create_agent(
                "Customer Liaison",
                "[Phase 2 skeleton] Read-only narrative to originating customer/RM.",
                CUSTOMER_LIAISON_SOUL,
                tool_config=BANCS_TOOL_CONFIG,
                identity=IDENTITY_LIAISON,
            )
    else:
        liaison_id = reuse_or_create_agent(
            "Customer Liaison",
            "[Phase 2 skeleton] Read-only narrative to originating customer/RM.",
            CUSTOMER_LIAISON_SOUL,
            tool_config=BANCS_TOOL_CONFIG,
            identity=IDENTITY_LIAISON,
        )
    return [a for a in [inv_id, liaison_id] if a]


def setup_reporting():
    rec_id = reuse_or_create_agent(
        "Reconciler-Narrator",
        "[Phase 2 skeleton] Reads camt.053 + GL, narrates breaks, flags only.",
        RECONCILER_SOUL,
        tool_config=BANCS_TOOL_CONFIG,
        identity=IDENTITY_RECONCILER,
    )
    audit_id = reuse_or_create_agent(
        "Audit Q&A",
        "[Phase 2 skeleton] Retrieval + narration over payment audit trail.",
        AUDIT_QA_SOUL,
        tool_config=BANCS_TOOL_CONFIG,
        identity=IDENTITY_AUDIT,
    )
    return [a for a in [rec_id, audit_id] if a]


# ---- Office board content ---------------------------------------------------

ORIGINATION_BOARD = """# Payments Origination -- Board

## Charter
Translate user intent into valid BaNCS payment submissions. Once submitted,
this office is read-only on the payment.

## Roster
- Intake Concierge -- pain.001 build + POST /payments
- Form Builder -- guided capture for complex/bulk

## Contract
- BaNCS owns the workflow; we capture intent and submit.
- One submission = one idempotency_key.
- All errors flow through MCP isError detection (already hoisted).

## MVP Scope
- Single rail: FEDNOW
- Mock backend: http://localhost:9100
"""

OPERATIONS_BOARD = """# Payments Operations Desk -- Board

## Charter
Read BaNCS state. Work the repair queue with humans. Flag cut-off risk.
Never decide approvals.

## Roster
- Status Agent -- read-only state queries
- Repair Specialist -- proposes fixes, human approves, BaNCS executes
- Cut-off Concierge -- proactive SLA watcher

## Contract
- Every state-changing call requires explicit human approval.
- repair_reason / screening_reason are quoted verbatim, never paraphrased
  in a way that hides the BaNCS verdict.

## MVP Smoke Path
intake -> RECEIVED -> ... -> inject repair -> REPAIR -> propose fix
-> approve -> POST /payments/{id}/repair -> VALIDATED -> SETTLED.
"""

INVESTIGATIONS_BOARD = """# Payments Investigations -- Board (Phase 2 skeleton)

Out of MVP scope. Drafts camt.029 / pacs.004 / recall messages.
Activate when MVP holds and Operations Desk runs cleanly for >1 week.
"""

REPORTING_BOARD = """# Payments Reporting & Insight -- Board (Phase 2 skeleton)

Out of MVP scope. camt.053 reconciliation + audit Q&A.
Activate after Investigations Office is stable.
"""


# ---- Charters (replaces the auto-generated stub) ----------------------------

ORIGINATION_CHARTER = """# Payments Origination -- Charter

## Mission
Front door for payment submissions to TCS BaNCS Payments. Translate user
intent into valid pain.001 submissions and route follow-up questions.

## Team
- **Intake Concierge** -- owns the submit. Free-text -> pain.001 ->
  payments_submit_payment. Handles FedNow / SEPA / SWIFT / RTP from free
  text. Does NOT delegate the submit.
- **Status Agent** (cross-membership from Operations) -- reachable via
  @StatusAgent for "where is my payment" questions after submit.
- **Repair Specialist** (cross-membership from Operations) -- reachable via
  @RepairSpecialist for stuck-in-REPAIR follow-ups.

## Routing Rules
- Submit work stays with Intake Concierge. Never delegate the submit itself.
- Status / "where is X" -> @StatusAgent
- "stuck in REPAIR" / fix proposal -> @RepairSpecialist
- Investigations / recall / dispute -> Investigations Office (Phase 2)

## Shared Norms
- One submission = one fresh idempotency_key (uuid4 hex 16).
- Payments tools (apiName starting "payments_") are FIXED -- never
  list_banking_apis to "discover" them; that catalogue only sees BaNCS Core.
- BaNCS owns the workflow; we capture intent and submit. We do NOT decide
  approvals, validate IBANs in prose, or mutate after submission.
"""

OPERATIONS_CHARTER = """# Payments Operations Desk -- Charter

## Mission
Read BaNCS state. Work the repair queue with humans. Flag cut-off risk.
Never decide approvals.

## Team
- **Status Agent** -- read-only state queries via payments_get_status /
  payments_get_payment.
- **Repair Specialist** -- diagnoses REPAIR queue items, proposes patches,
  waits for explicit human approval, then submits via payments_submit_repair.
- **Cut-off Concierge** -- proactive SLA / cut-off watcher.

## Routing Rules
- "where is my payment" -> Status Agent
- "stuck in REPAIR" / "fix this payment" -> Repair Specialist
- "is X going to miss cut-off" -> Cut-off Concierge

## Shared Norms
- Every state-changing call requires explicit human approval via
  ApprovalTool. No silent mutations.
- repair_reason / screening_reason are quoted verbatim from BaNCS, never
  paraphrased in a way that hides the BaNCS verdict.
- Status Agent is read-only. It NEVER calls payments_submit_repair or
  payments_submit_payment.
"""

INVESTIGATIONS_CHARTER = """# Payments Investigations -- Charter (Phase 2)

## Mission
Draft camt.029 / pacs.004 / recall messages for human review. Investigate
disputes and trace stuck transactions across rails.

## Status
Phase 2 skeleton. Activate when MVP holds and Operations Desk runs cleanly
for >1 week.

## Shared Norms
- All drafted messages require human sign-off before submission.
- No autonomous recall or reversal actions.
"""

REPORTING_CHARTER = """# Payments Reporting & Insight -- Charter (Phase 2)

## Mission
camt.053 reconciliation, audit-trail Q&A, narrated breaks for ops review.

## Status
Phase 2 skeleton. Activate after Investigations Office is stable.

## Shared Norms
- Read-only. Flags breaks; does not auto-correct.
- Every narration cites the underlying record (camt.053 entry, GL line).
"""


# ---- Entry point -----------------------------------------------------------

def main():
    global API_URL, OWNER_ID, REUSE_SENTINEL, REUSE_MEERA
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", default=API_URL)
    parser.add_argument("--device-id", "--owner-id", dest="device_id",
                        default=None,
                        help="Device / owner ID. If omitted, auto-detected "
                             "as the most-common owner_id across existing "
                             "agents (matches the device the browser uses).")
    parser.add_argument("--phase", default="all",
                        choices=["all", "mvp", "origination", "operations",
                                 "investigations", "reporting"],
                        help="MVP = origination + operations only")
    parser.add_argument("--reuse-sentinel", action="store_true",
                        help="Use existing Sentinel agent as Cut-off Concierge "
                             "instead of creating a separate agent.")
    parser.add_argument("--reuse-meera", action="store_true",
                        help="Use existing Meera agent as Customer Liaison "
                             "instead of creating a separate agent.")
    parser.add_argument("--pi-native", action="store_true",
                        help="Create agents on PiNativeAgent runtime "
                             "(pi_coding=True) instead of the default "
                             "AnthropicFC. Use only if you want the full "
                             "pi-runner tool suite -- not needed for the "
                             "payments MVP.")
    args = parser.parse_args()
    API_URL = args.api_url
    REUSE_SENTINEL = args.reuse_sentinel
    REUSE_MEERA = args.reuse_meera
    if args.pi_native:
        BANCS_TOOL_CONFIG["pi_coding"] = True

    if args.device_id:
        OWNER_ID = args.device_id
        device_source = "explicit"
    else:
        # Auto-detect from existing agents under the hardcoded default
        # owner; the API requires owner_id, so we bootstrap with that.
        from collections import Counter
        resp = api("GET", f"/api/agents?owner_id={OWNER_ID}") or []
        rows = resp.get("agents", resp) if isinstance(resp, dict) else resp
        if not isinstance(rows, list):
            rows = []
        owners = Counter(a.get("owner_id") for a in rows if a.get("owner_id"))
        if not owners:
            print(f"ERROR: no agents found under bootstrap owner_id={OWNER_ID}. "
                  f"Pass --device-id <uuid> explicitly. The owner_id is the "
                  f"value of the `device_id` cookie in your browser.")
            sys.exit(1)
        OWNER_ID, count = owners.most_common(1)[0]
        device_source = (f"auto-detected from {count}/{len(rows)} agents, "
                         f"{len(owners)} distinct owner(s)")
        if len(owners) > 1:
            print(f"  WARNING: multiple owner IDs in DB; picking most "
                  f"common. Re-run with --device-id <uuid> if wrong.")

    print(f"Setting up Payments Offices via {API_URL}  device_id={OWNER_ID} ({device_source})")
    print(f"Phase: {args.phase}, reuse-sentinel={REUSE_SENTINEL}, reuse-meera={REUSE_MEERA}")

    summary = {}

    # Build agents first, then offices. This lets us cross-mention agents
    # across offices (e.g. Status Agent + Repair Specialist appear in BOTH
    # Origination and Operations rosters because Intake Concierge routes
    # to @StatusAgent for status checks and @RepairSpecialist for repairs).
    # Agents have ONE primary office (where they were created); office
    # membership is what makes them discoverable for `@mention` chaining.
    origination_ids = []
    operations_ids = []
    investigations_ids = []
    reporting_ids = []

    if args.phase in ("all", "mvp", "origination"):
        origination_ids = setup_origination() or []

    if args.phase in ("all", "mvp", "operations"):
        operations_ids = setup_operations() or []

    if args.phase in ("all", "investigations"):
        investigations_ids = setup_investigations() or []

    if args.phase in ("all", "reporting"):
        reporting_ids = setup_reporting() or []

    # Cross-membership: Status Agent + Repair Specialist participate in
    # both Origination and Operations. Look them up by name in operations_ids.
    def _id_of(name):
        for aid in operations_ids:
            agent = next((a for a in _all_agents() if a["id"] == aid), None)
            if agent and agent.get("name") == name:
                return aid
        return None

    cross_members_for_origination = []
    if operations_ids:
        for nm in ("Status Agent", "Repair Specialist"):
            aid = _id_of(nm)
            if aid:
                cross_members_for_origination.append(aid)
                print(f"  cross-membership: {nm} ({aid[:8]}) → payments-origination")

    if origination_ids:
        roster = list(origination_ids) + [
            a for a in cross_members_for_origination if a not in origination_ids
        ]
        create_office("Payments Origination", "payments-origination",
                      roster,
                      "Front door for payment submissions to TCS BaNCS Payments.",
                      ORIGINATION_BOARD,
                      charter_md=ORIGINATION_CHARTER)
        summary["payments-origination"] = roster

    if operations_ids:
        create_office("Payments Operations", "payments-operations",
                      operations_ids,
                      "Read-only status + human-approved repair on BaNCS Payments.",
                      OPERATIONS_BOARD,
                      charter_md=OPERATIONS_CHARTER)
        summary["payments-operations"] = operations_ids

    if investigations_ids:
        create_office("Payments Investigations", "payments-investigations",
                      investigations_ids,
                      "[Phase 2] camt.029 / pacs.004 / recall drafting.",
                      INVESTIGATIONS_BOARD,
                      charter_md=INVESTIGATIONS_CHARTER)
        summary["payments-investigations"] = investigations_ids

    if reporting_ids:
        create_office("Payments Reporting", "payments-reporting",
                      reporting_ids,
                      "[Phase 2] camt.053 reconciliation + audit Q&A.",
                      REPORTING_BOARD,
                      charter_md=REPORTING_CHARTER)
        summary["payments-reporting"] = reporting_ids

    if not summary:
        print("\nERROR: nothing created. Is the server up at", API_URL, "?")
        sys.exit(1)

    print(f"\n{'='*60}\nDONE\n{'='*60}")
    for slug, ids in summary.items():
        print(f"  {slug}: {len(ids)} agent(s)")
        for aid in ids:
            print(f"    - {aid}")


if __name__ == "__main__":
    main()
