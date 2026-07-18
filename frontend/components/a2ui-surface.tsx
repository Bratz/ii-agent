"use client";

/**
 * A2UISurface
 * ───────────
 * Renders an A2UI v0.9 surface in the FORM tab using @xpert-ai/a2ui-react.
 * Styled with glassmorphism to match the existing UI/UX design system.
 *
 * Responsibilities:
 *   1. Receives an array of A2UI v0.9 messages from app context (via processMessages)
 *   2. Renders the surface using A2UIProvider + A2UIRenderer
 *   3. Sends user actions (button clicks, form submits) back to the server via WebSocket
 *   4. Shows an empty state when no surface is active
 *
 * Install: npm install @xpert-ai/a2ui-react
 * tailwind.config.js — add: "./node_modules/@xpert-ai/**\/*.{js,ts,jsx,tsx}"
 */

import React, { useState, useEffect, useCallback } from "react";
import {
  A2UIProvider,
  A2UIRenderer,
  useA2UI,
  ThemeProvider,
  Types,
} from "@xpert-ai/a2ui-react";
import { motion, AnimatePresence } from "framer-motion";
import { LayoutGrid, RefreshCw, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAppContext } from "@/context/app-context";
import type { A2UIMessage, A2UIAction } from "@/typings/agent";

// ── Types from @xpert-ai/a2ui-react ─────────────────────────────────────────
// @ts-ignore — suppress if types not yet resolved in your project
type XpertA2UIAction = {
  name: string;
  surfaceId: string;
  sourceComponentId: string;
  timestamp: number;
  context?: Record<string, unknown>;
};

interface A2UISurfaceProps {
  /** Called when the user sends an A2UI action (e.g., form submit) */
  onAction?: (action: A2UIAction) => void;
  /** Called when the user explicitly closes/clears the surface */
  onClear?: () => void;
}

// ────────────────────────────────────────────────────────────────────────────
// Dark-mode theme for A2UI — overrides default gray-on-white to light-on-dark
// for glassmorphism background contrast.
// ────────────────────────────────────────────────────────────────────────────
const darkTheme: Types.Theme = {
  components: {
    AudioPlayer: {},
    Button: {
      "inline-flex": true, "items-center": true, "justify-center": true,
      "whitespace-nowrap": true, "rounded": true, "text-base": true,
      "font-medium": true, "transition-colors": true,
      "focus-visible:outline-none": true, "focus-visible:ring-2": true,
      "focus-visible:ring-primary": true, "focus-visible:ring-offset-2": true,
      "disabled:pointer-events-none": true, "disabled:opacity-50": true,
      "bg-primary": true, "text-white": true, "hover:bg-primary": true,
      "h-9": true, "px-4": true, "py-2": true, "gap-2": true,
    },
    Card: {
      "surface-1": true, "p-4": true, "shadow-md": true,
    },
    Column: { "flex": true, "flex-col": true, "gap-2": true },
    CheckBox: {
      container: { "flex": true, "items-center": true, "gap-2": true },
      element: { "h-4": true, "w-4": true, "rounded": true, "border": true, "border-border": true },
      label: { "text-base": true, "text-foreground/90": true },
    },
    DateTimeInput: {
      container: { "flex": true, "flex-col": true, "gap-1.5": true },
      element: {
        "rounded": true, "border": true, "border-border": true,
        "bg-muted/60": true, "px-3": true, "py-2": true, "text-base": true,
        "text-foreground": true, "placeholder:text-muted-foreground": true,
      },
      label: { "text-base": true, "font-medium": true, "text-muted-foreground": true },
    },
    Divider: { "border-t": true, "border-border/60": true, "my-2": true },
    Image: {
      all: {}, icon: {}, avatar: { "rounded-full": true },
      smallFeature: {}, mediumFeature: {}, largeFeature: {}, header: {},
    },
    Icon: {
      "flex": true, "items-center": true, "justify-center": true,
      "size-10": true, "rounded-lg": true,
      "bg-muted/60": true, "shrink-0": true,
      "size-5": true, "text-muted-foreground": true,
    },
    List: { "flex": true, "flex-col": true, "gap-1": true },
    Modal: {
      backdrop: { "fixed": true, "inset-0": true, "bg-black/60": true, "z-50": true },
      element: {
        "bg-card": true, "border": true, "border-border/60": true,
        "rounded-lg": true, "p-6": true, "shadow-xl": true,
      },
    },
    MultipleChoice: {
      container: { "flex": true, "flex-col": true, "gap-2": true },
      element: {
        "rounded": true, "border": true, "border-border": true,
        "bg-muted/50": true, "px-3": true, "py-2": true,
        "text-base": true, "text-foreground/90": true, "cursor-pointer": true,
        "hover:bg-muted/70": true, "transition-colors": true,
      },
      label: { "text-base": true, "font-medium": true, "text-muted-foreground": true },
    },
    Row: { "flex": true, "flex-row": true, "gap-2": true, "items-center": true },
    Slider: {
      container: { "flex": true, "flex-col": true, "gap-1.5": true },
      element: { "w-full": true },
      label: { "text-base": true, "font-medium": true, "text-muted-foreground": true },
    },
    Tabs: {
      container: { "flex": true, "flex-col": true },
      element: { "p-4": true },
      controls: {
        all: { "flex": true, "border-b": true, "border-border/60": true, "gap-4": true, "text-muted-foreground": true },
        selected: { "border-b-2": true, "border-primary": true, "text-foreground": true },
      },
    },
    Text: {
      all: { "leading-relaxed": true },
      h1: { "text-3xl": true, "font-semibold": true, "tracking-tight": true, "text-foreground": true },
      h2: { "text-2xl": true, "font-semibold": true, "tracking-tight": true, "text-foreground": true },
      h3: { "text-xl": true, "font-semibold": true, "tracking-tight": true, "text-foreground/90": true },
      h4: { "text-lg": true, "font-medium": true, "text-foreground/90": true },
      h5: { "text-base": true, "font-medium": true, "text-muted-foreground": true },
      caption: { "text-sm": true, "text-muted-foreground": true },
      body: { "text-base": true, "leading-relaxed": true, "text-muted-foreground": true },
    },
    TextField: {
      container: { "flex": true, "flex-col": true, "gap-1.5": true },
      element: {
        "rounded": true, "border": true, "border-border": true,
        "bg-muted/60": true, "px-3": true, "py-2": true, "text-base": true,
        "text-foreground": true, "placeholder:text-muted-foreground": true,
        "focus:outline-none": true, "focus:ring-2": true, "focus:ring-primary/50": true,
        "focus:border-primary/50": true,
      },
      label: { "text-base": true, "font-medium": true, "text-muted-foreground": true },
    },
    Video: {},
  },
  elements: {
    a: { "text-primary": true, "underline": true, "hover:text-primary": true },
    audio: {},
    body: { "text-base": true, "text-muted-foreground": true },
    button: { "inline-flex": true, "items-center": true, "justify-center": true },
    h1: { "text-3xl": true, "font-semibold": true, "text-foreground": true },
    h2: { "text-2xl": true, "font-semibold": true, "text-foreground": true },
    h3: { "text-xl": true, "font-semibold": true, "text-foreground/90": true },
    h4: { "text-lg": true, "font-medium": true, "text-foreground/90": true },
    h5: { "text-base": true, "font-medium": true, "text-muted-foreground": true },
    iframe: {},
    input: { "rounded": true, "border": true, "border-border": true, "bg-muted/60": true, "px-3": true, "py-2": true, "text-base": true, "text-foreground": true },
    p: { "text-base": true, "text-muted-foreground": true },
    pre: { "bg-muted/50": true, "rounded": true, "p-3": true, "overflow-x-auto": true, "text-sm": true, "text-foreground/90": true },
    textarea: { "rounded": true, "border": true, "border-border": true, "bg-muted/60": true, "px-3": true, "py-2": true, "text-base": true, "text-foreground": true },
    video: {},
  },
  markdown: {
    p: ["text-muted-foreground", "text-base"],
    h1: ["text-3xl", "font-semibold", "text-foreground"],
    h2: ["text-2xl", "font-semibold", "text-foreground"],
    h3: ["text-xl", "font-semibold", "text-foreground/90"],
    h4: ["text-lg", "font-medium", "text-foreground/90"],
    h5: ["text-base", "font-medium", "text-muted-foreground"],
    ul: ["list-disc", "pl-4", "text-base", "text-muted-foreground"],
    ol: ["list-decimal", "pl-4", "text-base", "text-muted-foreground"],
    li: ["text-base", "text-muted-foreground"],
    a: ["text-primary", "underline"],
    strong: ["font-semibold", "text-foreground"],
    em: ["italic"],
  },
};

// ────────────────────────────────────────────────────────────────────────────
// v0.9 → v0.8 translation layer
// The LLM produces v0.9 keys (createSurface, updateComponents, updateDataModel)
// but @xpert-ai/a2ui-react uses @a2ui/lit/0.8 internally which expects
// (beginRendering, surfaceUpdate, dataModelUpdate) with different shapes.
//
// Key differences:
//   - Message keys:   createSurface → beginRendering
//                     updateComponents → surfaceUpdate
//                     updateDataModel → dataModelUpdate
//   - Components:     v0.9 flat {id, component:"Text", text:"Hi"}
//                     v0.8 nested {id, component:{Text:{text:{literalString:"Hi"}}}}
//   - String values:  v0.9 plain "Hello"  →  v0.8 {literalString:"Hello"}
//   - children:       v0.9 ["id1","id2"]  →  v0.8 {explicitList:["id1","id2"]}
//   - child:          stays as plain string (component ID reference)
//   - Data model:     v0.9 {value:{key:val}} → v0.8 {contents:[{key,valueString}]}
// ────────────────────────────────────────────────────────────────────────────

/** Keys whose string values are component ID references, NOT content. */
const COMPONENT_REF_KEYS = new Set(["child"]);

/**
 * Convert a v0.9 flat component property value to v0.8 format.
 * - plain strings → {literalString: val} (unless it's a component ref key)
 * - plain numbers → {literalNumber: val}
 * - plain booleans → {literalBoolean: val}
 * - arrays (children) → {explicitList: val}
 * - objects (path bindings, action) → pass through as-is
 */
function convertPropertyValue(key: string, val: unknown): unknown {
  if (val === null || val === undefined) return val;

  // child is a component ID reference — keep as plain string
  if (COMPONENT_REF_KEYS.has(key) && typeof val === "string") return val;

  // children array → explicitList wrapper
  if (key === "children" && Array.isArray(val)) {
    return { explicitList: val };
  }

  // Plain string content → literalString wrapper
  if (typeof val === "string") return { literalString: val };

  // Plain number → literalNumber wrapper
  if (typeof val === "number") return { literalNumber: val };

  // Plain boolean → literalBoolean wrapper
  if (typeof val === "boolean") return { literalBoolean: val };

  // Arrays (e.g. options) → recurse each element
  if (Array.isArray(val)) {
    return val.map((item, i) =>
      typeof item === "object" && item !== null
        ? convertPropertiesObject(item as Record<string, unknown>)
        : convertPropertyValue(String(i), item)
    );
  }

  // Objects — special handling for known v0.9→v0.8 differences
  if (typeof val === "object") {
    const obj = val as Record<string, unknown>;

    // v0.9 action: {call:"submit"} → v0.8 action: {name:"submit"}
    if (key === "action" && "call" in obj) {
      const { call: actionName, ...rest } = obj;
      return { name: actionName, ...rest };
    }

    // Path bindings {path:"/form/x"} — pass through as-is
    return val;
  }

  return val;
}

/** Convert all properties of a flat v0.9 component to v0.8 value wrappers. */
function convertPropertiesObject(
  props: Record<string, unknown>
): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  for (const [key, val] of Object.entries(props)) {
    result[key] = convertPropertyValue(key, val);
  }
  return result;
}

/** Convert v0.9 flat {value:{key:val}} to v0.8 ValueMap[] {contents:[{key,valueString}]}. */
function objectToValueMaps(obj: Record<string, unknown>): unknown[] {
  return Object.entries(obj).map(([key, val]) => {
    const vm: Record<string, unknown> = { key };
    if (val === null || val === undefined) {
      vm.valueString = "";
    } else if (typeof val === "string") {
      vm.valueString = val;
    } else if (typeof val === "number") {
      vm.valueNumber = val;
    } else if (typeof val === "boolean") {
      vm.valueBoolean = val;
    } else if (Array.isArray(val)) {
      vm.valueString = JSON.stringify(val);
    } else if (typeof val === "object") {
      vm.valueMap = objectToValueMaps(val as Record<string, unknown>);
    }
    return vm;
  });
}

function translateV09ToV08(messages: A2UIMessage[]): object[] {
  // v0.8 requires: surfaceUpdate (components) BEFORE beginRendering (activate).
  // v0.9 order is: createSurface → updateComponents → updateDataModel.
  // We translate each message, then reorder so beginRendering comes LAST.
  const translated = messages.map((msg) => {
    // v0.9 createSurface → v0.8 beginRendering
    if ("createSurface" in msg) {
      const cs = msg.createSurface as Record<string, unknown>;
      return {
        beginRendering: {
          surfaceId: cs.surfaceId ?? "bancs-surface",
          root: "root", // convention: root component always has id="root"
          styles: cs.theme
            ? Object.fromEntries(
                Object.entries(cs.theme as Record<string, string>).map(
                  ([k, v]) => [`--a2ui-${k}`, v]
                )
              )
            : undefined,
        },
      };
    }

    // v0.9 updateComponents → v0.8 surfaceUpdate
    // v0.9 flat:   {id:"t1", component:"Text", text:"Hello", variant:"h2"}
    // v0.8 nested:  {id:"t1", component:{Text:{text:{literalString:"Hello"}}}}
    if ("updateComponents" in msg) {
      const uc = msg.updateComponents as Record<string, unknown>;
      const flatComponents = (uc.components ?? []) as Record<string, unknown>[];
      const nestedComponents = flatComponents.map((comp) => {
        const { id, component: componentType, ...properties } = comp;
        const typeName = componentType as string;

        // v0.9 Button variant:"primary" → v0.8 primary:true
        if (typeName === "Button" && properties.variant === "primary") {
          delete properties.variant;
          properties.primary = true;
        }

        // v0.9 ChoicePicker → v0.8 MultipleChoice (component rename + options format)
        const v08Type = typeName === "ChoicePicker" ? "MultipleChoice" : typeName;

        // v0.9 ChoicePicker options: [{label:"A", id:"1"}, ...]
        // v0.8 MultipleChoice options: {explicitList: [{label:{literalString:"A"}, value:{literalString:"1"}}, ...]}
        if (typeName === "ChoicePicker" && Array.isArray(properties.options)) {
          properties.options = {
            explicitList: (properties.options as Array<Record<string, unknown>>).map((opt) => ({
              label: { literalString: String(opt.label ?? opt.id ?? "") },
              value: { literalString: String(opt.id ?? opt.value ?? opt.label ?? "") },
            })),
          };
        }

        const v08Props = convertPropertiesObject(properties);
        return {
          id,
          component: {
            [v08Type]: v08Props,
          },
        };
      });
      console.log("[A2UI] Nested v0.8 components:", nestedComponents);
      return {
        surfaceUpdate: {
          surfaceId: uc.surfaceId,
          components: nestedComponents,
        },
      };
    }

    // v0.9 updateDataModel → v0.8 dataModelUpdate
    if ("updateDataModel" in msg) {
      const udm = msg.updateDataModel as Record<string, unknown>;
      const value = (udm.value ?? {}) as Record<string, unknown>;
      return {
        dataModelUpdate: {
          surfaceId: udm.surfaceId,
          path: udm.path,
          contents: objectToValueMaps(value),
        },
      };
    }

    // v0.9 deleteSurface → v0.8 deleteSurface (same key)
    if ("deleteSurface" in msg) {
      return msg;
    }

    // Pass through unknown messages as-is (may already be v0.8)
    return msg;
  });

  // Reorder: surfaceUpdate and dataModelUpdate BEFORE beginRendering.
  // v0.8 requires components to exist before beginRendering activates rendering.
  const beginRendering: object[] = [];
  const others: object[] = [];
  for (const t of translated) {
    if (t && typeof t === "object" && "beginRendering" in t) {
      beginRendering.push(t);
    } else {
      others.push(t);
    }
  }
  return [...others, ...beginRendering];
}

// ────────────────────────────────────────────────────────────────────────────
// DirectA2UIForm — renders v0.9 A2UI messages as native React form
// Bypasses @xpert-ai/a2ui-react library for reliable rendering.
// Styled with BaNCS theme (#004C97) and glassmorphism.
// ────────────────────────────────────────────────────────────────────────────
// React already imported above — just import useState if not already

function AGMarkdown({ content, text }: any) {
  const md = content || text || "";
  // Convert basic markdown to HTML-safe rendering
  const lines = String(md).split("\n");
  return (
    <div className="prose prose-sm prose-invert max-w-none">
      {lines.map((line: string, i: number) => {
        const trimmed = line.trim();
        if (!trimmed) return <div key={i} className="h-2" />;
        if (trimmed.startsWith("### ")) return <h3 key={i} className="text-base font-semibold mt-3 mb-1">{trimmed.slice(4)}</h3>;
        if (trimmed.startsWith("## ")) return <h2 key={i} className="text-lg font-bold mt-4 mb-2">{trimmed.slice(3)}</h2>;
        if (trimmed.startsWith("# ")) return <h1 key={i} className="text-xl font-bold mt-4 mb-2">{trimmed.slice(2)}</h1>;
        if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
          return <div key={i} className="flex gap-2 ml-2"><span className="text-muted-foreground">•</span><span className="text-sm">{trimmed.slice(2)}</span></div>;
        }
        if (trimmed.startsWith("**") && trimmed.endsWith("**")) {
          return <div key={i} className="text-sm font-semibold mt-2">{trimmed.slice(2, -2)}</div>;
        }
        // Inline bold: replace **text** with <strong>
        const withBold = trimmed.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
        if (withBold !== trimmed) {
          return <div key={i} className="text-sm" dangerouslySetInnerHTML={{ __html: withBold }} />;
        }
        return <div key={i} className="text-sm text-muted-foreground">{trimmed}</div>;
      })}
    </div>
  );
}

// ── Card renderer ─────────────────────────────────────────────────────────
function AGCard({ title, children, content, description, header, footer, ...rest }: any) {
  return (
    <div className="rounded-lg border border-border/50 bg-card overflow-hidden">
      {(title || header) && (
        <div className="px-4 py-3 border-b border-border/30 bg-muted/10">
          <div className="text-sm font-semibold">{title || header}</div>
          {description && <div className="text-xs text-muted-foreground mt-0.5">{description}</div>}
        </div>
      )}
      <div className="px-4 py-3">
        {content && typeof content === 'string' ? (
          <AGMarkdown content={content} />
        ) : children && typeof children === 'string' ? (
          <AGMarkdown content={children} />
        ) : (
          <div className="text-sm text-muted-foreground">
            {content || children || Object.entries(rest).filter(([k]) => !['id', 'type', 'component'].includes(k)).map(([k, v]) => (
              <div key={k}><span className="text-muted-foreground/60">{k}: </span>{typeof v === 'string' ? v : JSON.stringify(v)}</div>
            ))}
          </div>
        )}
      </div>
      {footer && (
        <div className="px-4 py-2 border-t border-border/30 bg-muted/5 text-xs text-muted-foreground">{footer}</div>
      )}
    </div>
  );
}

// ── Fallback for Card with no children (A2UI v0.8) ───────────────────

function AGFallback({ type, props }: { type: string; props: any }) {
  return (
    <div className="rounded-lg border border-border/30 bg-muted/10 p-3">
      <div className="text-xs font-mono text-muted-foreground/60 mb-1">{type}</div>
      {props && typeof props === 'object' && Object.entries(props).map(([key, val]) => (
        <div key={key} className="text-sm">
          <span className="text-muted-foreground">{key}: </span>
          <span>{typeof val === 'string' ? val : JSON.stringify(val)}</span>
        </div>
      ))}
    </div>
  );
}

export function DirectA2UIForm({
  messages,
  surfaceId,
  onAction,
}: {
  messages: A2UIMessage[];
  surfaceId: string;
  onAction?: (action: A2UIAction) => void;
}) {
  const [formData, setFormData] = useState<Record<string, string>>({});
  const [dataModel, setDataModel] = useState<Record<string, unknown>>({});
  const [initialized, setInitialized] = useState(false);

  // Parse v0.9 messages into components + data model — memoized to prevent re-render loops
  const { title, components, rootChildren } = React.useMemo(() => {
    let _title = "Form";
    let _components: Record<string, unknown>[] = [];
    let _rootChildren: string[] = [];

    for (const msg of messages) {
      if ("createSurface" in msg) {
        const cs = msg.createSurface as Record<string, unknown>;
        const theme = cs.theme as Record<string, string> | undefined;
        if (theme?.agentDisplayName) _title = theme.agentDisplayName;
        if (cs.title && typeof cs.title === "string") _title = cs.title;
      }
      if ("updateComponents" in msg) {
        const uc = msg.updateComponents as Record<string, unknown>;
        _components = (uc.components ?? []) as Record<string, unknown>[];
        // A2UI v0.8: every surface MUST have a root component with children IDs.
        const root = _components.find((c) => c.id === "root");
        if (root) {
          _rootChildren = (root.children ?? []) as string[];
        } else {
          // No root: treat the flat list as root.children (top-level render).
          // Each component must have an id — assign one if missing.
          _rootChildren = _components.map((c, i) => (c.id as string) || `c${i}`);
          _components = _components.map((c, i) => ({
            ...c,
            id: (c.id as string) || `c${i}`,
          }));
        }
      }
    }
    return { title: _title, components: _components, rootChildren: _rootChildren };
  }, [messages]);

  // Initialize form data from data model ONCE via useEffect (not during render)
  React.useEffect(() => {
    if (initialized) return;
    for (const msg of messages) {
      if ("updateDataModel" in msg) {
        const udm = msg.updateDataModel as Record<string, unknown>;
        const value = (udm.value ?? {}) as Record<string, unknown>;
        const initial: Record<string, string> = {};
        for (const [k, v] of Object.entries(value)) {
          if (typeof v === "string" && !k.startsWith("_")) {
            initial[k] = v;
          }
        }
        if (Object.keys(initial).length > 0) {
          setFormData(initial);
        }
        setDataModel(value);
        setInitialized(true);
        break;
      }
    }
  }, [messages, initialized]);

  const getComponent = (id: string) => components.find((c) => c.id === id);

  const handleSubmit = () => {
    if (!onAction) return;
    onAction({
      action_name: "submit",
      surface_id: surfaceId,
      source_component_id: "submitBtn",
      timestamp: Date.now(),
      context: { ...formData, ...dataModel },
    });
  };

  const handleChange = (fieldPath: string, value: string) => {
    // fieldPath is like "/form/branchCode" → extract "branchCode"
    const key = fieldPath.split("/").pop() || fieldPath;
    setFormData((prev) => ({ ...prev, [key]: value }));
  };

  if (components.length === 0) {
    // Diagnostic logging — helps trace why a surface arrived but rendered blank.
    // Common causes: agent emitted createSurface only (no updateComponents),
    // updateComponents had no `components` array, or a v0.8/non-standard schema.
    // eslint-disable-next-line no-console
    console.warn("[A2UI] No components rendered. Received messages:", messages);

    // Check if messages contain non-A2UI content (e.g. code_cell from eval)
    const hasCodeCell = messages.some((m: any) => m.type === "code_cell" || m.code);
    if (hasCodeCell) {
      return (
        <div className="flex flex-col items-center justify-center h-32 text-muted-foreground text-sm gap-2">
          <LayoutGrid className="size-5 opacity-50" />
          <span>Form is being prepared by the agent…</span>
          <span className="text-xs opacity-50">The agent sent code instead of form components — it may send the form shortly.</span>
        </div>
      );
    }

    // Show what we DID receive so the user/debugger can see the agent's payload
    // instead of an opaque "Loading…" spinner that never resolves.
    const msgPreview = (() => {
      try {
        return JSON.stringify(messages, null, 2).slice(0, 1500);
      } catch {
        return String(messages);
      }
    })();
    const messageTypes = messages
      .map((m: any) => Object.keys(m).filter((k) => k !== "messageId").join("+"))
      .filter(Boolean);

    return (
      <div className="flex flex-col gap-3 p-4 text-sm">
        <div className="flex items-center gap-2 text-muted-foreground">
          <LayoutGrid className="size-4 opacity-60" />
          <span className="font-medium">Surface rendered but no components found.</span>
        </div>
        <div className="text-xs text-muted-foreground/80">
          Received {messages.length} message{messages.length === 1 ? "" : "s"}
          {messageTypes.length ? ` (${messageTypes.join(", ")})` : ""}.
          Expected an <code className="font-mono bg-muted/40 px-1 rounded">updateComponents</code> entry
          containing a <code className="font-mono bg-muted/40 px-1 rounded">components</code> array.
        </div>
        <details className="text-xs">
          <summary className="cursor-pointer text-muted-foreground/70 hover:text-foreground">
            Show raw payload
          </summary>
          <pre className="mt-2 p-2 bg-muted/40 rounded border border-border/40 max-h-64 overflow-auto whitespace-pre-wrap">
            {msgPreview}
          </pre>
        </details>
      </div>
    );
  }

  // Track how many components were actually rendered
  let renderedCount = 0;

  // ── Recursive component renderer ──────────────────────────────────────
  // Handles the full A2UI v0.9 component tree including containers (Card,
  // Column, Row, List) that reference children by ID. Matches the OpenClaw
  // glassmorphism UX: Card = frosted container, Column = vertical stack, etc.
  const renderNode = (childId: string, depth = 0): React.ReactNode => {
    const comp = getComponent(childId);
    if (!comp) return null;

    const type = (comp.type || comp.component) as string;
    const compProps = (comp.props || comp) as Record<string, unknown>;
    const typeLower = type?.toLowerCase();

    // ── A2UI v0.9 container components (recursive) ───────────────────

    // Card — single-child glassmorphic container (OpenClaw pattern)
    if (type === "Card") {
      renderedCount++;
      const childRef = comp.child as string | undefined;
      const childrenRefs = comp.children as string[] | undefined;
      const cardTitle = comp.title as string | undefined;
      return (
        <div
          key={childId}
          className="rounded-lg border border-border/60 bg-muted p-4 shadow-md mb-3"
        >
          {cardTitle && (
            <h3 className="text-base font-semibold text-foreground/90 mb-3 pb-2 border-b border-border/60">
              {cardTitle}
            </h3>
          )}
          {childRef && renderNode(childRef, depth + 1)}
          {childrenRefs && childrenRefs.map((cid) => renderNode(cid, depth + 1))}
          {/* If card has neither child nor children, render props as fallback */}
          {!childRef && !childrenRefs && (
            <AGFallback type="Card" props={compProps as Record<string, unknown>} />
          )}
        </div>
      );
    }

    // Column — vertical stack with gap (multi-child)
    if (type === "Column") {
      renderedCount++;
      const childrenRefs = (comp.children ?? []) as string[];
      return (
        <div key={childId} className="flex flex-col gap-3">
          {childrenRefs.map((cid) => renderNode(cid, depth + 1))}
        </div>
      );
    }

    // Row — horizontal layout (multi-child)
    if (type === "Row") {
      renderedCount++;
      const childrenRefs = (comp.children ?? []) as string[];
      return (
        <div key={childId} className="flex flex-row gap-3 items-start flex-wrap">
          {childrenRefs.map((cid) => renderNode(cid, depth + 1))}
        </div>
      );
    }

    // List — vertical list with tight spacing
    if (type === "List") {
      renderedCount++;
      const childrenRefs = (comp.children ?? []) as string[];
      return (
        <div key={childId} className="flex flex-col gap-1">
          {childrenRefs.map((cid) => renderNode(cid, depth + 1))}
        </div>
      );
    }

    // Tabs — tabbed container
    if (type === "Tabs") {
      renderedCount++;
      const childrenRefs = (comp.children ?? []) as string[];
      const labels = (comp.labels ?? []) as string[];
      const [activeTab, setActiveTab] = React.useState(0);
      return (
        <div key={childId} className="flex flex-col">
          <div className="flex border-b border-border/60 gap-4 mb-3">
            {labels.map((label, i) => (
              <button
                key={i}
                onClick={() => setActiveTab(i)}
                className={`pb-2 text-sm font-medium transition-colors ${
                  i === activeTab
                    ? "border-b-2 border-primary text-foreground"
                    : "text-muted-foreground hover:text-foreground/70"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          {childrenRefs[activeTab] && renderNode(childrenRefs[activeTab], depth + 1)}
        </div>
      );
    }

    // Divider — horizontal rule
    if (type === "Divider") {
      renderedCount++;
      return <hr key={childId} className="border-t border-border/60 my-3" />;
    }

    // ── A2UI v0.9 leaf components ────────────────────────────────────────

    // Text
    if (type === "Text") {
      renderedCount++;
      const variant = comp.variant as string | undefined;
      const text = comp.text as string;
      if (variant === "h1") return <h1 key={childId} className="text-2xl font-semibold text-foreground tracking-tight">{text}</h1>;
      if (variant === "h2") return <h2 key={childId} className="text-lg font-semibold text-foreground border-b border-border/60 pb-2">{text}</h2>;
      if (variant === "h3") return <h3 key={childId} className="text-base font-semibold text-foreground/90">{text}</h3>;
      if (variant === "h4") return <h4 key={childId} className="text-sm font-medium text-foreground/90">{text}</h4>;
      if (variant === "caption") return <p key={childId} className="text-xs text-muted-foreground">{text}</p>;
      return <p key={childId} className="text-sm text-muted-foreground leading-relaxed">{text}</p>;
    }

    // TextField
    if (type === "TextField") {
      renderedCount++;
      const label = comp.label as string;
      const placeholder = (comp.placeholder as string) || label?.replace(" *", "") || "";
      const required = (comp.required as boolean) || label?.includes("*") || false;
      const valuePath = (comp.value as Record<string, string>)?.path || "";
      const fieldKey = valuePath.split("/").pop() || childId;
      return (
        <div key={childId} className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
            {label}{required && <span className="text-danger ml-0.5">*</span>}
          </label>
          <input
            type="text"
            value={formData[fieldKey] || ""}
            onChange={(e) => handleChange(valuePath, e.target.value)}
            placeholder={placeholder}
            className="w-full px-3 py-2 rounded-lg text-sm
              bg-muted/50 border border-border/70
              text-foreground placeholder:text-muted-foreground/50
              focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none transition-all duration-200
              hover:bg-muted/50 hover:border-border"
          />
        </div>
      );
    }

    // CheckBox
    if (type === "CheckBox") {
      renderedCount++;
      const label = comp.label as string;
      const valuePath = (comp.value as Record<string, string>)?.path || "";
      const fieldKey = valuePath.split("/").pop() || childId;
      return (
        <label key={childId} className="flex items-center gap-2 cursor-pointer group">
          <input
            type="checkbox"
            checked={formData[fieldKey] === "true"}
            onChange={(e) => handleChange(valuePath, e.target.checked ? "true" : "false")}
            className="h-4 w-4 rounded border border-border bg-muted/50
              text-primary focus:ring-2 focus:ring-primary/50"
          />
          <span className="text-sm text-foreground/90 group-hover:text-foreground transition-colors">{label}</span>
        </label>
      );
    }

    // DateTimeInput
    if (type === "DateTimeInput") {
      renderedCount++;
      const label = comp.label as string;
      const valuePath = (comp.value as Record<string, string>)?.path || "";
      const fieldKey = valuePath.split("/").pop() || childId;
      return (
        <div key={childId} className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
            {label}
          </label>
          <input
            type="date"
            value={formData[fieldKey] || ""}
            onChange={(e) => handleChange(valuePath, e.target.value)}
            className="w-full px-3 py-2 rounded-lg text-sm
              bg-muted/50 border border-border/70
              text-foreground focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none transition-all duration-200"
          />
        </div>
      );
    }

    // MultipleChoice / ChoicePicker — Select dropdown
    // ChoicePicker is the v0.9 name, MultipleChoice is the internal name
    if (type === "MultipleChoice" || type === "ChoicePicker") {
      renderedCount++;
      const label = comp.label as string;
      const rawOptions = (comp.options ?? []) as (string | { label: string; id?: string; value?: string })[];
      // Normalize options: may be plain strings or {label, id/value} objects
      const options = rawOptions.map((opt) =>
        typeof opt === "string" ? { label: opt, value: opt } : { label: opt.label || String(opt), value: opt.id || opt.value || opt.label || String(opt) }
      );
      const valuePath = (comp.value as Record<string, string>)?.path || "";
      const fieldKey = valuePath.split("/").pop() || childId;
      return (
        <div key={childId} className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
            {label}
          </label>
          <select
            value={formData[fieldKey] || ""}
            onChange={(e) => handleChange(valuePath, e.target.value)}
            className="w-full px-3 py-2 rounded-lg text-sm
              bg-muted/50 border border-border/70
              text-foreground focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none transition-all duration-200"
          >
            <option value="" className="bg-card">Select...</option>
            {options.map((opt) => (
              <option key={opt.value} value={opt.value} className="bg-card">{opt.label}</option>
            ))}
          </select>
        </div>
      );
    }

    // Slider
    if (type === "Slider") {
      renderedCount++;
      const label = comp.label as string;
      const min = (comp.min as number) ?? 0;
      const max = (comp.max as number) ?? 100;
      const valuePath = (comp.value as Record<string, string>)?.path || "";
      const fieldKey = valuePath.split("/").pop() || childId;
      return (
        <div key={childId} className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
            {label}: {formData[fieldKey] || min}
          </label>
          <input
            type="range"
            min={min}
            max={max}
            value={formData[fieldKey] || String(min)}
            onChange={(e) => handleChange(valuePath, e.target.value)}
            className="w-full"
          />
        </div>
      );
    }

    // Button
    if (type === "Button") {
      renderedCount++;
      const childComp = getComponent(comp.child as string);
      const buttonText = childComp
        ? (childComp.text as string) || (comp.label as string) || "Submit"
        : (comp.label as string) || "Submit";
      const isPrimary = comp.variant === "primary";
      const action = comp.action as string | undefined;
      return (
        <button
          key={childId}
          onClick={() => {
            if (action === "submit" || !action) handleSubmit();
          }}
          className={`w-full py-2.5 px-4 rounded-lg text-sm font-medium transition-all duration-200
            ${isPrimary
              ? "bg-[#004C97] hover:bg-[#003d7a] text-white shadow-lg shadow-[#004C97]/25 hover:shadow-[#004C97]/40"
              : "bg-muted/60 hover:bg-muted/70 text-foreground border border-border/70"
            }`}
        >
          {buttonText}
        </button>
      );
    }

    // OpenClaw alignment: A2UI v0.8 only. 'Card' renders via AGCard (plain container).
    // All rich types (MetricCard, DataTable, StatusIndicator, etc.) fall through to the
    // Tier 3 fallback which shows a warning so the agent learns to stop using them.
    if (typeLower === "card" || typeLower === "section") {
      renderedCount++;
      return <div key={childId} className="mb-3"><AGCard {...compProps} /></div>;
    }
    if (typeLower === "choicepicker" || typeLower === "multiplechoice" || typeLower === "select" || typeLower === "dropdown") {
      // Render as a select/dropdown form field
      const options = compProps.options || compProps.choices || compProps.items || [];
      renderedCount++;
      return (
        <div key={childId} className="mb-3">
          {!!compProps.label && (
            <label className="block text-xs font-medium text-muted-foreground mb-1">
              {compProps.label as string}{!!compProps.required && <span className="text-danger ml-0.5">*</span>}
            </label>
          )}
          <select
            className="w-full bg-muted/50 border border-border/70 rounded px-3 py-2 text-sm focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none"
            value={formData[(compProps.path as string) || (compProps.id as string) || ""] || ""}
            onChange={(e) => {
              const key = (compProps.path as string) || (compProps.id as string) || "";
              if (key) setFormData((prev) => ({ ...prev, [key]: e.target.value }));
            }}
          >
            <option value="">Select {(compProps.label as string) || "..."}</option>
            {Array.isArray(options) && (options as any[]).map((opt: any, oi: number) => (
              <option key={oi} value={typeof opt === "string" ? opt : opt.value || opt.label}>
                {typeof opt === "string" ? opt : opt.label || opt.value || opt.text}
              </option>
            ))}
          </select>
        </div>
      );
    }

    // ── Unknown type (OpenClaw alignment): silent no-render ────────────
    // Non-A2UI-v0.8 types (MetricCard, DataTable, Chart, etc.) render nothing.
    // Matches OpenClaw's @a2ui/lit behaviour where unregistered custom
    // elements produce no DOM output. The agent discovers the gap via the
    // missing visual and the tool description's 18-type enforcement.
    return null;
  };

  const rendered = rootChildren.map((childId) => renderNode(childId));

  // ── If nothing rendered, show diagnostic fallback ─────────────────────
  if (renderedCount === 0) {
    // Collect the component types the LLM emitted so the user can see what
    // was silently skipped (non-A2UI-v0.8 types render as null per OpenClaw).
    const emittedTypes = Array.from(
      new Set(
        Object.values(components)
          .map((c) => {
            const t = (c.type || c.component) as string | undefined;
            return t;
          })
          .filter(Boolean)
      )
    );
    const A2UI_V08 = new Set([
      "Row", "Column", "Card", "Divider", "Tabs", "List", "Modal",
      "Text", "Image", "Icon", "Video", "AudioPlayer",
      "Button", "TextField", "CheckBox", "MultipleChoice", "Slider", "DateTimeInput",
    ]);
    const skippedTypes = emittedTypes.filter((t) => !A2UI_V08.has(t as string));

    return (
      <div className="p-4 text-center text-muted-foreground">
        <p className="text-sm">Surface rendered nothing.</p>
        {skippedTypes.length > 0 && (
          <p className="text-xs mt-2">
            Non-A2UI-v0.8 types skipped:{" "}
            <span className="font-mono text-foreground/70">{skippedTypes.join(", ")}</span>
          </p>
        )}
        <p className="text-xs mt-1 opacity-60">Surface ID: {surfaceId}</p>
        <details className="mt-2 text-left">
          <summary className="cursor-pointer text-xs hover:text-foreground transition-colors">
            Raw surface data
          </summary>
          <pre className="mt-1 text-xs bg-muted/30 p-2 rounded overflow-auto max-h-40">
            {JSON.stringify(components, null, 2)}
          </pre>
        </details>
      </div>
    );
  }

  // max-w-5xl + mx-auto: cap reading width on ultra-wide screens so tables /
  // narrative paragraphs don't stretch the full viewport (1900px+) and become
  // hard to scan. 5xl ≈ 64rem (~1024px) which is comfortable for tabular
  // banking data without feeling cramped.
  return <div className="space-y-4 max-w-5xl mx-auto">{rendered}</div>;
}

// ────────────────────────────────────────────────────────────────────────────
// Inner component: consumes processMessages from useA2UI hook (LEGACY — kept for reference)
// ────────────────────────────────────────────────────────────────────────────
function A2UISurfaceInner({
  messages,
  surfaceId,
  onAction,
}: {
  messages: A2UIMessage[];
  surfaceId: string;
  onAction?: (action: A2UIAction) => void;
}) {
  const { processMessages } = useA2UI();

    // Feed A2UI messages whenever they change — validate, repair, then translate
  useEffect(() => {
    if (messages.length > 0) {
      // Lazy import to avoid circular deps
      import("@/utils/a2ui-validator").then(
        ({ validateA2UIMessages, repairA2UIMessages }) => {
          let finalMessages = messages;

          const { errors, warnings, isValid } = validateA2UIMessages(messages);
          
          if (warnings.length > 0) {
            console.warn("[A2UI Validator] Warnings:", warnings);
          }

          if (!isValid) {
            console.error("[A2UI Validator] Errors:", errors);
            const repaired = repairA2UIMessages(messages, errors);
            
            // Re-validate after repair
            const recheck = validateA2UIMessages(repaired as any[]);
            if (recheck.isValid) {
              console.log("[A2UI Validator] Auto-repair successful!");
              finalMessages = repaired as typeof messages;
            } else {
              console.error("[A2UI Validator] Unrecoverable errors remain:", recheck.errors);
              // Proceed with best-effort
              finalMessages = repaired as typeof messages;
            }
          }

          const translated = translateV09ToV08(finalMessages);
          console.log("[A2UI] Translated v0.9→v0.8:", translated);
          processMessages(translated);
        }
      ).catch((err) => {
        // Fallback: translate without validation if validator fails to load
        console.warn("[A2UI] Validator unavailable, translating directly:", err);
        const translated = translateV09ToV08(messages);
        processMessages(translated);
      });
    }
  }, [messages, processMessages]);


  const handleAction = useCallback(
    (rawAction: XpertA2UIAction) => {
      if (!onAction) return;
      const normalised: A2UIAction = {
        action_name: rawAction.name ?? "submit",
        surface_id: rawAction.surfaceId ?? surfaceId,
        source_component_id: rawAction.sourceComponentId ?? "",
        timestamp: rawAction.timestamp ?? Date.now(),
        context: rawAction.context ?? {},
      };
      onAction(normalised);
    },
    [onAction, surfaceId]
  );

  return (
    <A2UIRenderer
      surfaceId={surfaceId}
      // @ts-ignore — library may accept onAction as prop directly
      onAction={handleAction}
      className="a2ui-banking-surface"
      fallback={
        <div className="flex items-center justify-center h-32 text-muted-foreground text-sm">
          <RefreshCw className="size-4 animate-spin mr-2" />
          Rendering surface…
        </div>
      }
    />
  );
}

// ────────────────────────────────────────────────────────────────────────────
// Public component — glassmorphism styling
// ────────────────────────────────────────────────────────────────────────────
export function A2UISurface({ onAction, onClear }: A2UISurfaceProps) {
  const { state, dispatch } = useAppContext();
  const { a2uiMessages, a2uiSurfaceId } = state as unknown as {
    a2uiMessages: A2UIMessage[];
    a2uiSurfaceId: string;
  };

  const hasSurface = a2uiMessages && a2uiMessages.length > 0;

  const handleClear = () => {
    dispatch({ type: "CLEAR_A2UI_MESSAGES" });
    onClear?.();
  };

  // ── Empty state ──────────────────────────────────────────────────────────
  if (!hasSurface) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-4 text-center p-8">
        <motion.div
          initial={{ scale: 0.8, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          className="p-4 rounded-lg bg-muted/30 border border-border shadow-md"
        >
          <LayoutGrid className="size-10 text-muted-foreground" />
        </motion.div>
        <div>
          <p className="text-sm font-medium text-foreground">No Form Surface</p>
          <p className="text-xs text-muted-foreground mt-1">
            Ask the agent to collect input or display data — it will render an
            interactive form here.
          </p>
        </div>
        <div className="text-xs text-muted-foreground/60 mt-2 space-y-0.5">
          <p>Try: &quot;Show me a form to search for accounts&quot;</p>
          <p>Or: &quot;Display account details as a card&quot;</p>
        </div>
      </div>
    );
  }

  // ── Active surface — glassmorphism container ────────────────────────────
  return (
    <AnimatePresence mode="wait">
      <motion.div
        key={a2uiSurfaceId}
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: -8 }}
        transition={{ duration: 0.25 }}
        className="h-full flex flex-col"
      >
        {/* Surface header — glassmorphism bar */}
        <div className="flex items-center justify-between px-4 py-2 border-b border-border bg-muted/30">
          <div className="flex items-center gap-2">
            <div className="h-2 w-2 rounded-full bg-primary animate-pulse" />
            <span className="text-xs font-medium text-muted-foreground truncate max-w-[200px]">
              {a2uiSurfaceId}
            </span>
            <span className="text-xs text-muted-foreground/50 bg-muted/50 border border-border/50 px-1.5 py-0.5 rounded">
              A2UI v0.9
            </span>
          </div>
          <Button
            variant="ghost"
            size="icon"
            className="h-6 w-6 rounded hover:bg-muted/50 transition-colors"
            onClick={handleClear}
            title="Clear surface"
          >
            <X className="size-3.5" />
          </Button>
        </div>

        {/* A2UI Form — direct rendering with BaNCS theme */}
        <div className="flex-1 overflow-auto p-4 bg-muted/30">
          <DirectA2UIForm
            messages={a2uiMessages}
            surfaceId={a2uiSurfaceId}
            onAction={onAction}
          />
        </div>
      </motion.div>
    </AnimatePresence>
  );
}

export default A2UISurface;
