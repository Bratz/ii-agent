"""
AG-UI → A2UI Component Migration Patterns
==========================================
Maps all 45+ AG-UI components to A2UI v0.9 surface equivalents.

This module provides:
  1. A mapping from AG-UI component types to A2UI v0.9 surface generators
  2. A translation function that converts AG-UI JSON specs into A2UI messages
  3. Banking-specific surface templates

Usage:
    from src.ii_agent.prompts.agui_to_a2ui import translate_agui_to_a2ui

    agui_spec = [{"type": "datatable", "props": {"title": "Accounts", "data": [...]}}]
    a2ui_messages = translate_agui_to_a2ui(agui_spec)
"""

import json
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


def _uid(prefix: str = "c") -> str:
    """Generate a short unique ID for A2UI components."""
    return f"{prefix}-{uuid.uuid4().hex[:6]}"


# ─── Core Translation Engine ────────────────────────────────────────────────

def translate_agui_to_a2ui(
    agui_specs: List[Dict],
    surface_id: Optional[str] = None,
) -> List[Dict]:
    """
    Convert a list of AG-UI component specs to A2UI v0.9 messages.

    Each AG-UI spec: {"type": "componentname", "props": {...}}
    Returns a complete A2UI message array: [createSurface, updateComponents, updateDataModel]
    """
    if not surface_id:
        surface_id = f"bancs-auto-{uuid.uuid4().hex[:8]}"

    all_components: List[Dict] = []
    form_data: Dict[str, Any] = {}
    root_children: List[str] = []

    for spec in agui_specs:
        if not isinstance(spec, dict):
            continue
        comp_type = (spec.get("type") or "").lower().strip()
        props = spec.get("props", {})
        if not isinstance(props, dict):
            props = {}

        # Translate this AG-UI component to A2UI component(s)
        translator = AGUI_TO_A2UI_MAP.get(comp_type)
        if translator:
            components, child_ids, data = translator(props)
            all_components.extend(components)
            root_children.extend(child_ids)
            form_data.update(data)
        else:
            # Fallback: render as Text with JSON dump
            fallback_id = _uid("fallback")
            all_components.append({
                "id": fallback_id,
                "component": "Text",
                "text": f"[{comp_type}] {json.dumps(props, indent=2)[:500]}",
            })
            root_children.append(fallback_id)

    # Build the root Column
    root = {"id": "root", "component": "Column", "children": root_children}
    all_components.insert(0, root)

    return [
        {
            "createSurface": {
                "surfaceId": surface_id,
                "catalogId": "https://a2ui.org/specification/v0_9/basic_catalog.json",
                "theme": {"primaryColor": "#004C97", "agentDisplayName": "TCS BaNCS"},
            }
        },
        {
            "updateComponents": {
                "surfaceId": surface_id,
                "components": all_components,
            }
        },
        {
            "updateDataModel": {
                "surfaceId": surface_id,
                "path": "/",
                "value": form_data if form_data else {},
            }
        },
    ]


# ─── Individual Component Translators ────────────────────────────────────────
# Each returns: (components_list, root_child_ids, form_data_dict)

def _translate_metriccard(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """MetricCard → Card > Column > [Text title, Text value, Text trend]"""
    card_id = _uid("mc")
    col_id = _uid("mc-col")
    title_id = _uid("mc-title")
    value_id = _uid("mc-val")

    children = [title_id, value_id]
    components = [
        {"id": card_id, "component": "Card", "child": col_id},
        {"id": col_id, "component": "Column", "children": children},
        {"id": title_id, "component": "Text", "text": str(props.get("title", "Metric")), "variant": "caption"},
        {"id": value_id, "component": "Text", "text": str(props.get("value", "—")), "variant": "h2"},
    ]

    trend = props.get("trend")
    if isinstance(trend, dict):
        trend_id = _uid("mc-trend")
        trend_val = trend.get("value", "")
        is_pos = trend.get("isPositive", True)
        arrow = "↑" if is_pos else "↓"
        components.append({
            "id": trend_id, "component": "Text",
            "text": f"{arrow} {trend_val}%", "variant": "caption",
        })
        children.append(trend_id)

    # Update children list in col
    for c in components:
        if c["id"] == col_id:
            c["children"] = children

    return components, [card_id], {}


def _translate_datatable(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """DataTable → Column > [Text title, Text (markdown table)]

    A2UI doesn't have a native table component, so we render as markdown-in-Text.
    For rich display, we build a List of Card rows.
    """
    title_text = props.get("title", "Data")
    data = props.get("data", [])
    columns = props.get("columns", [])

    wrapper_id = _uid("dt")
    title_id = _uid("dt-title")
    children = [title_id]

    components = [
        {"id": wrapper_id, "component": "Column", "children": children},
        {"id": title_id, "component": "Text", "text": title_text, "variant": "h3"},
    ]

    # Resolve column keys
    col_keys = []
    col_labels = []
    if columns:
        for col in columns:
            if isinstance(col, dict):
                col_keys.append(col.get("key", ""))
                col_labels.append(col.get("label", col.get("key", "")))
            elif isinstance(col, str):
                col_keys.append(col)
                col_labels.append(col)
    elif data and isinstance(data[0], dict):
        col_keys = list(data[0].keys())
        col_labels = col_keys[:]

    # Build card-based rows (max 50 for performance)
    row_cards = []
    for row_idx, row in enumerate(data[:50]):
        if not isinstance(row, dict):
            continue

        card_id = _uid(f"dt-card-{row_idx}")
        card_col_id = _uid(f"dt-cc-{row_idx}")
        field_ids = []

        row_components = []
        for col_key, col_label in zip(col_keys, col_labels):
            val = row.get(col_key, "")
            field_id = _uid(f"dt-f-{row_idx}")
            row_id = _uid(f"dt-r-{row_idx}")
            label_id = _uid(f"dt-l-{row_idx}")
            val_text_id = _uid(f"dt-v-{row_idx}")

            row_components.extend([
                {"id": row_id, "component": "Row", "children": [label_id, val_text_id]},
                {"id": label_id, "component": "Text", "text": f"{col_label}:", "variant": "caption"},
                {"id": val_text_id, "component": "Text", "text": str(val)},
            ])
            field_ids.append(row_id)

        row_components.insert(0, {"id": card_col_id, "component": "Column", "children": field_ids})
        row_components.insert(0, {"id": card_id, "component": "Card", "child": card_col_id})

        components.extend(row_components)
        row_cards.append(card_id)
        children_ids_for_list = row_cards

    if row_cards:
        list_id = _uid("dt-list")
        components.append({"id": list_id, "component": "List", "children": row_cards})
        children.append(list_id)

    # Overflow indicator
    if len(data) > 50:
        more_id = _uid("dt-more")
        components.append({
            "id": more_id, "component": "Text",
            "text": f"... and {len(data) - 50} more rows", "variant": "caption",
        })
        children.append(more_id)

    # Update wrapper children
    for c in components:
        if c["id"] == wrapper_id:
            c["children"] = children

    return components, [wrapper_id], {}


def _translate_infobanner(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """InfoBanner → Card > Column > [Text title, Text message]"""
    card_id = _uid("ib")
    col_id = _uid("ib-col")
    title_id = _uid("ib-title")
    msg_id = _uid("ib-msg")

    components = [
        {"id": card_id, "component": "Card", "child": col_id},
        {"id": col_id, "component": "Column", "children": [title_id, msg_id]},
        {"id": title_id, "component": "Text", "text": str(props.get("title", "Info")), "variant": "h4"},
        {"id": msg_id, "component": "Text", "text": str(props.get("message", ""))},
    ]
    return components, [card_id], {}


def _translate_confirmationcard(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """ConfirmationCard → Card > Column > [Text title, Text msg, Row > [Button confirm, Button cancel]]"""
    card_id = _uid("cc")
    col_id = _uid("cc-col")
    title_id = _uid("cc-title")
    msg_id = _uid("cc-msg")
    row_id = _uid("cc-row")
    confirm_btn_id = _uid("cc-yes")
    confirm_label_id = _uid("cc-yl")
    cancel_btn_id = _uid("cc-no")
    cancel_label_id = _uid("cc-nl")

    components = [
        {"id": card_id, "component": "Card", "child": col_id},
        {"id": col_id, "component": "Column", "children": [title_id, msg_id, row_id]},
        {"id": title_id, "component": "Text", "text": str(props.get("title", "Confirm")), "variant": "h3"},
        {"id": msg_id, "component": "Text", "text": str(props.get("message", ""))},
        {"id": row_id, "component": "Row", "children": [confirm_btn_id, cancel_btn_id]},
        {"id": confirm_btn_id, "component": "Button", "child": confirm_label_id,
         "variant": "primary", "action": {"call": "confirm"}},
        {"id": confirm_label_id, "component": "Text", "text": str(props.get("confirmText", "Confirm"))},
        {"id": cancel_btn_id, "component": "Button", "child": cancel_label_id,
         "action": {"call": "cancel"}},
        {"id": cancel_label_id, "component": "Text", "text": str(props.get("cancelText", "Cancel"))},
    ]
    return components, [card_id], {}


def _translate_userform(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """UserForm → Column > [field components... , Button submit]"""
    form_col_id = _uid("uf")
    children = []
    components = []
    form_data = {}

    title = props.get("title", "Form")
    title_id = _uid("uf-title")
    components.append({"id": title_id, "component": "Text", "text": title, "variant": "h3"})
    children.append(title_id)

    fields = props.get("fields", [])
    for field in fields:
        if not isinstance(field, dict):
            continue
        field_id_str = field.get("id", _uid("f"))
        label = field.get("label", "Field")
        field_type = field.get("type", "text").lower()
        default = field.get("default", field.get("value", ""))

        comp_id = _uid(f"uf-{field_id_str}")
        path = f"/form/{field_id_str}"
        form_data[field_id_str] = default

        if field_type in ("select", "dropdown"):
            options = field.get("options", [])
            a2ui_options = []
            for opt in options:
                if isinstance(opt, str):
                    a2ui_options.append({"label": opt, "value": opt})
                elif isinstance(opt, dict):
                    a2ui_options.append({
                        "label": opt.get("label", str(opt.get("value", ""))),
                        "value": str(opt.get("value", "")),
                    })
            components.append({
                "id": comp_id, "component": "ChoicePicker",
                "label": label, "options": a2ui_options,
                "value": {"path": path},
            })
        elif field_type == "checkbox":
            components.append({
                "id": comp_id, "component": "CheckBox",
                "label": label, "value": {"path": path},
            })
            form_data[field_id_str] = bool(default)
        elif field_type == "date":
            components.append({
                "id": comp_id, "component": "DateTimeInput",
                "label": label, "value": {"path": path}, "enableDate": True,
            })
        elif field_type == "hidden":
            # Hidden fields go into form data only, no visual component
            form_data[field_id_str] = default
            continue
        else:
            variant = "longText" if field_type == "textarea" else "shortText"
            components.append({
                "id": comp_id, "component": "TextField",
                "label": label, "value": {"path": path}, "variant": variant,
            })

        children.append(comp_id)

    # Submit button
    btn_id = _uid("uf-btn")
    btn_label_id = _uid("uf-bl")
    components.extend([
        {"id": btn_id, "component": "Button", "child": btn_label_id,
         "variant": "primary", "action": {"call": "submitForm"}},
        {"id": btn_label_id, "component": "Text", "text": props.get("submitText", "Submit")},
    ])
    children.append(btn_id)

    components.insert(0, {"id": form_col_id, "component": "Column", "children": children})

    return components, [form_col_id], {"form": form_data} if form_data else {}


def _translate_chart(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """Chart → Card > Column > [Text title, Text (chart description)]
    A2UI doesn't have chart components; render as descriptive text with data summary."""
    card_id = _uid("ch")
    col_id = _uid("ch-col")
    title_id = _uid("ch-title")
    desc_id = _uid("ch-desc")

    chart_type = props.get("type", "bar")
    title = props.get("title", "Chart")
    data = props.get("data", [])

    # Build a text summary of the chart data
    summary_lines = [f"📊 {chart_type.title()} Chart"]
    for item in data[:20]:
        if isinstance(item, dict):
            name = item.get("name", item.get("label", ""))
            value = item.get("value", item.get("y", ""))
            summary_lines.append(f"  • {name}: {value}")

    components = [
        {"id": card_id, "component": "Card", "child": col_id},
        {"id": col_id, "component": "Column", "children": [title_id, desc_id]},
        {"id": title_id, "component": "Text", "text": title, "variant": "h3"},
        {"id": desc_id, "component": "Text", "text": "\n".join(summary_lines)},
    ]
    return components, [card_id], {}


def _translate_progressbar(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """ProgressBar → Card > Column > [Text label, Text percentage]"""
    card_id = _uid("pb")
    col_id = _uid("pb-col")
    label_id = _uid("pb-label")
    val_id = _uid("pb-val")

    label = props.get("label", "Progress")
    value = props.get("value", props.get("progress", 0))

    components = [
        {"id": card_id, "component": "Card", "child": col_id},
        {"id": col_id, "component": "Column", "children": [label_id, val_id]},
        {"id": label_id, "component": "Text", "text": label, "variant": "h5"},
        {"id": val_id, "component": "Text", "text": f"{value}%", "variant": "h2"},
    ]
    return components, [card_id], {}


def _translate_timeline(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """Timeline → List > [Card per event]"""
    list_id = _uid("tl")
    cards = []
    components = []

    events = props.get("events", props.get("items", []))
    for idx, event in enumerate(events[:30]):
        if not isinstance(event, dict):
            continue
        card_id = _uid(f"tl-c-{idx}")
        col_id = _uid(f"tl-col-{idx}")
        title_id = _uid(f"tl-t-{idx}")
        desc_id = _uid(f"tl-d-{idx}")

        title = event.get("title", event.get("label", f"Event {idx + 1}"))
        desc = event.get("description", event.get("content", ""))
        date = event.get("date", event.get("time", ""))

        display_text = f"{date} — {desc}" if date else desc

        components.extend([
            {"id": card_id, "component": "Card", "child": col_id},
            {"id": col_id, "component": "Column", "children": [title_id, desc_id]},
            {"id": title_id, "component": "Text", "text": str(title), "variant": "h5"},
            {"id": desc_id, "component": "Text", "text": str(display_text)},
        ])
        cards.append(card_id)

    components.insert(0, {"id": list_id, "component": "List", "children": cards})
    return components, [list_id], {}


def _translate_suggestionscard(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """SuggestionsCard → Card > Column > [Text title, List > [Button per suggestion]]"""
    card_id = _uid("sc")
    col_id = _uid("sc-col")
    title_id = _uid("sc-title")
    list_id = _uid("sc-list")

    title = props.get("title", "Suggestions")
    suggestions = props.get("suggestions", props.get("items", []))

    btn_ids = []
    components = []
    for idx, sug in enumerate(suggestions[:10]):
        btn_id = _uid(f"sc-btn-{idx}")
        label_id = _uid(f"sc-bl-{idx}")
        text = sug if isinstance(sug, str) else sug.get("text", sug.get("label", f"Option {idx + 1}"))
        components.extend([
            {"id": btn_id, "component": "Button", "child": label_id,
             "action": {"call": "selectSuggestion", "index": idx}},
            {"id": label_id, "component": "Text", "text": str(text)},
        ])
        btn_ids.append(btn_id)

    components = [
        {"id": card_id, "component": "Card", "child": col_id},
        {"id": col_id, "component": "Column", "children": [title_id, list_id]},
        {"id": title_id, "component": "Text", "text": title, "variant": "h4"},
        {"id": list_id, "component": "List", "children": btn_ids},
    ] + components

    return components, [card_id], {}


def _translate_avatarcard(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """AvatarCard → Card > Row > [Icon, Column > [Text name, Text subtitle]]"""
    card_id = _uid("ac")
    row_id = _uid("ac-row")
    icon_id = _uid("ac-icon")
    col_id = _uid("ac-col")
    name_id = _uid("ac-name")
    sub_id = _uid("ac-sub")

    components = [
        {"id": card_id, "component": "Card", "child": row_id},
        {"id": row_id, "component": "Row", "children": [icon_id, col_id]},
        {"id": icon_id, "component": "Icon", "icon": "user"},
        {"id": col_id, "component": "Column", "children": [name_id, sub_id]},
        {"id": name_id, "component": "Text", "text": str(props.get("name", "")), "variant": "h4"},
        {"id": sub_id, "component": "Text", "text": str(props.get("subtitle", props.get("role", ""))), "variant": "caption"},
    ]
    return components, [card_id], {}


def _translate_simple_text(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """Generic text-based component → Text"""
    text_id = _uid("txt")
    content = props.get("content", props.get("text", props.get("markdown", "")))
    components = [{"id": text_id, "component": "Text", "text": str(content)}]
    return components, [text_id], {}


def _translate_kanbanboard(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """KanbanBoard → Row > [Column per lane > [Card per item]]"""
    row_id = _uid("kb")
    lane_ids = []
    components = []

    columns = props.get("columns", props.get("lanes", []))
    for lane_idx, lane in enumerate(columns[:6]):
        if not isinstance(lane, dict):
            continue
        lane_col_id = _uid(f"kb-lane-{lane_idx}")
        lane_title_id = _uid(f"kb-lt-{lane_idx}")
        lane_title = lane.get("title", lane.get("name", f"Lane {lane_idx + 1}"))

        card_ids = []
        items = lane.get("items", lane.get("cards", []))
        for item_idx, item in enumerate(items[:20]):
            if not isinstance(item, dict):
                continue
            card_id = _uid(f"kb-c-{lane_idx}-{item_idx}")
            card_col_id = _uid(f"kb-cc-{lane_idx}-{item_idx}")
            item_title_id = _uid(f"kb-it-{lane_idx}-{item_idx}")
            item_desc_id = _uid(f"kb-id-{lane_idx}-{item_idx}")

            components.extend([
                {"id": card_id, "component": "Card", "child": card_col_id},
                {"id": card_col_id, "component": "Column", "children": [item_title_id, item_desc_id]},
                {"id": item_title_id, "component": "Text",
                 "text": str(item.get("title", "")), "variant": "h5"},
                {"id": item_desc_id, "component": "Text",
                 "text": str(item.get("description", item.get("content", "")))},
            ])
            card_ids.append(card_id)

        lane_list_id = _uid(f"kb-ll-{lane_idx}")
        components.extend([
            {"id": lane_col_id, "component": "Column", "children": [lane_title_id, lane_list_id]},
            {"id": lane_title_id, "component": "Text", "text": str(lane_title), "variant": "h4"},
            {"id": lane_list_id, "component": "List", "children": card_ids},
        ])
        lane_ids.append(lane_col_id)

    components.insert(0, {"id": row_id, "component": "Row", "children": lane_ids})
    return components, [row_id], {}


def _translate_approvalworkflowcard(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """ApprovalWorkflowCard → Card > Column > [Text title, texts..., Row > [Button approve, Button reject]]"""
    card_id = _uid("aw")
    col_id = _uid("aw-col")
    title_id = _uid("aw-title")
    status_id = _uid("aw-status")
    row_id = _uid("aw-row")
    approve_id = _uid("aw-approve")
    approve_label_id = _uid("aw-al")
    reject_id = _uid("aw-reject")
    reject_label_id = _uid("aw-rl")

    children_ids = [title_id, status_id, row_id]

    components = [
        {"id": card_id, "component": "Card", "child": col_id},
        {"id": col_id, "component": "Column", "children": children_ids},
        {"id": title_id, "component": "Text",
         "text": str(props.get("title", "Approval Required")), "variant": "h3"},
        {"id": status_id, "component": "Text",
         "text": f"Status: {props.get('status', 'Pending')}", "variant": "caption"},
        {"id": row_id, "component": "Row", "children": [approve_id, reject_id]},
        {"id": approve_id, "component": "Button", "child": approve_label_id,
         "variant": "primary", "action": {"call": "approve"}},
        {"id": approve_label_id, "component": "Text", "text": "Approve"},
        {"id": reject_id, "component": "Button", "child": reject_label_id,
         "action": {"call": "reject"}},
        {"id": reject_label_id, "component": "Text", "text": "Reject"},
    ]
    return components, [card_id], {}


def _translate_checklistwithprogress(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """ChecklistWithProgress → Column > [Text title, CheckBox per item]"""
    col_id = _uid("cl")
    title_id = _uid("cl-title")
    children = [title_id]
    form_data = {}

    components = [
        {"id": title_id, "component": "Text",
         "text": str(props.get("title", "Checklist")), "variant": "h4"},
    ]

    items = props.get("items", props.get("tasks", []))
    for idx, item in enumerate(items[:30]):
        cb_id = _uid(f"cl-cb-{idx}")
        label = item if isinstance(item, str) else item.get("label", item.get("text", f"Item {idx + 1}"))
        checked = False if isinstance(item, str) else item.get("checked", False)
        path = f"/form/checklist_{idx}"

        components.append({
            "id": cb_id, "component": "CheckBox",
            "label": str(label), "value": {"path": path},
        })
        children.append(cb_id)
        form_data[f"checklist_{idx}"] = checked

    components.insert(0, {"id": col_id, "component": "Column", "children": children})
    return components, [col_id], {"form": form_data} if form_data else {}


def _translate_searchfilters(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """SearchWithFilters → Column > [TextField search, Row > [ChoicePicker per filter], Button]"""
    col_id = _uid("sf")
    search_id = _uid("sf-search")
    btn_id = _uid("sf-btn")
    btn_label_id = _uid("sf-bl")
    children = [search_id]
    form_data = {"query": ""}

    components = [
        {"id": search_id, "component": "TextField",
         "label": str(props.get("searchLabel", "Search")),
         "value": {"path": "/form/query"}, "variant": "shortText"},
    ]

    filters = props.get("filters", [])
    filter_ids = []
    for idx, filt in enumerate(filters[:6]):
        if not isinstance(filt, dict):
            continue
        f_id = _uid(f"sf-f-{idx}")
        f_label = filt.get("label", filt.get("name", f"Filter {idx + 1}"))
        options = filt.get("options", [])
        a2ui_options = []
        for opt in options:
            if isinstance(opt, str):
                a2ui_options.append({"label": opt, "value": opt})
            elif isinstance(opt, dict):
                a2ui_options.append({"label": opt.get("label", ""), "value": str(opt.get("value", ""))})

        f_key = filt.get("id", filt.get("key", f"filter_{idx}"))
        components.append({
            "id": f_id, "component": "ChoicePicker",
            "label": str(f_label), "options": a2ui_options,
            "value": {"path": f"/form/{f_key}"},
        })
        filter_ids.append(f_id)
        form_data[f_key] = []

    if filter_ids:
        filter_row_id = _uid("sf-fr")
        components.append({"id": filter_row_id, "component": "Row", "children": filter_ids})
        children.append(filter_row_id)

    components.extend([
        {"id": btn_id, "component": "Button", "child": btn_label_id,
         "variant": "primary", "action": {"call": "search"}},
        {"id": btn_label_id, "component": "Text", "text": "Search"},
    ])
    children.append(btn_id)

    components.insert(0, {"id": col_id, "component": "Column", "children": children})
    return components, [col_id], {"form": form_data}


def _translate_orderstatustracker(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """OrderStatusTracker → Card > Column > [Text title, List > [Row per step]]"""
    card_id = _uid("ost")
    col_id = _uid("ost-col")
    title_id = _uid("ost-title")
    list_id = _uid("ost-list")

    steps = props.get("steps", props.get("statuses", []))
    step_ids = []
    components = []

    for idx, step in enumerate(steps[:10]):
        if not isinstance(step, dict):
            continue
        row_id = _uid(f"ost-r-{idx}")
        icon_id = _uid(f"ost-i-{idx}")
        txt_id = _uid(f"ost-t-{idx}")

        status = step.get("status", "pending")
        icon = "check-circle" if status == "complete" else ("clock" if status == "current" else "circle")

        components.extend([
            {"id": row_id, "component": "Row", "children": [icon_id, txt_id]},
            {"id": icon_id, "component": "Icon", "icon": icon},
            {"id": txt_id, "component": "Text", "text": str(step.get("label", step.get("title", "")))},
        ])
        step_ids.append(row_id)

    components = [
        {"id": card_id, "component": "Card", "child": col_id},
        {"id": col_id, "component": "Column", "children": [title_id, list_id]},
        {"id": title_id, "component": "Text", "text": str(props.get("title", "Status")), "variant": "h3"},
        {"id": list_id, "component": "List", "children": step_ids},
    ] + components

    return components, [card_id], {}


def _translate_noop(props: Dict) -> Tuple[List[Dict], List[str], Dict]:
    """Placeholder for components that don't have meaningful A2UI equivalents.
    Renders as an informational card."""
    text_id = _uid("noop")
    return [{"id": text_id, "component": "Text", "text": "(Component not supported in A2UI mode)", "variant": "caption"}], [text_id], {}


# ─── Component Mapping Table ────────────────────────────────────────────────

AGUI_TO_A2UI_MAP: Dict[str, Any] = {
    # ── Data Display ──
    "metriccard": _translate_metriccard,
    "datatable": _translate_datatable,
    "datagrid": _translate_datatable,           # same rendering as datatable
    "editabledatatable": _translate_datatable,
    "cruddatatable": _translate_datatable,
    "expandablerowtable": _translate_datatable,
    "columntoggletable": _translate_datatable,
    "chart": _translate_chart,
    "timeline": _translate_timeline,
    "progressbar": _translate_progressbar,

    # ── Cards & Panels ──
    "infobanner": _translate_infobanner,
    "confirmationcard": _translate_confirmationcard,
    "avatarcard": _translate_avatarcard,
    "approvalworkflowcard": _translate_approvalworkflowcard,
    "cartsummarypanel": _translate_infobanner,       # render as info card
    "suggestionscard": _translate_suggestionscard,
    "paymentdetailsform": _translate_userform,       # treat as form

    # ── Forms & Input ──
    "userform": _translate_userform,
    "multistepform": _translate_userform,            # flatten to single form
    "searchwithfilters": _translate_searchfilters,
    "datetimerangepicker": _translate_userform,
    "ratingselector": _translate_userform,
    "mentioninput": _translate_userform,
    "aipromptbuilder": _translate_userform,

    # ── Organization ──
    "kanbanboard": _translate_kanbanboard,
    "checklistwithprogress": _translate_checklistwithprogress,
    "teammemberlist": _translate_timeline,            # list of people as timeline
    "productcataloggrid": _translate_datatable,       # render as card list
    "orgchartviewer": _translate_timeline,
    "orderstatustracker": _translate_orderstatustracker,

    # ── Communication ──
    "messagefeed": _translate_timeline,               # messages as timeline
    "threadedcomments": _translate_timeline,

    # ── Layout & Viewers ──
    "tablayout": _translate_noop,                     # A2UI has Tabs but needs more context
    "accordioncontent": _translate_noop,
    "markdownrenderer": _translate_simple_text,
    "codesnippetviewer": _translate_simple_text,
    "imagegallery": _translate_noop,

    # ── Maps ──
    "locationmap": _translate_noop,
    "routeplannermap": _translate_noop,

    # ── Settings & System ──
    "environmentswitcher": _translate_noop,
    "languageselector": _translate_noop,
    "themetoggle": _translate_noop,
    "toaststack": _translate_infobanner,
    "modalprompt": _translate_confirmationcard,
    "toggleswitch": _translate_noop,
    "colorpickerpopover": _translate_noop,

    # ── ROWBOAT / Workflow (pass through as info) ──
    "workflowbuilder": _translate_noop,
    "workflowvisualeditor": _translate_noop,
    "workflowexecutor": _translate_noop,
    "workflowlist": _translate_noop,
    "workflowchat": _translate_noop,
}