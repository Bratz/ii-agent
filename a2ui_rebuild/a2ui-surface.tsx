"use client";

/**
 * A2UISurface
 * ───────────
 * Renders an A2UI v0.9 surface in the FORM tab using @xpert-ai/a2ui-react.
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

import { useEffect, useCallback } from "react";
import {
  A2UIProvider,
  A2UIRenderer,
  useA2UI,
  ThemeProvider,
} from "@xpert-ai/a2ui-react";
import { motion, AnimatePresence } from "framer-motion";
import { LayoutGrid, RefreshCw, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAppContext } from "@/context/app-context";
import type { A2UIMessage, A2UIAction } from "@/typings/agent";

// ── Types from @xpert-ai/a2ui-react ─────────────────────────────────────────
// The library re-exports these — adjust import path if the package changes.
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
// Inner component: consumes processMessages from useA2UI hook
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

  // Feed A2UI messages whenever they change
  useEffect(() => {
    if (messages.length > 0) {
      processMessages(messages as object[]);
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
          <RefreshCw className="h-4 w-4 animate-spin mr-2" />
          Rendering surface…
        </div>
      }
    />
  );
}

// ────────────────────────────────────────────────────────────────────────────
// Public component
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
          className="p-4 rounded-2xl bg-muted/30 border border-white/[0.06]"
        >
          <LayoutGrid className="h-10 w-10 text-muted-foreground" />
        </motion.div>
        <div>
          <p className="text-sm font-medium text-foreground">No Form Surface</p>
          <p className="text-xs text-muted-foreground mt-1">
            Ask the agent to collect input or display data — it will render an
            interactive form here.
          </p>
        </div>
        <div className="text-xs text-muted-foreground/60 mt-2 space-y-0.5">
          <p>Try: "Show me a form to search for accounts"</p>
          <p>Or: "Display account details as a card"</p>
        </div>
      </div>
    );
  }

  // ── Active surface ───────────────────────────────────────────────────────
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
        {/* Surface header */}
        <div className="flex items-center justify-between px-4 py-2 border-b border-white/[0.06] bg-white/[0.02]">
          <div className="flex items-center gap-2">
            <div className="h-2 w-2 rounded-full bg-blue-400 animate-pulse" />
            <span className="text-xs font-medium text-muted-foreground truncate max-w-[200px]">
              {a2uiSurfaceId}
            </span>
            <span className="text-[10px] text-muted-foreground/50 bg-muted/40 px-1.5 py-0.5 rounded">
              A2UI v0.9
            </span>
          </div>
          <Button
            variant="ghost"
            size="icon"
            className="h-6 w-6 rounded-md hover:bg-muted/50"
            onClick={handleClear}
            title="Clear surface"
          >
            <X className="h-3.5 w-3.5" />
          </Button>
        </div>

        {/* A2UI Renderer */}
        <div className="flex-1 overflow-auto p-4">
          <ThemeProvider
            theme={{
              // Map to TCS BaNCS brand colours via CSS variable overrides
              "--a2ui-primary": "#004C97",
              "--a2ui-primary-foreground": "#ffffff",
              "--a2ui-background": "transparent",
              "--a2ui-border": "rgba(255,255,255,0.08)",
              "--a2ui-radius": "0.75rem",
              "--a2ui-font-size-base": "0.875rem",
            }}
          >
            <A2UIProvider
              // @ts-ignore — onAction may be a top-level prop depending on version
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
