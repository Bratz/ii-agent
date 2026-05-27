"use client";

/**
 * A2UISurface
 * â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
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
 * tailwind.config.js â€” add: "./node_modules/@xpert-ai/**\/*.{js,ts,jsx,tsx}"
 */

import { useEffect, useCallback } from "react";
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

// â”€â”€ Types from @xpert-ai/a2ui-react â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
// @ts-ignore â€” suppress if types not yet resolved in your project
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

// â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
// Dark-mode theme for A2UI â€” overrides default gray-on-white to light-on-dark
// for glassmorphism background contrast.
// â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
const darkTheme: Types.Theme = {
  components: {
    AudioPlayer: {},
    Button: {
      "inline-flex": true, "items-center": true, "justify-center": true,
      "whitespace-nowrap": true, "rounded-md": true, "text-base": true,
      "font-medium": true, "transition-colors": true,
      "focus-visible:outline-none": true, "focus-visible:ring-2": true,
      "focus-visible:ring-primary": true, "focus-visible:ring-offset-2": true,
      "disabled:pointer-events-none": true, "disabled:opacity-50": true,
      "bg-primary": true, "text-white": true, "hover:bg-primary": true,
      "h-9": true, "px-4": true, "py-2": true, "gap-2": true,
    },
    Card: {
      "rounded-lg": true, "border": true, "border-white/10": true,
      "bg-white/[0.06]": true, "backdrop-blur-sm": true, "p-4": true,
      "shadow-md": true,
    },
    Column: { "flex": true, "flex-col": true, "gap-2": true },
    CheckBox: {
      container: { "flex": true, "items-center": true, "gap-2": true },
      element: { "h-4": true, "w-4": true, "rounded": true, "border": true, "border-white/20": true },
      label: { "text-base": true, "text-white/90": true },
    },
    DateTimeInput: {
      container: { "flex": true, "flex-col": true, "gap-1.5": true },
      element: {
        "rounded-md": true, "border": true, "border-white/20": true,
        "bg-white/[0.08]": true, "px-3": true, "py-2": true, "text-base": true,
        "text-white": true, "placeholder:text-white/40": true,
      },
      label: { "text-base": true, "font-medium": true, "text-white/80": true },
    },
    Divider: { "border-t": true, "border-white/10": true, "my-2": true },
    Image: {
      all: {}, icon: {}, avatar: { "rounded-full": true },
      smallFeature: {}, mediumFeature: {}, largeFeature: {}, header: {},
    },
    Icon: {
      "flex": true, "items-center": true, "justify-center": true,
      "w-10": true, "h-10": true, "rounded-lg": true,
      "bg-white/[0.08]": true, "shrink-0": true,
      "w-5": true, "h-5": true, "text-white/70": true,
    },
    List: { "flex": true, "flex-col": true, "gap-1": true },
    Modal: {
      backdrop: { "fixed": true, "inset-0": true, "bg-black/60": true, "z-50": true },
      element: {
        "bg-gray-900": true, "border": true, "border-white/10": true,
        "rounded-xl": true, "p-6": true, "shadow-xl": true,
      },
    },
    MultipleChoice: {
      container: { "flex": true, "flex-col": true, "gap-2": true },
      element: {
        "rounded-md": true, "border": true, "border-white/20": true,
        "bg-white/[0.06]": true, "px-3": true, "py-2": true,
        "text-base": true, "text-white/90": true, "cursor-pointer": true,
        "hover:bg-white/[0.12]": true, "transition-colors": true,
      },
      label: { "text-base": true, "font-medium": true, "text-white/80": true },
    },
    Row: { "flex": true, "flex-row": true, "gap-2": true, "items-center": true },
    Slider: {
      container: { "flex": true, "flex-col": true, "gap-1.5": true },
      element: { "w-full": true },
      label: { "text-base": true, "font-medium": true, "text-white/80": true },
    },
    Tabs: {
      container: { "flex": true, "flex-col": true },
      element: { "p-4": true },
      controls: {
        all: { "flex": true, "border-b": true, "border-white/10": true, "gap-4": true, "text-white/70": true },
        selected: { "border-b-2": true, "border-primary": true, "text-white": true },
      },
    },
    Text: {
      all: { "leading-relaxed": true },
      h1: { "text-3xl": true, "font-semibold": true, "tracking-tight": true, "text-white": true },
      h2: { "text-2xl": true, "font-semibold": true, "tracking-tight": true, "text-white": true },
      h3: { "text-xl": true, "font-semibold": true, "tracking-tight": true, "text-white/95": true },
      h4: { "text-lg": true, "font-medium": true, "text-white/90": true },
      h5: { "text-base": true, "font-medium": true, "text-white/80": true },
      caption: { "text-sm": true, "text-white/50": true },
      body: { "text-base": true, "leading-relaxed": true, "text-white/80": true },
    },
    TextField: {
      container: { "flex": true, "flex-col": true, "gap-1.5": true },
      element: {
        "rounded-md": true, "border": true, "border-white/20": true,
        "bg-white/[0.08]": true, "px-3": true, "py-2": true, "text-base": true,
        "text-white": true, "placeholder:text-white/40": true,
        "focus:outline-none": true, "focus:ring-2": true, "focus:ring-primary/50": true,
        "focus:border-primary/50": true,
      },
      label: { "text-base": true, "font-medium": true, "text-white/80": true },
    },
    Video: {},
  },
  elements: {
    a: { "text-primary": true, "underline": true, "hover:text-primary": true },
    audio: {},
    body: { "text-base": true, "text-white/80": true },
    button: { "inline-flex": true, "items-center": true, "justify-center": true },
    h1: { "text-3xl": true, "font-semibold": true, "text-white": true },
    h2: { "text-2xl": true, "font-semibold": true, "text-white": true },
    h3: { "text-xl": true, "font-semibold": true, "text-white/95": true },
    h4: { "text-lg": true, "font-medium": true, "text-white/90": true },
    h5: { "text-base": true, "font-medium": true, "text-white/80": true },
    iframe: {},
    input: { "rounded-md": true, "border": true, "border-white/20": true, "bg-white/[0.08]": true, "px-3": true, "py-2": true, "text-base": true, "text-white": true },
    p: { "text-base": true, "text-white/80": true },
    pre: { "bg-white/[0.06]": true, "rounded-md": true, "p-3": true, "overflow-x-auto": true, "text-sm": true, "text-white/90": true },
    textarea: { "rounded-md": true, "border": true, "border-white/20": true, "bg-white/[0.08]": true, "px-3": true, "py-2": true, "text-base": true, "text-white": true },
    video: {},
  },
  markdown: {
    p: ["text-white/80", "text-base"],
    h1: ["text-3xl", "font-semibold", "text-white"],
    h2: ["text-2xl", "font-semibold", "text-white"],
    h3: ["text-xl", "font-semibold", "text-white/95"],
    h4: ["text-lg", "font-medium", "text-white/90"],
    h5: ["text-base", "font-medium", "text-white/80"],
    ul: ["list-disc", "pl-4", "text-base", "text-white/80"],
    ol: ["list-decimal", "pl-4", "text-base", "text-white/80"],
    li: ["text-base", "text-white/80"],
    a: ["text-primary", "underline"],
    strong: ["font-semibold", "text-white"],
    em: ["italic"],
  },
};

// â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
// v0.9 â†’ v0.8 translation layer
// The LLM produces v0.9 keys (createSurface, updateComponents, updateDataModel)
// but @xpert-ai/a2ui-react uses @a2ui/lit/0.8 internally which expects
// (beginRendering, surfaceUpdate, dataModelUpdate) with different shapes.
//
// Key differences:
//   - Message keys:   createSurface â†’ beginRendering
//                     updateComponents â†’ surfaceUpdate
//                     updateDataModel â†’ dataModelUpdate
//   - Components:     v0.9 flat {id, component:"Text", text:"Hi"}
//                     v0.8 nested {id, component:{Text:{text:{literalString:"Hi"}}}}
//   - String values:  v0.9 plain "Hello"  â†’  v0.8 {literalString:"Hello"}
//   - children:       v0.9 ["id1","id2"]  â†’  v0.8 {explicitList:["id1","id2"]}
//   - child:          stays as plain string (component ID reference)
//   - Data model:     v0.9 {value:{key:val}} â†’ v0.8 {contents:[{key,valueString}]}
// â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

/** Keys whose string values are component ID references, NOT content. */
const COMPONENT_REF_KEYS = new Set(["child"]);

/**
 * Convert a v0.9 flat component property value to v0.8 format.
 * - plain strings â†’ {literalString: val} (unless it's a component ref key)
 * - plain numbers â†’ {literalNumber: val}
 * - plain booleans â†’ {literalBoolean: val}
 * - arrays (children) â†’ {explicitList: val}
 * - objects (path bindings, action) â†’ pass through as-is
 */
function convertPropertyValue(key: string, val: unknown): unknown {
  if (val === null || val === undefined) return val;

  // child is a component ID reference â€” keep as plain string
  if (COMPONENT_REF_KEYS.has(key) && typeof val === "string") return val;

  // children array â†’ explicitList wrapper
  if (key === "children" && Array.isArray(val)) {
    return { explicitList: val };
  }

  // Plain string content â†’ literalString wrapper
  if (typeof val === "string") return { literalString: val };

  // Plain number â†’ literalNumber wrapper
  if (typeof val === "number") return { literalNumber: val };

  // Plain boolean â†’ literalBoolean wrapper
  if (typeof val === "boolean") return { literalBoolean: val };

  // Arrays (e.g. options) â†’ recurse each element
  if (Array.isArray(val)) {
    return val.map((item, i) =>
      typeof item === "object" && item !== null
        ? convertPropertiesObject(item as Record<string, unknown>)
        : convertPropertyValue(String(i), item)
    );
  }

  // Objects â€” special handling for known v0.9â†’v0.8 differences
  if (typeof val === "object") {
    const obj = val as Record<string, unknown>;

    // v0.9 action: {call:"submit"} â†’ v0.8 action: {name:"submit"}
    if (key === "action" && "call" in obj) {
      const { call: actionName, ...rest } = obj;
      return { name: actionName, ...rest };
    }

    // Path bindings {path:"/form/x"} â€” pass through as-is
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
  return messages.map((msg) => {
    // v0.9 createSurface â†’ v0.8 beginRendering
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

    // v0.9 updateComponents â†’ v0.8 surfaceUpdate
    // v0.9 flat:   {id:"t1", component:"Text", text:"Hello", variant:"h2"}
    // v0.8 nested:  {id:"t1", component:{Text:{text:{literalString:"Hello"}}}}
    if ("updateComponents" in msg) {
      const uc = msg.updateComponents as Record<string, unknown>;
      const flatComponents = (uc.components ?? []) as Record<string, unknown>[];
      const nestedComponents = flatComponents.map((comp) => {
        const { id, component: componentType, ...properties } = comp;
        const typeName = componentType as string;

        // v0.9 Button variant:"primary" â†’ v0.8 primary:true
        if (typeName === "Button" && properties.variant === "primary") {
          delete properties.variant;
          properties.primary = true;
        }

        // v0.9 ChoicePicker â†’ v0.8 MultipleChoice (component rename)
        const v08Type = typeName === "ChoicePicker" ? "MultipleChoice" : typeName;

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

    // v0.9 updateDataModel â†’ v0.8 dataModelUpdate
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

    // v0.9 deleteSurface â†’ v0.8 deleteSurface (same key)
    if ("deleteSurface" in msg) {
      return msg;
    }

    // Pass through unknown messages as-is (may already be v0.8)
    return msg;
  });
}

// â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
// Inner component: consumes processMessages from useA2UI hook
// â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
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

    // Feed A2UI messages whenever they change â€” validate, repair, then translate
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
          console.log("[A2UI] Translated v0.9â†’v0.8:", translated);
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
      // @ts-ignore â€” library may accept onAction as prop directly
      onAction={handleAction}
      className="a2ui-banking-surface"
      fallback={
        <div className="flex items-center justify-center h-32 text-muted-foreground text-sm">
          <RefreshCw className="h-4 w-4 animate-spin mr-2" />
          Rendering surfaceâ€¦
        </div>
      }
    />
  );
}

// â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
// Public component â€” glassmorphism styling
// â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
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

  // â”€â”€ Empty state â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
  if (!hasSurface) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-4 text-center p-8">
        <motion.div
          initial={{ scale: 0.8, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          className="p-4 rounded-2xl backdrop-blur-xl bg-white/[0.04] border border-white/[0.08] shadow-[0_8px_32px_rgba(0,0,0,0.12)]"
        >
          <LayoutGrid className="h-10 w-10 text-muted-foreground" />
        </motion.div>
        <div>
          <p className="text-sm font-medium text-foreground">No Form Surface</p>
          <p className="text-xs text-muted-foreground mt-1">
            Ask the agent to collect input or display data â€” it will render an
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

  // â”€â”€ Active surface â€” glassmorphism container â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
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
        {/* Surface header â€” glassmorphism bar */}
        <div className="flex items-center justify-between px-4 py-2 border-b border-white/[0.08] backdrop-blur-xl bg-white/[0.03] shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
          <div className="flex items-center gap-2">
            <div className="h-2 w-2 rounded-full bg-primary animate-pulse shadow-[0_0_6px_rgba(96,165,250,0.5)]" />
            <span className="text-xs font-medium text-muted-foreground truncate max-w-[200px]">
              {a2uiSurfaceId}
            </span>
            <span className="text-[10px] text-muted-foreground/50 backdrop-blur-sm bg-white/[0.06] border border-white/[0.08] px-1.5 py-0.5 rounded">
              A2UI v0.9
            </span>
          </div>
          <Button
            variant="ghost"
            size="icon"
            className="h-6 w-6 rounded-md hover:bg-white/[0.08] transition-colors"
            onClick={handleClear}
            title="Clear surface"
          >
            <X className="h-3.5 w-3.5" />
          </Button>
        </div>

        {/* A2UI Renderer â€” glassmorphism content area */}
        <div className="flex-1 overflow-auto p-4 backdrop-blur-md bg-white/[0.02]">
          <ThemeProvider theme={darkTheme}>
            <A2UIProvider
              // @ts-ignore â€” onAction may be a top-level prop depending on version
              onAction={(rawAction: XpertA2UIAction) => {
                if (!onAction) return;
                onAction({
                  action_name: rawAction.name ?? "submit",
                  surface_id: rawAction.surfaceId ?? a2uiSurfaceId,
                  source_component_id: rawAction.sourceComponentId ?? "",
                  timestamp: rawAction.timestamp ?? Date.now(),
                  context: rawAction.context ?? {},
                });
              }}
            >
              <A2UISurfaceInner
                messages={a2uiMessages}
                surfaceId={a2uiSurfaceId}
                onAction={onAction}
              />
            </A2UIProvider>
          </ThemeProvider>
        </div>
      </motion.div>
    </AnimatePresence>
  );
}

export default A2UISurface;
