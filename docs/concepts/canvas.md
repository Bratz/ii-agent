---
summary: "Canvas tool for A2UI form rendering and interactive surfaces"
read_when:
  - Implementing form generation
  - Debugging A2UI surface rendering
  - Adding canvas actions
title: "Canvas Tool"
---

# Canvas Tool

The canvas tool renders interactive A2UI surfaces in the frontend FORM tab.

## Actions

- `create` — Build a new A2UI surface from JSON messages
- `update` — Push incremental changes to an existing surface
- `eval` — Execute JavaScript on the client
- `snapshot` — Capture rendered surface state
- `delete` — Remove a surface

## A2UI Form Creation

To create an interactive form, call `canvas` with:

```
canvas(action="create", a2ui_messages="<JSON array as string>")
```

The `a2ui_messages` parameter is a JSON STRING containing an array of 3 messages:

1. `createSurface` — initialize with surfaceId and theme
2. `updateComponents` — flat list of all UI components
3. `updateDataModel` — initial form values and hidden routing fields

## Minimal Form Example

```json
[
  {"createSurface": {"surfaceId": "my-form",
    "catalogId": "https://a2ui.org/specification/v0_9/basic_catalog.json",
    "theme": {"primaryColor": "#004C97"}}},

  {"updateComponents": {"surfaceId": "my-form", "components": [
    {"id": "root", "component": "Column", "children": ["title", "field1", "submitBtn"]},
    {"id": "title", "component": "Text", "text": "My Form", "variant": "h2"},
    {"id": "field1", "component": "TextField",
     "label": "Field 1 *", "value": {"path": "/form/field1"}, "variant": "shortText"},
    {"id": "submitBtn", "component": "Button", "child": "submitLabel",
     "variant": "primary", "action": {"call": "submit"}},
    {"id": "submitLabel", "component": "Text", "text": "Submit"}
  ]}},

  {"updateDataModel": {"surfaceId": "my-form", "path": "/form", "value": {
    "field1": ""
  }}}
]
```

## Component Types

- `Text` — Static text. Properties: `text`, `variant` ("h2", "body")
- `TextField` — Text input. Properties: `label`, `value` (path binding), `variant` ("shortText")
- `ChoicePicker` — Dropdown/select. Properties: `label`, `value` (path binding), `options` array
- `DateTimeInput` — Date picker. Properties: `label`, `value` (path binding), `enableDate`
- `Button` — Action button. Properties: `child` (text component ID), `variant`, `action`
- `Column` — Vertical layout. Properties: `children` (array of component IDs)

## Data Binding

- Bind inputs to `/form/<fieldName>` paths
- Values flow back in the submit action's `context` object
- Hidden routing fields: `_target_agent`, `_endpoint`, `_prefilled_data`

## Implementation

| File | Role |
|------|------|
| `src/ii_agent/tools/canvas_tool.py` | Canvas tool with create/update/eval/snapshot actions |
| `src/ii_agent/tools/complete_tool.py` | ReturnA2UIToUserTool (alternative surface push) |
| `ws_server.py` (A2UI bridge handler) | Emits A2UI_SURFACE events to frontend for headless agents |
| `frontend/components/a2ui-surface.tsx` | Renders A2UI surfaces in FORM tab |
