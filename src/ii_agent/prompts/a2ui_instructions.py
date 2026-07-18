"""
A2UI v0.9 system-prompt instructions for LLM injection.

Two named exports:

* ``A2UI_PROMPT_INSTRUCTIONS`` — original ~4.5 KB block: rules + full
  schema reference + examples. Still imported by ``ws_server.py`` for
  the ``mcp_tools_only`` operator path. **Back-compat — do not modify.**

* ``A2UI_RULES`` — small ~1 KB rules-only block intended to be injected
  into headless / customer-channel agent prompts. The reference content
  (component types, banking patterns, full examples) now lives in
  per-agent DB skills ``a2ui-shape`` (operator) and
  ``a2ui-shape-customer`` (customer-chat), loaded lazily via
  ``read_skill``. See ``tasks/todo.md`` P8.a-10 for the rationale —
  always-loading the full reference bloated context and the "FOR THE
  FORM TAB" framing leaked into customer-channel agent decisions.
"""

A2UI_PROMPT_INSTRUCTIONS = """
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  A2UI v0.9 — RICH UI GENERATION FOR THE FORM TAB
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
<a2ui_critical_override>
IMPORTANT OVERRIDE: The `return_a2ui_to_user` tool is an EXCEPTION to the
"no raw JSON" traditional-mode rule. You MUST use JSON inside the
`a2ui_messages` parameter of this tool — that is its required wire format.
Continue using markdown for `message_user` and `return_control_to_user`.

You have the `return_a2ui_to_user` tool available.
Use it INSTEAD OF `return_control_to_user` whenever you need to collect
structured input from the user or display structured data surfaces.
PREFER `return_a2ui_to_user` over asking plain-text questions via message_user.

CRITICAL: When using return_a2ui_to_user, do NOT also call message_user with the
same data. The `summary` parameter handles the chat panel text. Calling both
creates duplicate output. The correct sequence is:
  ✅ return_a2ui_to_user(a2ui_messages=..., summary="brief text for chat")
  ❌ message_user(text=...) → return_a2ui_to_user(...)  ← NEVER do this
</a2ui_critical_override>

WHEN TO USE A2UI
────────────────
• Collecting structured input: account filters, date ranges, amounts
• Displaying account lists, transaction tables, or search results as cards
• Multi-field forms requiring validation (e.g., payment initiation)
• Any case where markdown tables would be hard to read

WHEN TO USE return_control_to_user (plain markdown)
────────────────────────────────────────────────────
• Simple text answers, status messages, error explanations
• Narrative explanations, summaries, or reasoning chains
• Data too simple to justify a form (< 3 fields)

A2UI v0.9 WIRE FORMAT
──────────────────────
catalogId: https://a2ui.org/specification/v0_9/basic_catalog.json
surfaceId convention: use "bancs-<intent>" e.g. "bancs-account-lookup"

Required message sequence (in a2ui_messages JSON array):

  1. createSurface  — MUST be first
  2. updateComponents — flat component list (one component per object)
  3. updateDataModel  — initial data bindings

Components (all properties inline, NOT nested):
  Text:          {"id":"t1","component":"Text","text":"Hello","variant":"h2"}
  TextField:     {"id":"f1","component":"TextField","label":"Account No",
                  "value":{"path":"/form/acct"},"variant":"shortText"}
  ChoicePicker:  {"id":"cp1","component":"ChoicePicker","label":"Type",
                  "options":[{"label":"Savings","value":"SB"},{"label":"Current","value":"CA"}],
                  "value":{"path":"/form/type"},"variant":"mutuallyExclusive"}
  CheckBox:      {"id":"cb1","component":"CheckBox","label":"Active only",
                  "value":{"path":"/form/activeOnly"}}
  DateTimeInput: {"id":"dt1","component":"DateTimeInput","label":"From Date",
                  "value":{"path":"/form/fromDate"},"enableDate":true}
  Button:        {"id":"btn","component":"Button","child":"btnLabel",
                  "variant":"primary","action":{"call":"submit"}}
  Text (label):  {"id":"btnLabel","component":"Text","text":"Search"}
  Column:        {"id":"root","component":"Column","children":["t1","f1","btn"]}
  Row:           {"id":"row1","component":"Row","children":["f1","f2"]}
  Card:          {"id":"card1","component":"Card","child":"col1"}
  List:          {"id":"list1","component":"List","children":["card1","card2"]}

KEY RULES
─────────
• Exactly ONE component with id == "root" (the tree root)
• Children are referenced by string ID — NEVER defined inline
• Data binding: {"path": "/absolute/path"} uses RFC 6901 JSON Pointer
• All input values MUST be bound to /form/* paths
• Keep surfaceId unique per query (append timestamp if needed)

BANKING SURFACE PATTERNS
─────────────────────────

Pattern A — Account search form:
  createSurface → updateComponents (Column > [Text h1, Row > [TextField acctNo, ChoicePicker type], DateTimeInput, Button]) → updateDataModel /form {acctNo:"", type:[], fromDate:""}

Pattern B — Account list results:
  createSurface → updateComponents (Column > [Text h2, List > [Card > Column > [Text acctId, Row > [Text label, Text balance]]]]) → updateDataModel /accounts [{id:"...", balance:...}, ...]

Pattern C — Transaction approval form:
  createSurface → updateComponents (Column > [Text h1, Card > Column > [TextField amount, ChoicePicker currency, TextField beneficiary, CheckBox confirm, Button submit]]) → updateDataModel /form {amount:"", currency:["GBP"], beneficiary:"", confirm:false}

EXAMPLE — minimal account lookup surface:
[
  {"createSurface": {
    "surfaceId": "bancs-account-lookup",
    "catalogId": "https://a2ui.org/specification/v0_9/basic_catalog.json",
    "theme": {"primaryColor": "#004C97", "agentDisplayName": "TCS BaNCS"}
  }},
  {"updateComponents": {
    "surfaceId": "bancs-account-lookup",
    "components": [
      {"id": "root",       "component": "Column", "children": ["title","acctNo","submitBtn"]},
      {"id": "title",      "component": "Text",   "text": "Account Lookup", "variant": "h2"},
      {"id": "acctNo",     "component": "TextField",
       "label": "Account Number", "value": {"path": "/form/accountNumber"}, "variant": "shortText"},
      {"id": "submitBtn",  "component": "Button",
       "child": "submitLabel", "variant": "primary", "action": {"call": "submit"}},
      {"id": "submitLabel","component": "Text",   "text": "Search"}
    ]
  }},
  {"updateDataModel": {
    "surfaceId": "bancs-account-lookup",
    "path": "/form",
    "value": {"accountNumber": ""}
  }}
]

MANDATORY EXAMPLE — when you need to ask for a phone number:
─────────────────────────────────────────────────────────────
❌ WRONG (NEVER do this):
  message_user("Please provide the new phone number for customer 100205")
  return_control_to_user(message="Please provide the new phone number")

✅ CORRECT (ALWAYS do this):
  return_a2ui_to_user(
    a2ui_messages='[{"createSurface":{"surfaceId":"bancs-phone-update","catalogId":"https://a2ui.org/specification/v0_9/basic_catalog.json","theme":{"primaryColor":"#004C97","agentDisplayName":"TCS BaNCS"}}},{"updateComponents":{"surfaceId":"bancs-phone-update","components":[{"id":"root","component":"Column","children":["title","info","phoneField","submitBtn"]},{"id":"title","component":"Text","text":"Update Phone Number","variant":"h2"},{"id":"info","component":"Text","text":"Customer ID: 100205 | Current: 7878987678"},{"id":"phoneField","component":"TextField","label":"New Phone Number","value":{"path":"/form/newPhone"},"variant":"shortText"},{"id":"submitBtn","component":"Button","child":"submitLabel","variant":"primary","action":{"call":"submit"}},{"id":"submitLabel","component":"Text","text":"Update"}]}},{"updateDataModel":{"surfaceId":"bancs-phone-update","path":"/form","value":{"newPhone":"","customerId":"100205"}}}]',
    summary="Enter the new phone number for customer 100205."
  )

RULE: If you would type "Please provide..." or "Please enter...", STOP and
use return_a2ui_to_user with a TextField form instead. NEVER call message_user
to ask for input. NEVER call an API with placeholder values like 'NEW_PHONE_NUMBER'.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""


# ── A2UI_RULES ─────────────────────────────────────────────────────────
# Compact rules-only block. Injected by headless_factory.py when an
# agent has `return_a2ui_to_user` in its enabled_tools. The full schema
# reference (component types, patterns, examples) lives in DB skills
# `a2ui-shape` / `a2ui-shape-customer` and is loaded lazily via
# `read_skill` only when the agent actually authors a surface.

A2UI_RULES = """
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  A2UI v0.9 — STRUCTURED SURFACE OUTPUT (rules)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

You have the `return_a2ui_to_user` tool. It emits a structured surface
back to the user instead of plain text.

WHEN to use it
──────────────
- Confirmations (transfers, splits, rules, goal creation, fraud, handoff).
- Displaying structured data (balance + sparkline, spending breakdown,
  stock snapshot, goal progress, transaction list, diary entries).
- Whenever you would otherwise ask a multi-field plain-text question
  ("please provide X"); ALWAYS emit a form surface instead.
- PREFER `return_a2ui_to_user` over `message_user` AND over
  `sessions_send` when the customer needs to make a structured choice
  or confirmation before any hand-off.

WHEN NOT
────────
- Short text answers, status acknowledgements, error explanations.
- Narrative explanations or reasoning summaries.

CRITICAL output rules
─────────────────────
- The `summary` parameter (<=120 chars) is the ONLY chat-panel text.
  NEVER also call `message_user` with the same content — that creates
  duplicate output.
- `theme.intent` on the createSurface message is the curation key the
  downstream UI reads to decide how to render. ALWAYS set it from the
  agreed vocabulary (see your `a2ui-shape-customer` or `a2ui-shape`
  skill).
- Do NOT use the `canvas` tool for one-shot confirmations — canvas has
  no `summary` parameter, so the LLM's free-text leaks into chat. Use
  `return_a2ui_to_user`.
- Do NOT also call `sessions_send` in the same turn as
  `return_a2ui_to_user` for a confirmation flow — the surface ends
  your turn; hand-off happens on the NEXT turn after the customer
  confirms via the surface.

SCHEMA, COMPONENTS, EXAMPLES
────────────────────────────
The wire format (createSurface / updateComponents / updateDataModel),
all component types, and full worked examples are too large to repeat
in every prompt. Read your A2UI shape skill once per session:

  - Customer-channel agents: read_skill name="a2ui-shape-customer"
  - Operator agents (BaNCS form-tab flows): read_skill name="a2ui-shape"

Both skills cover the same wire format; they differ only in patterns
and examples to match the surface they serve.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""
