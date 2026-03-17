/**
 * A2UI v0.9 Frontend Validator
 * ─────────────────────────────
 * Validates A2UI messages on the client side BEFORE feeding them to the
 * v0.9→v0.8 translation layer. Catches issues that would cause silent
 * rendering failures in @xpert-ai/a2ui-react.
 *
 * Usage:
 *   import { validateA2UIMessages, repairA2UIMessages } from '@/utils/a2ui-validator';
 *
 *   // In A2UISurfaceInner, before calling translateV09ToV08:
 *   const { errors, warnings } = validateA2UIMessages(messages);
 *   if (errors.length > 0) {
 *     const repaired = repairA2UIMessages(messages, errors);
 *     const translated = translateV09ToV08(repaired);
 *   }
 */

// ── A2UI v0.9 catalog ────────────────────────────────────────────────────────

export const A2UI_CATALOG_COMPONENTS = new Set([
  "Text", "Image", "Icon", "Video", "AudioPlayer",   // Content
  "Column", "Row", "List", "Card", "Tabs", "Modal", "Divider", // Layout
  "TextField", "CheckBox", "ChoicePicker", "Slider", "DateTimeInput", // Input
  "Button",                                                       // Action
]);

const CONTAINER_COMPONENTS = new Set(["Column", "Row", "List", "Tabs"]);
const SINGLE_CHILD_COMPONENTS = new Set(["Card", "Modal", "Button"]);

const REQUIRED_PROPS: Record<string, string[]> = {
  Text: ["text"],
  TextField: ["label"],
  Button: ["child"],
  CheckBox: ["label"],
  ChoicePicker: ["label", "options"],
  Slider: ["label"],
  DateTimeInput: ["label"],
  Image: ["src"],
};

// ── Error types ──────────────────────────────────────────────────────────────

export interface A2UIValidationError {
  code: string;
  message: string;
  path: string;
  severity: "error" | "warning";
  context?: Record<string, unknown>;
}

export interface ValidationResult {
  errors: A2UIValidationError[];
  warnings: A2UIValidationError[];
  isValid: boolean;
}

// ── Validator ────────────────────────────────────────────────────────────────

export function validateA2UIMessages(messages: unknown[]): ValidationResult {
  const all: A2UIValidationError[] = [];

  if (!Array.isArray(messages) || messages.length === 0) {
    all.push({
      code: "EMPTY_MESSAGES",
      message: "a2ui_messages must be a non-empty array.",
      path: "messages",
      severity: "error",
    });
    return { errors: all, warnings: [], isValid: false };
  }

  // ── Message sequence ───────────────────────────────────────────────────
  let hasCreate = false;
  let hasComponents = false;
  const surfaceIds = new Set<string>();

  for (let idx = 0; idx < messages.length; idx++) {
    const msg = messages[idx] as Record<string, unknown>;
    const path = `messages[${idx}]`;

    if (typeof msg !== "object" || msg === null) {
      all.push({
        code: "INVALID_MESSAGE_TYPE",
        message: `Message at index ${idx} is not an object.`,
        path,
        severity: "error",
      });
      continue;
    }

    if ("createSurface" in msg) {
      if (idx !== 0) {
        all.push({
          code: "CREATE_SURFACE_NOT_FIRST",
          message: "createSurface should be the first message.",
          path,
          severity: "warning",
        });
      }
      hasCreate = true;
      const cs = msg.createSurface as Record<string, unknown>;
      if (cs?.surfaceId) surfaceIds.add(cs.surfaceId as string);
    }

    if ("updateComponents" in msg) {
      hasComponents = true;
      const uc = msg.updateComponents as Record<string, unknown>;
      if (uc?.surfaceId) surfaceIds.add(uc.surfaceId as string);
    }
  }

  if (!hasCreate) {
    all.push({
      code: "MISSING_CREATE_SURFACE",
      message: "No createSurface message found.",
      path: "messages",
      severity: "error",
    });
  }

  if (!hasComponents) {
    all.push({
      code: "MISSING_UPDATE_COMPONENTS",
      message: "No updateComponents message found.",
      path: "messages",
      severity: "error",
    });
    return splitResult(all);
  }

  if (surfaceIds.size > 1) {
    all.push({
      code: "INCONSISTENT_SURFACE_ID",
      message: `Multiple surfaceIds: ${[...surfaceIds].join(", ")}`,
      path: "messages",
      severity: "warning",
      context: { surfaceIds: [...surfaceIds] },
    });
  }

  // ── Component validation ───────────────────────────────────────────────
  const allComponents: Record<string, unknown>[] = [];
  for (const msg of messages) {
    const m = msg as Record<string, unknown>;
    if (m.updateComponents && typeof m.updateComponents === "object") {
      const uc = m.updateComponents as Record<string, unknown>;
      const comps = uc.components;
      if (Array.isArray(comps)) {
        allComponents.push(...(comps as Record<string, unknown>[]));
      }
    }
  }

  if (allComponents.length === 0) {
    all.push({
      code: "NO_COMPONENTS",
      message: "updateComponents.components is empty.",
      path: "components",
      severity: "error",
    });
    return splitResult(all);
  }

  // Build ID map
  const compMap = new Map<string, Record<string, unknown>>();
  for (let idx = 0; idx < allComponents.length; idx++) {
    const comp = allComponents[idx];
    const id = comp?.id as string;
    if (!id) {
      all.push({
        code: "MISSING_COMPONENT_ID",
        message: `Component at index ${idx} has no id.`,
        path: `components[${idx}]`,
        severity: "error",
      });
      continue;
    }
    if (compMap.has(id)) {
      all.push({
        code: "DUPLICATE_COMPONENT_ID",
        message: `Duplicate id: "${id}".`,
        path: `components[id=${id}]`,
        severity: "error",
      });
    }
    compMap.set(id, comp);
  }

  // Root check
  if (!compMap.has("root")) {
    all.push({
      code: "MISSING_ROOT_COMPONENT",
      message: 'No component with id="root" found.',
      path: "components",
      severity: "error",
    });
  }

  // Per-component checks
  const referencedIds = new Set<string>(["root"]);

  for (const [compId, comp] of compMap) {
    const path = `components[id=${compId}]`;
    const compType = comp.component as string;

    if (!compType) {
      all.push({
        code: "MISSING_COMPONENT_TYPE",
        message: `Component "${compId}" has no type.`,
        path,
        severity: "error",
      });
      continue;
    }

    if (!A2UI_CATALOG_COMPONENTS.has(compType)) {
      all.push({
        code: "UNKNOWN_COMPONENT_TYPE",
        message: `Unknown type "${compType}" on "${compId}".`,
        path,
        severity: "warning",
        context: { component_type: compType, component_id: compId },
      });
    }

    // Children refs
    const children = comp.children as string[] | undefined;
    if (Array.isArray(children)) {
      for (const childId of children) {
        if (typeof childId !== "string") continue;
        referencedIds.add(childId);
        if (!compMap.has(childId)) {
          all.push({
            code: "UNRESOLVED_CHILD_REFERENCE",
            message: `"${compId}" references child "${childId}" which doesn't exist.`,
            path: `${path}.children`,
            severity: "error",
            context: { parent_id: compId, child_id: childId },
          });
        }
      }
    }

    const child = comp.child as string | undefined;
    if (typeof child === "string") {
      referencedIds.add(child);
      if (!compMap.has(child)) {
        all.push({
          code: "UNRESOLVED_CHILD_REFERENCE",
          message: `"${compId}" references child "${child}" which doesn't exist.`,
          path: `${path}.child`,
          severity: "error",
          context: { parent_id: compId, child_id: child },
        });
      }
    }

    // Required props
    if (compType in REQUIRED_PROPS) {
      for (const prop of REQUIRED_PROPS[compType]) {
        if (!(prop in comp)) {
          all.push({
            code: "MISSING_REQUIRED_PROPERTY",
            message: `"${compId}" (${compType}) is missing required property "${prop}".`,
            path: `${path}.${prop}`,
            severity: "warning",
            context: { component_id: compId, property: prop },
          });
        }
      }
    }

    // Data binding paths
    const value = comp.value as { path?: string } | undefined;
    if (value?.path && typeof value.path === "string" && !value.path.startsWith("/")) {
      all.push({
        code: "RELATIVE_DATA_PATH",
        message: `"${compId}" has relative path "${value.path}".`,
        path: `${path}.value.path`,
        severity: "warning",
      });
    }
  }

  // Orphan check
  for (const compId of compMap.keys()) {
    if (!referencedIds.has(compId)) {
      all.push({
        code: "ORPHAN_COMPONENT",
        message: `"${compId}" is not referenced by any parent.`,
        path: `components[id=${compId}]`,
        severity: "warning",
        context: { component_id: compId },
      });
    }
  }

  // Cycle detection
  const cycles = detectCycles(compMap);
  for (const cycle of cycles) {
    all.push({
      code: "CIRCULAR_REFERENCE",
      message: `Circular reference: ${cycle.join(" → ")}`,
      path: "components",
      severity: "error",
      context: { cycle },
    });
  }

  return splitResult(all);
}

// ── Cycle detection ──────────────────────────────────────────────────────────

function detectCycles(compMap: Map<string, Record<string, unknown>>): string[][] {
  const cycles: string[][] = [];
  const visited = new Set<string>();
  const recStack = new Set<string>();

  function dfs(nodeId: string, path: string[]) {
    if (recStack.has(nodeId)) {
      const start = path.indexOf(nodeId);
      cycles.push([...path.slice(start), nodeId]);
      return;
    }
    if (visited.has(nodeId) || !compMap.has(nodeId)) return;

    visited.add(nodeId);
    recStack.add(nodeId);

    const comp = compMap.get(nodeId)!;
    const children = comp.children as string[] | undefined;
    if (Array.isArray(children)) {
      for (const cid of children) {
        if (typeof cid === "string") dfs(cid, [...path, nodeId]);
      }
    }
    const child = comp.child as string | undefined;
    if (typeof child === "string") dfs(child, [...path, nodeId]);

    recStack.delete(nodeId);
  }

  for (const id of compMap.keys()) {
    if (!visited.has(id)) dfs(id, []);
  }
  return cycles;
}

// ── Auto-repair ──────────────────────────────────────────────────────────────

export function repairA2UIMessages(
  messages: unknown[],
  errors: A2UIValidationError[]
): unknown[] {
  const repaired = JSON.parse(JSON.stringify(messages)) as Record<string, unknown>[];
  const errorCodes = new Set(errors.map((e) => e.code));

  // Reorder createSurface first
  if (errorCodes.has("CREATE_SURFACE_NOT_FIRST")) {
    const csIdx = repaired.findIndex((m) => "createSurface" in m);
    if (csIdx > 0) {
      const [cs] = repaired.splice(csIdx, 1);
      repaired.unshift(cs);
      console.log("[A2UI Repair] Moved createSurface to index 0.");
    }
  }

  // Inject missing createSurface
  if (errorCodes.has("MISSING_CREATE_SURFACE")) {
    repaired.unshift({
      createSurface: {
        surfaceId: "bancs-surface-auto",
        catalogId: "https://a2ui.org/specification/v0_9/basic_catalog.json",
        theme: { primaryColor: "#004C97", agentDisplayName: "TCS BaNCS" },
      },
    });
    console.log("[A2UI Repair] Injected default createSurface.");
  }

  // Fix components
  for (const msg of repaired) {
    if (!("updateComponents" in msg)) continue;
    const uc = msg.updateComponents as Record<string, unknown>;
    if (!uc) continue;
    const components = (uc.components ?? []) as Record<string, unknown>[];

    const compMap = new Map<string, Record<string, unknown>>();
    for (const c of components) {
      if (c?.id) compMap.set(c.id as string, c);
    }

    // Inject root if missing
    if (errorCodes.has("MISSING_ROOT_COMPONENT") && !compMap.has("root")) {
      const allIds = new Set(compMap.keys());
      const referenced = new Set<string>();
      for (const c of compMap.values()) {
        const ch = c.children as string[] | undefined;
        if (Array.isArray(ch)) ch.forEach((id) => referenced.add(id));
        if (typeof c.child === "string") referenced.add(c.child);
      }
      const topLevel = [...allIds].filter((id) => !referenced.has(id));
      const root = { id: "root", component: "Column", children: topLevel };
      components.unshift(root);
      compMap.set("root", root);
      console.log("[A2UI Repair] Created root Column:", topLevel);
    }

    // Remove dangling child refs
    for (const err of errors) {
      if (err.code !== "UNRESOLVED_CHILD_REFERENCE") continue;
      const parentId = err.context?.parent_id as string;
      const childId = err.context?.child_id as string;
      if (!parentId || !childId) continue;
      const parent = compMap.get(parentId);
      if (!parent) continue;
      const ch = parent.children as string[] | undefined;
      if (Array.isArray(ch)) {
        const idx = ch.indexOf(childId);
        if (idx >= 0) {
          ch.splice(idx, 1);
          console.log(`[A2UI Repair] Removed dangling ref "${childId}" from "${parentId}".`);
        }
      }
      if (parent.child === childId) {
        delete parent.child;
        console.log(`[A2UI Repair] Removed dangling child "${childId}" from "${parentId}".`);
      }
    }

    // Adopt orphans
    const rootComp = compMap.get("root");
    if (rootComp) {
      const allReferenced = new Set<string>(["root"]);
      for (const c of compMap.values()) {
        const ch = c.children as string[] | undefined;
        if (Array.isArray(ch)) ch.forEach((id) => allReferenced.add(id));
        if (typeof c.child === "string") allReferenced.add(c.child);
      }
      const rootChildren = (rootComp.children ?? []) as string[];
      for (const err of errors) {
        if (err.code !== "ORPHAN_COMPONENT") continue;
        const orphanId = err.context?.component_id as string;
        if (orphanId && compMap.has(orphanId) && !allReferenced.has(orphanId)) {
          rootChildren.push(orphanId);
          console.log(`[A2UI Repair] Adopted orphan "${orphanId}" into root.`);
        }
      }
      rootComp.children = rootChildren;
    }

    // Fix relative paths
    for (const comp of components) {
      const value = comp.value as { path?: string } | undefined;
      if (value?.path && typeof value.path === "string" && !value.path.startsWith("/")) {
        console.log(`[A2UI Repair] Fixed path "${value.path}" → "/${value.path}"`);
        value.path = "/" + value.path;
      }
    }

    uc.components = components;
  }

  return repaired;
}

// ── Helpers ──────────────────────────────────────────────────────────────────

function splitResult(all: A2UIValidationError[]): ValidationResult {
  const errors = all.filter((e) => e.severity === "error");
  const warnings = all.filter((e) => e.severity === "warning");
  return { errors, warnings, isValid: errors.length === 0 };
}