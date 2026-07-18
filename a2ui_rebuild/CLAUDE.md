# A2UI v0.9 Integration Package
## @xpert-ai/a2ui-react · Official A2UI v0.9 Draft Spec

---

## What This Package Does

Integrates Google's official **A2UI v0.9 (Draft)** protocol into the ii-agent banking system
using the `@xpert-ai/a2ui-react` community React renderer (ShadCN-style, Tailwind CSS).

The agent can now call `return_a2ui_to_user` tool with a structured JSON array of A2UI v0.9
messages, which renders a native interactive form/surface in the frontend **FORM tab**.

---

## Architecture

```
TCSBancsSpecialistAgent
        │
        ▼
return_a2ui_to_user tool  ←── LLM generates A2UI v0.9 JSONL
        │
        ▼
ws_server.py
  → EventType.A2UI_SURFACE emitted via WebSocket
        │
        ▼
Frontend use-app-events.tsx
  → dispatch SET_A2UI_MESSAGES
  → dispatch SET_ACTIVE_TAB → TAB.FORM
        │
        ▼
home-content.tsx FORM tab
        │
        ▼
A2UISurface component
  → @xpert-ai/a2ui-react A2UIProvider
  → processMessages(a2uiMessages)
  → A2UIRenderer surfaceId="bancs-*"
        │
        ▼
User interacts → onAction callback
        │
        ▼
WebSocket sendMessage type="a2ui_action"
        │
        ▼
ws_server.py → synthetic query → agent loop continues
```

---

## Installation Steps

### 1. npm package

```bash
cd frontend
npm install @xpert-ai/a2ui-react
```

### 2. tailwind.config.js (or tailwind.config.ts)

Add the package to the `content` array so Tailwind scans A2UI component classes:

```js
module.exports = {
  content: [
    // ... your existing paths
    "./node_modules/@xpert-ai/**/*.{js,ts,jsx,tsx}",
  ],
};
```

---

## Files in This Package

| File | Target Location | Action |
|---|---|---|
| `event.py` | `src/ii_agent/core/event.py` | **REPLACE** |
| `complete_tool.py` | `src/ii_agent/tools/complete_tool.py` | **REPLACE** |
| `a2ui_instructions.py` | `src/ii_agent/prompts/a2ui_instructions.py` | **NEW FILE** |
| `ws_server_patch.py` | — (read the patch instructions inside) | **APPLY PATCH** |
| `agent.ts` | `frontend/typings/agent.ts` | **REPLACE** |
| `a2ui-surface.tsx` | `frontend/components/a2ui-surface.tsx` | **NEW FILE** |
| `app-context-diff.ts` | read diffs, apply to `frontend/context/app-context.tsx` | **APPLY DIFF** |
| `use-app-events-diff.ts` | read diffs, apply to `frontend/hooks/use-app-events.tsx` | **APPLY DIFF** |
| `home-content-diff.ts` | read diffs, apply to `frontend/components/home-content.tsx` | **APPLY DIFF** |

---

## Task Checklist

- [ ] **T1** Replace `src/ii_agent/core/event.py` with `event.py`
- [ ] **T2** Replace `src/ii_agent/tools/complete_tool.py` with `complete_tool.py`
- [ ] **T3** Create `src/ii_agent/prompts/a2ui_instructions.py` (new file)
- [ ] **T4** Apply `ws_server_patch.py` to `ws_server.py` (5 changes described inside)
- [ ] **T5** Replace `frontend/typings/agent.ts` with `agent.ts`
- [ ] **T6** Create `frontend/components/a2ui-surface.tsx` (new file)
- [ ] **T7** Apply diffs from `app-context-diff.ts` to `app-context.tsx`
- [ ] **T8** Apply diffs from `use-app-events-diff.ts` to `use-app-events.tsx`
- [ ] **T9** Apply diffs from `home-content-diff.ts` to `home-content.tsx`
- [ ] **T10** `npm install @xpert-ai/a2ui-react` + update `tailwind.config.js`

---

## A2UI v0.9 Message Protocol (Reference)

catalogId: `https://a2ui.org/specification/v0_9/basic_catalog.json`

### Server→Client Messages

```jsonc
// 1. Initialize surface
{"createSurface": {
  "surfaceId": "bancs-form",
  "catalogId": "https://a2ui.org/specification/v0_9/basic_catalog.json",
  "theme": {"primaryColor": "#004C97", "agentDisplayName": "TCS BaNCS"}
}}

// 2. Define components (flat adjacency list — NO nesting)
{"updateComponents": {
  "surfaceId": "bancs-form",
  "components": [
    {"id": "root",   "component": "Column", "children": ["title","field","btn"]},
    {"id": "title",  "component": "Text",   "text": "Account Search", "variant": "h2"},
    {"id": "field",  "component": "TextField",
     "label": "Account Number", "value": {"path": "/form/acct"}, "variant": "shortText"},
    {"id": "btn",    "component": "Button", "child": "btnLbl",
     "variant": "primary", "action": {"call": "submit"}},
    {"id": "btnLbl", "component": "Text", "text": "Search"}
  ]
}}

// 3. Set initial data model
{"updateDataModel": {
  "surfaceId": "bancs-form",
  "path": "/form",
  "value": {"acct": ""}
}}
```

### Client→Server Action (WebSocket message)

```json
{
  "type": "a2ui_action",
  "content": {
    "action_name": "submit",
    "surface_id": "bancs-form",
    "source_component_id": "btn",
    "timestamp": 1704067200000,
    "context": {"/form/acct": "ACC-001"}
  }
}
```

---

## Key Changes vs Previous Custom Implementation

| Aspect | Old Custom | New A2UI v0.9 |
|---|---|---|
| Sentinel detection | `__FORM_PRESENT__:{json}` | EventType.A2UI_SURFACE |
| Schema format | `form_schema.sections[].fields[]` | Flat adjacency list |
| Component model | Custom FormField types | Standard catalog (Text, TextField, etc.) |
| Data binding | Custom prop injection | JSON Pointer paths (`/form/acct`) |
| Action response | `FormSubmitPayload` | `a2ui_action` WS message |
| Renderer | Custom React logic | `@xpert-ai/a2ui-react` |
| Tool | `ReturnControlToUserTool(form_schema=...)` | `ReturnA2UIToUserTool(a2ui_messages=...)` |

---

## Troubleshooting

**Surface doesn't appear:** Check ws_server.py emits `EventType.A2UI_SURFACE`.
Verify `handleEvent` in `use-app-events.tsx` has the `A2UI_SURFACE` case.

**@xpert-ai/a2ui-react import errors:** Run `npm install` and check that `node_modules/@xpert-ai/a2ui-react` exists.

**Components not rendering:** Ensure `a2ui_messages` begins with a `createSurface` message.
The `ReturnA2UIToUserTool.run_impl` auto-injects one if missing.

**Action not reaching agent:** Confirm `ws_server.py` handles `msg_type == "a2ui_action"` (Change 5 in `ws_server_patch.py`).

**ThemeProvider CSS variables not applying:** Add `./node_modules/@xpert-ai/**/*.{js,ts,jsx,tsx}` to `tailwind.config.js` content array and rebuild.
