---
name: bancs-dashboard
description: Build real-time TCS BaNCS loan portfolio and account monitoring dashboards using the Canvas tool with live data from BaNCS APIs
metadata:
  openclaw:
    emoji: "\U0001F4CA"
    requires:
      env: []
    tags:
      - banking
      - dashboard
      - canvas
      - loan
      - account
      - monitoring
---

# BaNCS Real-Time Dashboard Builder

## ⚠️ CRITICAL RULE — NO HALLUCINATION

**YOU MUST FOLLOW THESE STEPS IN EXACT ORDER. DO NOT SKIP ANY STEP.**

- You MUST call `list_banking_apis` FIRST to discover real endpoints
- You MUST call `invoke_banking_api` to fetch REAL data BEFORE building any UI
- NEVER fabricate numbers, account IDs, borrower names, or financial figures
- NEVER create a canvas surface with placeholder data that you made up
- If an API call fails, show the error — do NOT substitute fake data
- The a2ui_messages MUST use the EXACT format shown in the templates below
  (keys like `createSurface`, `updateComponents`, `updateDataModel` — NOT `type`)

## 🎨 STATUS GLYPH RULE — STANDARDIZE ON • EVERYWHERE

When rendering any status field (Active, Inactive, Open, Closed, Approved, Pending,
etc.) in tables, lists, or narrative text — **always use the bullet character `•`
followed by a space and the status word**. Examples:

```
• Active     • Inactive     • Pending     • Approved     • Blocked     • Closed
```

DO NOT use other glyphs for the same purpose:
- ❌ `▲ Active`     (triangle — used elsewhere)
- ❌ `✓ Active`     (checkmark — used for completion states only)
- ❌ `🟢 Active`    (emoji — too noisy)
- ❌ `[Active]`    (brackets — for technical values, not status)

The `•` is consistent with the rest of the UI's status indicators (CASA accounts,
inter-agent thread, agent activity bar). Mixing glyphs across tables in the same
dashboard makes it look inconsistent and confuses the user about what each glyph
means. Pick `•` and stick to it for ALL status displays in this dashboard.

## When to Use This Skill
Use this skill when the user asks for:
- Loan portfolio dashboard / NPA monitoring
- Account balance overview / summary
- Transaction monitoring dashboard
- Any "show me a dashboard" or "build a dashboard" request
- Real-time data display with charts/tables
- Portfolio analytics or risk monitoring

## Architecture — MANDATORY STEP ORDER

```
Step 1: list_banking_apis (discover what's available)
Step 2: get_api_structure (learn the required params)
Step 3: invoke_banking_api (fetch REAL data — no faking)
Step 4: canvas action=create (build surface with REAL data)
Step 5: canvas action=update (optional — refresh with new data)
```

## Step-by-Step Procedure

### 1. Discover Available APIs

Always start by discovering which APIs are available for the requested domain:

```
Tool: list_banking_apis
Input: { "tag": "LoanManagement" }
```

Common tags by dashboard type:
| Dashboard | Tags to Query |
|-----------|---------------|
| Loan Portfolio | `LoanManagement`, `Loans`, `CollateralManagement` |
| Account Overview | `AccountManagement`, `VirtualAccountManagement` |
| Transaction Monitor | `Payments`, `PayableReceivable`, `FinancialAccounting` |
| Risk Dashboard | `RiskManagement`, `CollateralManagement` |
| Customer 360 | `CustomerManagement`, `AccountManagement`, `LoanManagement` |
| Trade Finance | `TradeFinance`, `LOC` |

### 2. Get API Structure for Each Endpoint

For each relevant API found in step 1:

```
Tool: get_api_structure
Input: { "endpoint_name": "<api_name_from_step_1>" }
```

Note the required parameters. EVERY BaNCS API call requires these headers:
- `userId`: "1"
- `entity`: "GPRDTTSTOU"
- `languageCode`: "1"

### 3. Fetch Data

```
Tool: invoke_banking_api
Input: {
  "endpoint_name": "<api_name>",
  "params": {
    "userId": "1",
    "entity": "GPRDTTSTOU",
    "languageCode": "1",
    ... endpoint-specific params ...
  }
}
```

### 4. Build the Canvas Dashboard

Use the `canvas` tool with `action="create"`. Structure:

```
Tool: canvas
Input: {
  "action": "create",
  "surface_id": "bancs-<domain>-dashboard",
  "summary": "Real-time <Domain> Dashboard",
  "a2ui_messages": "<JSON array — see templates below>"
}
```

### 5. Live-Update with Fresh Data

To refresh data without rebuilding the whole dashboard:

```
Tool: canvas
Input: {
  "action": "update",
  "surface_id": "bancs-<domain>-dashboard",
  "data": "{\"path\": \"/data\", \"value\": { ... new data ... }}"
}
```

## Dashboard Templates

### Template A: Loan Portfolio Dashboard

```json
[
  {
    "createSurface": {
      "surfaceId": "bancs-loan-dashboard",
      "catalogId": "https://a2ui.org/specification/v0_9/basic_catalog.json",
      "theme": {"primaryColor": "#004C97", "agentDisplayName": "TCS BaNCS Loans"}
    }
  },
  {
    "updateComponents": {
      "surfaceId": "bancs-loan-dashboard",
      "components": [
        {"id": "root", "component": "Column", "children": ["header", "metrics-row", "divider1", "table-section"]},

        {"id": "header", "component": "Text", "text": "Loan Portfolio Dashboard", "variant": "h2"},

        {"id": "metrics-row", "component": "Row", "children": ["metric-total", "metric-npa", "metric-disbursed", "metric-rate"]},

        {"id": "metric-total", "component": "MetricCard",
         "label": "Total Exposure", "value": "$12.5M", "trend": "+3.2%", "trendDirection": "up"},

        {"id": "metric-npa", "component": "MetricCard",
         "label": "NPA Ratio", "value": "2.1%", "trend": "-0.3%", "trendDirection": "down"},

        {"id": "metric-disbursed", "component": "MetricCard",
         "label": "Disbursed (MTD)", "value": "$4.2M", "trend": "+12%", "trendDirection": "up"},

        {"id": "metric-rate", "component": "MetricCard",
         "label": "Avg Interest Rate", "value": "8.75%", "trend": "0%", "trendDirection": "neutral"},

        {"id": "divider1", "component": "Divider"},

        {"id": "table-section", "component": "Column", "children": ["table-title", "loan-table"]},
        {"id": "table-title", "component": "Text", "text": "Recent Loan Accounts", "variant": "h3"},

        {"id": "loan-table", "component": "DataTable",
         "columns": [
           {"key": "accountId", "label": "Account ID"},
           {"key": "borrower", "label": "Borrower"},
           {"key": "amount", "label": "Amount"},
           {"key": "status", "label": "Status"},
           {"key": "dueDate", "label": "Due Date"}
         ],
         "rows": []
        }
      ]
    }
  },
  {
    "updateDataModel": {
      "surfaceId": "bancs-loan-dashboard",
      "path": "/data",
      "value": {
        "lastRefreshed": "",
        "totalLoans": 0
      }
    }
  }
]
```

IMPORTANT: After creating the surface with empty rows, immediately invoke the
BaNCS API to fetch real data, then use `canvas(action="update")` to populate
the DataTable rows and MetricCard values.

### Template B: Account Balance Overview

```json
[
  {
    "createSurface": {
      "surfaceId": "bancs-account-overview",
      "catalogId": "https://a2ui.org/specification/v0_9/basic_catalog.json",
      "theme": {"primaryColor": "#004C97", "agentDisplayName": "TCS BaNCS Accounts"}
    }
  },
  {
    "updateComponents": {
      "surfaceId": "bancs-account-overview",
      "components": [
        {"id": "root", "component": "Column", "children": ["header", "search-row", "divider1", "accounts-list"]},

        {"id": "header", "component": "Text", "text": "Account Balance Overview", "variant": "h2"},

        {"id": "search-row", "component": "Row", "children": ["custId-field", "search-btn"]},
        {"id": "custId-field", "component": "TextField",
         "label": "Customer ID", "value": {"path": "/form/customerId"}, "variant": "shortText"},
        {"id": "search-btn", "component": "Button", "child": "search-label",
         "variant": "primary", "action": {"call": "search"}},
        {"id": "search-label", "component": "Text", "text": "Search"},

        {"id": "divider1", "component": "Divider"},

        {"id": "accounts-list", "component": "DataTable",
         "columns": [
           {"key": "accountNo", "label": "Account No"},
           {"key": "type", "label": "Type"},
           {"key": "currency", "label": "Currency"},
           {"key": "balance", "label": "Available Balance"},
           {"key": "status", "label": "Status"}
         ],
         "rows": []
        }
      ]
    }
  },
  {
    "updateDataModel": {
      "surfaceId": "bancs-account-overview",
      "path": "/form",
      "value": {"customerId": ""}
    }
  }
]
```

### Template C: Transaction Monitor (Timeline + Table)

```json
[
  {
    "createSurface": {
      "surfaceId": "bancs-txn-monitor",
      "catalogId": "https://a2ui.org/specification/v0_9/basic_catalog.json",
      "theme": {"primaryColor": "#004C97", "agentDisplayName": "TCS BaNCS Txn Monitor"}
    }
  },
  {
    "updateComponents": {
      "surfaceId": "bancs-txn-monitor",
      "components": [
        {"id": "root", "component": "Column", "children": ["header", "status-row", "divider1", "timeline-section", "divider2", "table-section"]},

        {"id": "header", "component": "Text", "text": "Transaction Monitor", "variant": "h2"},

        {"id": "status-row", "component": "Row", "children": ["status-online", "status-count", "status-alert"]},
        {"id": "status-online", "component": "StatusIndicator", "status": "online", "label": "BaNCS Connected"},
        {"id": "status-count", "component": "Badge", "text": "0 transactions today"},
        {"id": "status-alert", "component": "StatusIndicator", "status": "warning", "label": "0 flagged"},

        {"id": "divider1", "component": "Divider"},

        {"id": "timeline-section", "component": "Column", "children": ["timeline-title", "txn-timeline"]},
        {"id": "timeline-title", "component": "Text", "text": "Recent Activity", "variant": "h3"},
        {"id": "txn-timeline", "component": "Timeline", "events": []},

        {"id": "divider2", "component": "Divider"},

        {"id": "table-section", "component": "Column", "children": ["table-title", "txn-table"]},
        {"id": "table-title", "component": "Text", "text": "Transaction Details", "variant": "h3"},
        {"id": "txn-table", "component": "DataTable",
         "columns": [
           {"key": "txnId", "label": "Txn ID"},
           {"key": "type", "label": "Type"},
           {"key": "amount", "label": "Amount"},
           {"key": "from", "label": "From"},
           {"key": "to", "label": "To"},
           {"key": "timestamp", "label": "Time"}
         ],
         "rows": []
        }
      ]
    }
  },
  {
    "updateDataModel": {
      "surfaceId": "bancs-txn-monitor",
      "path": "/data",
      "value": {"lastRefreshed": "", "totalTxns": 0}
    }
  }
]
```

## Live-Update Pattern

After creating any dashboard, populate it with real data:

```
Step 1: Fetch data via invoke_banking_api
Step 2: Use canvas(action="update") to push data:

Tool: canvas
Input: {
  "action": "update",
  "surface_id": "bancs-loan-dashboard",
  "components": "[
    {\"id\": \"metric-total\", \"component\": \"MetricCard\",
     \"label\": \"Total Exposure\", \"value\": \"$15.2M\", \"trend\": \"+5.1%\", \"trendDirection\": \"up\"},
    {\"id\": \"loan-table\", \"component\": \"DataTable\",
     \"columns\": [...],
     \"rows\": [
       {\"accountId\": \"LN001234\", \"borrower\": \"ACME Corp\", \"amount\": \"$2.5M\", \"status\": \"Active\", \"dueDate\": \"2026-06-15\"},
       ...
     ]}
  ]"
}
```

## Eval Pattern (Client-Side Computation)

To compute derived values on the client:

```
Tool: canvas
Input: {
  "action": "eval",
  "surface_id": "bancs-loan-dashboard",
  "code": "document.querySelectorAll('[data-component=MetricCard]').length"
}
```

## Snapshot Pattern (Capture State)

To capture the current dashboard state for analysis:

```
Tool: canvas
Input: {
  "action": "snapshot",
  "surface_id": "bancs-loan-dashboard"
}
```

## Error Handling

- If `list_banking_apis` returns no results for a tag, try related tags
- If `invoke_banking_api` fails, show an AlertBanner on the dashboard:
  ```
  {"id": "error-banner", "component": "AlertBanner",
   "severity": "error", "message": "Failed to fetch data. Retrying...", "dismissible": true}
  ```
- Always show a "Last Refreshed" timestamp on dashboards
