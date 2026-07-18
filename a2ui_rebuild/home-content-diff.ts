/**
 * home-content.tsx — A2UI FORM tab additions
 *
 * CHANGE 1 — Import A2UISurface
 * ─────────────────────────────
 * Add to the import section at the top:
 *   import { A2UISurface } from "@/components/a2ui-surface";
 *   import type { A2UIAction } from "@/typings/agent";
 *
 *
 * CHANGE 2 — Add handleA2UIAction
 * ─────────────────────────────────
 * Inside the HomeContent function body, alongside handleQuestionSubmit etc:
 *
 *   const handleA2UIAction = useCallback((action: A2UIAction) => {
 *     if (!socket || socket.readyState !== WebSocket.OPEN) {
 *       toast.error("WebSocket not connected.");
 *       return;
 *     }
 *     sendMessage({
 *       type: "a2ui_action",
 *       content: {
 *         action_name:          action.action_name,
 *         surface_id:           action.surface_id,
 *         source_component_id:  action.source_component_id,
 *         timestamp:            action.timestamp,
 *         context:              action.context,
 *       },
 *     });
 *   }, [socket, sendMessage]);
 *
 *
 * CHANGE 3 — Add FORM to the tab definitions array
 * ──────────────────────────────────────────────────
 * Find the tabs array inside the right panel header:
 *   [
 *     { tab: TAB.BROWSER, icon: Globe,        label: "Browser" },
 *     { tab: TAB.CODE,    icon: Code,         label: "Code" },
 *     { tab: TAB.TERMINAL, icon: TerminalIcon, label: "Terminal" },
 *     { tab: TAB.PDF,     icon: FileText,     label: "PDF", badge: !!state.pdfUrl },
 *   ]
 *
 * ADD after TAB.PDF:
 *     { tab: TAB.FORM, icon: LayoutGrid, label: "Form",
 *       badge: !!(state as any).a2uiMessages?.length },
 *
 * Also add LayoutGrid to the lucide-react import at the top:
 *   import { ..., LayoutGrid } from "lucide-react";
 *
 *
 * CHANGE 4 — Render A2UISurface in the FORM tab content area
 * ────────────────────────────────────────────────────────────
 * After the existing TAB.PDF AnimatePresence block, add:
 *
 *   {state.activeTab === TAB.FORM && (
 *     <motion.div
 *       key="form"
 *       initial={{ opacity: 0 }}
 *       animate={{ opacity: 1 }}
 *       exit={{ opacity: 0 }}
 *       className="h-full"
 *     >
 *       <A2UISurface
 *         onAction={handleA2UIAction}
 *         onClear={() => dispatch({ type: "SET_ACTIVE_TAB", payload: TAB.BROWSER })}
 *       />
 *     </motion.div>
 *   )}
 *
 *
 * CHANGE 5 — Auto-show right panel when A2UI surface arrives
 * ───────────────────────────────────────────────────────────
 * After the existing useEffect for pdfUrl, add:
 *
 *   const a2uiMessages = (state as any).a2uiMessages as unknown[];
 *   useEffect(() => {
 *     if (a2uiMessages?.length > 0) {
 *       setShowRightPanel(true);
 *     }
 *   }, [a2uiMessages?.length]);
 */

// ── Exported complete replacement snippets ───────────────────────────────────

export const HANDLE_A2UI_ACTION = `
  const handleA2UIAction = useCallback((action: import("@/typings/agent").A2UIAction) => {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      toast.error("WebSocket not connected.");
      return;
    }
    sendMessage({
      type: "a2ui_action",
      content: {
        action_name:         action.action_name,
        surface_id:          action.surface_id,
        source_component_id: action.source_component_id,
        timestamp:           action.timestamp,
        context:             action.context,
      },
    });
  }, [socket, sendMessage]);
`;

export const FORM_TAB_ENTRY = `
  { tab: TAB.FORM, icon: LayoutGrid, label: "Form",
    badge: !!((state as any).a2uiMessages?.length) },
`;

export const FORM_TAB_CONTENT = `
  {state.activeTab === TAB.FORM && (
    <motion.div
      key="form"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className="h-full"
    >
      <A2UISurface
        onAction={handleA2UIAction}
        onClear={() => dispatch({ type: "SET_ACTIVE_TAB", payload: TAB.BROWSER })}
      />
    </motion.div>
  )}
`;

export const A2UI_AUTO_SHOW_EFFECT = `
  const a2uiMessages = (state as any).a2uiMessages as unknown[];
  useEffect(() => {
    if (a2uiMessages?.length > 0) {
      setShowRightPanel(true);
    }
  }, [a2uiMessages?.length]);
`;
