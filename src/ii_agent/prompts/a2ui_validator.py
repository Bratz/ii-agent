"""
A2UI v0.9 JSON Schema Validator
================================
Validates A2UI v0.9 message arrays between the LLM tool output and the
frontend translation layer. Catches structural errors that would cause
silent rendering failures in the @xpert-ai/a2ui-react renderer.

Usage:
    from src.ii_agent.prompts.a2ui_validator import validate_a2ui_messages, repair_a2ui_messages

    # In ReturnA2UIToUserTool.run_impl():
    errors = validate_a2ui_messages(parsed_messages)
    if errors:
        repaired, repair_log = repair_a2ui_messages(parsed_messages, errors)
"""

import json
import logging
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("a2ui_validator")

# ─── A2UI v0.9 Basic Catalog Components ──────────────────────────────────────
# These are the components defined in the A2UI v0.9 spec basic catalog.
# See: https://a2ui.org/specification/v0_9/basic_catalog.json

A2UI_CATALOG_COMPONENTS: Set[str] = {
    # Layout
    "Column", "Row", "List", "Card", "Tabs", "Modal", "Divider",
    # Content
    "Text", "Image", "Icon", "Video", "AudioPlayer",
    # Input
    "TextField", "CheckBox", "ChoicePicker", "Slider", "DateTimeInput",
    # Action
    "Button",
}

# Components that accept `children` (list of child IDs)
CONTAINER_COMPONENTS: Set[str] = {
    "Column", "Row", "List", "Tabs",
}

# Components that accept `child` (single child ID)
SINGLE_CHILD_COMPONENTS: Set[str] = {
    "Card", "Modal", "Button",
}

# Components that REQUIRE specific properties
REQUIRED_PROPS: Dict[str, List[str]] = {
    "Text": ["text"],
    "TextField": ["label"],
    "Button": ["child"],         # child is required (the label component)
    "CheckBox": ["label"],
    "ChoicePicker": ["label", "options"],
    "Slider": ["label"],
    "DateTimeInput": ["label"],
    "Image": ["src"],
}

# Text variant values
TEXT_VARIANTS: Set[str] = {"h1", "h2", "h3", "h4", "h5", "caption", "body"}

# ─── Validation Error Types ──────────────────────────────────────────────────

class A2UIValidationError:
    """Represents a single validation error with enough context for repair."""

    def __init__(self, code: str, message: str, path: str = "",
                 severity: str = "error", context: Optional[Dict] = None):
        self.code = code
        self.message = message
        self.path = path             # e.g. "messages[1].updateComponents.components[3]"
        self.severity = severity     # "error" | "warning"
        self.context = context or {}

    def __repr__(self):
        return f"A2UIValidationError({self.code}: {self.message} @ {self.path})"

    def to_dict(self) -> Dict:
        return {
            "code": self.code,
            "message": self.message,
            "path": self.path,
            "severity": self.severity,
            "context": self.context,
        }


# ─── Core Validator ──────────────────────────────────────────────────────────

def validate_a2ui_messages(messages: List[Dict]) -> List[A2UIValidationError]:
    """
    Validate a list of A2UI v0.9 messages.

    Checks:
      1. Message sequence (createSurface → updateComponents → updateDataModel)
      2. Exactly one component with id == "root" exists
      3. All children/child references resolve to existing component IDs
      4. No orphan components (every non-root component is referenced by a parent)
      5. No circular references in the component tree
      6. Component types are from the known catalog
      7. Required properties are present for each component type
      8. Data model paths in value bindings start with "/"
      9. surfaceId consistency across all messages

    Returns a list of A2UIValidationError objects (empty = valid).
    """
    errors: List[A2UIValidationError] = []

    if not isinstance(messages, list) or len(messages) == 0:
        errors.append(A2UIValidationError(
            "EMPTY_MESSAGES", "a2ui_messages must be a non-empty list.",
            path="messages",
        ))
        return errors

    # ── 1. Message sequence ────────────────────────────────────────────────
    surface_ids: Set[str] = set()
    has_create = False
    has_components = False
    has_data_model = False

    for idx, msg in enumerate(messages):
        path = f"messages[{idx}]"

        if not isinstance(msg, dict):
            errors.append(A2UIValidationError(
                "INVALID_MESSAGE_TYPE",
                f"Message at index {idx} is not a dict (got {type(msg).__name__}).",
                path=path,
            ))
            continue

        keys = set(msg.keys())
        valid_keys = {"createSurface", "updateComponents", "updateDataModel", "deleteSurface"}
        msg_keys = keys & valid_keys

        if not msg_keys:
            errors.append(A2UIValidationError(
                "UNKNOWN_MESSAGE_KEY",
                f"Message has no recognized A2UI key. Keys: {keys}",
                path=path,
                severity="warning",
            ))
            continue

        if "createSurface" in msg:
            if idx != 0:
                errors.append(A2UIValidationError(
                    "CREATE_SURFACE_NOT_FIRST",
                    "createSurface must be the first message.",
                    path=path,
                    severity="warning",
                ))
            cs = msg["createSurface"]
            if isinstance(cs, dict):
                sid = cs.get("surfaceId", "")
                if sid:
                    surface_ids.add(sid)
                else:
                    errors.append(A2UIValidationError(
                        "MISSING_SURFACE_ID",
                        "createSurface is missing surfaceId.",
                        path=f"{path}.createSurface",
                    ))
            has_create = True

        if "updateComponents" in msg:
            has_components = True
            uc = msg["updateComponents"]
            if isinstance(uc, dict):
                sid = uc.get("surfaceId", "")
                if sid:
                    surface_ids.add(sid)

        if "updateDataModel" in msg:
            has_data_model = True

    if not has_create:
        errors.append(A2UIValidationError(
            "MISSING_CREATE_SURFACE",
            "No createSurface message found. A surface must be created first.",
            path="messages",
        ))

    if not has_components:
        errors.append(A2UIValidationError(
            "MISSING_UPDATE_COMPONENTS",
            "No updateComponents message found.",
            path="messages",
        ))
        return errors  # Can't validate components without them

    # Check surfaceId consistency
    if len(surface_ids) > 1:
        errors.append(A2UIValidationError(
            "INCONSISTENT_SURFACE_ID",
            f"Multiple surfaceIds found: {surface_ids}. All messages should reference the same surface.",
            path="messages",
            severity="warning",
            context={"surface_ids": list(surface_ids)},
        ))

    # ── 2-7. Component validation ──────────────────────────────────────────
    all_components: List[Dict] = []
    for msg in messages:
        if "updateComponents" in msg and isinstance(msg["updateComponents"], dict):
            comps = msg["updateComponents"].get("components", [])
            if isinstance(comps, list):
                all_components.extend(comps)

    if not all_components:
        errors.append(A2UIValidationError(
            "NO_COMPONENTS",
            "updateComponents.components is empty.",
            path="messages[*].updateComponents.components",
        ))
        return errors

    # Build ID → component map
    component_ids: Dict[str, Dict] = {}
    duplicate_ids: List[str] = []

    for idx, comp in enumerate(all_components):
        path = f"components[{idx}]"
        if not isinstance(comp, dict):
            errors.append(A2UIValidationError(
                "INVALID_COMPONENT", f"Component at index {idx} is not a dict.",
                path=path,
            ))
            continue

        comp_id = comp.get("id")
        if not comp_id or not isinstance(comp_id, str):
            errors.append(A2UIValidationError(
                "MISSING_COMPONENT_ID",
                f"Component at index {idx} has no 'id' or id is not a string.",
                path=path,
            ))
            continue

        if comp_id in component_ids:
            duplicate_ids.append(comp_id)
        component_ids[comp_id] = comp

    for dup in duplicate_ids:
        errors.append(A2UIValidationError(
            "DUPLICATE_COMPONENT_ID",
            f"Duplicate component id: '{dup}'.",
            path=f"components[id={dup}]",
        ))

    # 2. Check for root component
    if "root" not in component_ids:
        errors.append(A2UIValidationError(
            "MISSING_ROOT_COMPONENT",
            "No component with id='root' found. Exactly one root component is required.",
            path="components",
        ))

    # 3-7. Validate each component
    referenced_ids: Set[str] = {"root"}  # root is implicitly referenced

    for comp_id, comp in component_ids.items():
        path = f"components[id={comp_id}]"
        comp_type = comp.get("component")

        # 6. Validate component type
        if not comp_type or not isinstance(comp_type, str):
            errors.append(A2UIValidationError(
                "MISSING_COMPONENT_TYPE",
                f"Component '{comp_id}' has no 'component' type field.",
                path=path,
            ))
            continue

        if comp_type not in A2UI_CATALOG_COMPONENTS:
            errors.append(A2UIValidationError(
                "UNKNOWN_COMPONENT_TYPE",
                f"Component '{comp_id}' has unknown type '{comp_type}'. "
                f"Known types: {sorted(A2UI_CATALOG_COMPONENTS)}",
                path=path,
                severity="warning",
                context={"component_type": comp_type, "component_id": comp_id},
            ))

        # 3. Validate children references
        children = comp.get("children")
        if children is not None:
            if comp_type not in CONTAINER_COMPONENTS:
                errors.append(A2UIValidationError(
                    "INVALID_CHILDREN_ON_NON_CONTAINER",
                    f"Component '{comp_id}' (type={comp_type}) has 'children' but is not a container component.",
                    path=path,
                    severity="warning",
                ))
            if isinstance(children, list):
                for child_idx, child_id in enumerate(children):
                    if not isinstance(child_id, str):
                        errors.append(A2UIValidationError(
                            "INVALID_CHILD_REFERENCE",
                            f"children[{child_idx}] of '{comp_id}' is not a string (got {type(child_id).__name__}).",
                            path=f"{path}.children[{child_idx}]",
                        ))
                        continue
                    referenced_ids.add(child_id)
                    if child_id not in component_ids:
                        errors.append(A2UIValidationError(
                            "UNRESOLVED_CHILD_REFERENCE",
                            f"Component '{comp_id}' references child '{child_id}' which does not exist.",
                            path=f"{path}.children",
                            context={"parent_id": comp_id, "child_id": child_id},
                        ))
            else:
                errors.append(A2UIValidationError(
                    "CHILDREN_NOT_ARRAY",
                    f"'children' of '{comp_id}' is not an array.",
                    path=f"{path}.children",
                ))

        # Validate child (single) reference
        child = comp.get("child")
        if child is not None:
            if isinstance(child, str):
                referenced_ids.add(child)
                if child not in component_ids:
                    errors.append(A2UIValidationError(
                        "UNRESOLVED_CHILD_REFERENCE",
                        f"Component '{comp_id}' references child '{child}' which does not exist.",
                        path=f"{path}.child",
                        context={"parent_id": comp_id, "child_id": child},
                    ))
            else:
                errors.append(A2UIValidationError(
                    "INVALID_CHILD_REFERENCE",
                    f"'child' of '{comp_id}' is not a string.",
                    path=f"{path}.child",
                ))

        # 7. Validate required properties
        if comp_type in REQUIRED_PROPS:
            for req_prop in REQUIRED_PROPS[comp_type]:
                if req_prop not in comp:
                    errors.append(A2UIValidationError(
                        "MISSING_REQUIRED_PROPERTY",
                        f"Component '{comp_id}' (type={comp_type}) is missing required property '{req_prop}'.",
                        path=f"{path}.{req_prop}",
                        severity="warning",
                        context={"component_id": comp_id, "property": req_prop},
                    ))

        # 8. Validate data binding paths
        value = comp.get("value")
        if isinstance(value, dict) and "path" in value:
            binding_path = value["path"]
            if isinstance(binding_path, str) and not binding_path.startswith("/"):
                errors.append(A2UIValidationError(
                    "RELATIVE_DATA_PATH",
                    f"Component '{comp_id}' has relative data binding path '{binding_path}'. "
                    "A2UI v0.9 paths should be absolute (start with '/').",
                    path=f"{path}.value.path",
                    severity="warning",
                ))

    # 4. Check for orphan components
    orphans = set(component_ids.keys()) - referenced_ids
    for orphan_id in orphans:
        errors.append(A2UIValidationError(
            "ORPHAN_COMPONENT",
            f"Component '{orphan_id}' is not referenced by any parent. "
            "It won't appear in the rendered tree.",
            path=f"components[id={orphan_id}]",
            severity="warning",
            context={"component_id": orphan_id},
        ))

    # 5. Detect circular references
    circular = _detect_cycles(component_ids)
    for cycle in circular:
        errors.append(A2UIValidationError(
            "CIRCULAR_REFERENCE",
            f"Circular reference detected: {' → '.join(cycle)}",
            path="components",
            context={"cycle": cycle},
        ))

    # ── 9. Validate data model ─────────────────────────────────────────────
    for idx, msg in enumerate(messages):
        if "updateDataModel" in msg:
            dm = msg["updateDataModel"]
            if isinstance(dm, dict):
                dm_path = dm.get("path")
                if dm_path and isinstance(dm_path, str) and not dm_path.startswith("/"):
                    errors.append(A2UIValidationError(
                        "RELATIVE_DATA_MODEL_PATH",
                        f"updateDataModel path '{dm_path}' should start with '/'.",
                        path=f"messages[{idx}].updateDataModel.path",
                        severity="warning",
                    ))
                value = dm.get("value")
                if value is None:
                    errors.append(A2UIValidationError(
                        "MISSING_DATA_MODEL_VALUE",
                        "updateDataModel is missing 'value' field.",
                        path=f"messages[{idx}].updateDataModel",
                        severity="warning",
                    ))

    return errors


def _detect_cycles(components: Dict[str, Dict]) -> List[List[str]]:
    """Detect cycles in the component tree using DFS."""
    cycles: List[List[str]] = []
    visited: Set[str] = set()
    rec_stack: Set[str] = set()

    def dfs(node_id: str, path: List[str]):
        if node_id in rec_stack:
            # Found a cycle
            cycle_start = path.index(node_id)
            cycles.append(path[cycle_start:] + [node_id])
            return
        if node_id in visited:
            return
        if node_id not in components:
            return

        visited.add(node_id)
        rec_stack.add(node_id)
        path.append(node_id)

        comp = components[node_id]
        children = comp.get("children", [])
        if isinstance(children, list):
            for child_id in children:
                if isinstance(child_id, str):
                    dfs(child_id, path[:])

        child = comp.get("child")
        if isinstance(child, str):
            dfs(child, path[:])

        rec_stack.discard(node_id)

    for comp_id in components:
        if comp_id not in visited:
            dfs(comp_id, [])

    return cycles


# ─── Auto-Repair ─────────────────────────────────────────────────────────────

def repair_a2ui_messages(
    messages: List[Dict],
    errors: List[A2UIValidationError],
) -> Tuple[List[Dict], List[str]]:
    """
    Attempt to automatically repair common A2UI structural issues.

    Repairs:
      - MISSING_CREATE_SURFACE → Inject default createSurface at index 0
      - MISSING_ROOT_COMPONENT → Wrap all top-level components in a Column root
      - CREATE_SURFACE_NOT_FIRST → Reorder messages
      - MISSING_DATA_MODEL_VALUE → Add empty data model
      - UNRESOLVED_CHILD_REFERENCE → Remove dangling references
      - ORPHAN_COMPONENT → Append orphans to root's children
      - RELATIVE_DATA_PATH → Prepend "/" to binding paths
      - MISSING_REQUIRED_PROPERTY → Add sensible defaults

    Returns (repaired_messages, repair_log).
    """
    import copy
    repaired = copy.deepcopy(messages)
    log: List[str] = []

    error_codes = {e.code for e in errors}

    # ── Reorder: createSurface first ───────────────────────────────────────
    if "CREATE_SURFACE_NOT_FIRST" in error_codes:
        cs_idx = None
        for i, msg in enumerate(repaired):
            if isinstance(msg, dict) and "createSurface" in msg:
                cs_idx = i
                break
        if cs_idx is not None and cs_idx != 0:
            cs_msg = repaired.pop(cs_idx)
            repaired.insert(0, cs_msg)
            log.append(f"Moved createSurface from index {cs_idx} to 0.")

    # ── Inject missing createSurface ───────────────────────────────────────
    if "MISSING_CREATE_SURFACE" in error_codes:
        repaired.insert(0, {
            "createSurface": {
                "surfaceId": "bancs-surface-auto",
                "catalogId": "https://a2ui.org/specification/v0_9/basic_catalog.json",
                "theme": {
                    "primaryColor": "#004C97",
                    "agentDisplayName": "TCS BaNCS",
                },
            }
        })
        log.append("Injected default createSurface message.")

    # Gather surface ID
    surface_id = "bancs-surface-auto"
    for msg in repaired:
        if isinstance(msg, dict) and "createSurface" in msg:
            cs = msg["createSurface"]
            if isinstance(cs, dict):
                surface_id = cs.get("surfaceId", surface_id)
            break

    # ── Fix components ─────────────────────────────────────────────────────
    for msg in repaired:
        if not isinstance(msg, dict) or "updateComponents" not in msg:
            continue

        uc = msg["updateComponents"]
        if not isinstance(uc, dict):
            continue

        components = uc.get("components", [])
        if not isinstance(components, list):
            continue

        comp_map = {}
        for comp in components:
            if isinstance(comp, dict) and "id" in comp:
                comp_map[comp["id"]] = comp

        # Fix: Missing root → wrap all top-level components in a Column
        if "MISSING_ROOT_COMPONENT" in error_codes and "root" not in comp_map:
            top_level_ids = _find_top_level_ids(comp_map)
            root = {
                "id": "root",
                "component": "Column",
                "children": top_level_ids,
            }
            components.insert(0, root)
            comp_map["root"] = root
            log.append(f"Created root Column wrapping top-level components: {top_level_ids}")

        # Fix: Remove unresolved child references
        for err in errors:
            if err.code == "UNRESOLVED_CHILD_REFERENCE":
                parent_id = err.context.get("parent_id")
                child_id = err.context.get("child_id")
                if parent_id in comp_map:
                    parent = comp_map[parent_id]
                    if "children" in parent and isinstance(parent["children"], list):
                        if child_id in parent["children"]:
                            parent["children"].remove(child_id)
                            log.append(f"Removed dangling child ref '{child_id}' from '{parent_id}'.children")
                    if parent.get("child") == child_id:
                        parent.pop("child", None)
                        log.append(f"Removed dangling child ref '{child_id}' from '{parent_id}'.child")

        # Fix: Append orphan components to root
        if "root" in comp_map:
            root_comp = comp_map["root"]
            root_children = root_comp.get("children", [])
            if not isinstance(root_children, list):
                root_children = []
                root_comp["children"] = root_children

            all_referenced = {"root"}
            for comp in comp_map.values():
                for cid in comp.get("children", []):
                    if isinstance(cid, str):
                        all_referenced.add(cid)
                child = comp.get("child")
                if isinstance(child, str):
                    all_referenced.add(child)

            for orphan_err in errors:
                if orphan_err.code == "ORPHAN_COMPONENT":
                    orphan_id = orphan_err.context.get("component_id")
                    if orphan_id and orphan_id in comp_map and orphan_id not in all_referenced:
                        root_children.append(orphan_id)
                        log.append(f"Appended orphan '{orphan_id}' to root.children")

        # Fix: Prepend "/" to relative data binding paths
        for comp in components:
            if isinstance(comp, dict):
                value = comp.get("value")
                if isinstance(value, dict) and "path" in value:
                    p = value["path"]
                    if isinstance(p, str) and not p.startswith("/"):
                        value["path"] = "/" + p
                        log.append(f"Fixed relative path '{p}' → '/{p}' in component '{comp.get('id')}'")

        # Fix: Add missing required properties with defaults
        for comp in components:
            if not isinstance(comp, dict):
                continue
            comp_type = comp.get("component", "")
            comp_id = comp.get("id", "?")
            if comp_type in REQUIRED_PROPS:
                for prop in REQUIRED_PROPS[comp_type]:
                    if prop not in comp:
                        default = _get_default_property(comp_type, prop, comp_id)
                        if default is not None:
                            comp[prop] = default
                            log.append(f"Added default {prop}={repr(default)} to '{comp_id}' ({comp_type})")

        uc["components"] = components

    # ── Fix missing data model ─────────────────────────────────────────────
    has_dm = any(
        isinstance(m, dict) and "updateDataModel" in m
        for m in repaired
    )
    if not has_dm and "MISSING_DATA_MODEL_VALUE" not in error_codes:
        # Always ensure a data model exists
        repaired.append({
            "updateDataModel": {
                "surfaceId": surface_id,
                "path": "/",
                "value": {},
            }
        })
        log.append("Added empty updateDataModel.")

    return repaired, log


def _find_top_level_ids(comp_map: Dict[str, Dict]) -> List[str]:
    """Find component IDs that are not referenced by any other component."""
    all_ids = set(comp_map.keys())
    referenced = set()
    for comp in comp_map.values():
        for cid in comp.get("children", []):
            if isinstance(cid, str):
                referenced.add(cid)
        child = comp.get("child")
        if isinstance(child, str):
            referenced.add(child)
    top_level = all_ids - referenced
    return sorted(top_level)


def _get_default_property(comp_type: str, prop: str, comp_id: str) -> Any:
    """Return a sensible default for a missing required property."""
    defaults = {
        ("Text", "text"): "(empty)",
        ("TextField", "label"): "Input",
        ("Button", "child"): None,  # Can't auto-fix: needs a Text child component
        ("CheckBox", "label"): "Option",
        ("ChoicePicker", "label"): "Select",
        ("ChoicePicker", "options"): [{"label": "Option 1", "value": "opt1"}],
        ("Slider", "label"): "Value",
        ("DateTimeInput", "label"): "Date",
        ("Image", "src"): "",
    }
    return defaults.get((comp_type, prop))


# ─── Convenience: validate + repair pipeline ─────────────────────────────────

def validate_and_repair(messages: List[Dict]) -> Tuple[List[Dict], List[A2UIValidationError], List[str]]:
    """
    Run validation, then auto-repair, then re-validate.
    Returns (final_messages, remaining_errors, repair_log).
    """
    errors = validate_a2ui_messages(messages)

    if not errors:
        return messages, [], []

    # Separate hard errors from warnings
    hard_errors = [e for e in errors if e.severity == "error"]
    warnings = [e for e in errors if e.severity == "warning"]

    # Only attempt repair if there are fixable issues
    repaired, repair_log = repair_a2ui_messages(messages, errors)

    # Re-validate after repair
    remaining = validate_a2ui_messages(repaired)
    remaining_hard = [e for e in remaining if e.severity == "error"]

    return repaired, remaining, repair_log