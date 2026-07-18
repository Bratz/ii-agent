"""
A2UI v0.9 system-prompt instructions for LLM injection.

Import and append A2UI_PROMPT_INSTRUCTIONS to the banking system prompt in ws_server.py
when the agent should be allowed to generate rich form surfaces.
"""

A2UI_PROMPT_INSTRUCTIONS = """
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  A2UI v0.9 — RICH UI GENERATION FOR THE FORM TAB
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

You have the `return_a2ui_to_user` tool available.
Use it instead of `return_control_to_user` whenever you want to render
a structured, interactive form or data surface in the user's FORM tab.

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
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""
