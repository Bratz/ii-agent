/**
 * APP CONTEXT — A2UI ADDITIONS
 * ─────────────────────────────
 * Add the following diffs to the existing app-context.tsx
 *
 * DIFF 1 — Add A2UIMessage import
 *   Add to existing import from "@/typings/agent":
 *     A2UIMessage, A2UISurfacePayload
 *
 * DIFF 2 — Add a2uiMessages to AppState interface
 *   Inside interface AppState { ... } add:
 *     a2uiMessages: A2UIMessage[];   // Current active A2UI surface messages
 *     a2uiSurfaceId: string;         // Active surface ID
 *
 * DIFF 3 — Add new action types
 *   Inside type AppAction add:
 *     | { type: "SET_A2UI_MESSAGES"; payload: A2UISurfacePayload }
 *     | { type: "CLEAR_A2UI_MESSAGES" }
 *
 * DIFF 4 — Add initial state values
 *   Inside initialState add:
 *     a2uiMessages: [],
 *     a2uiSurfaceId: "",
 *
 * DIFF 5 — Add reducer cases
 *   Inside appReducer switch add:
 *     case "SET_A2UI_MESSAGES":
 *       return {
 *         ...state,
 *         a2uiMessages: action.payload.messages,
 *         a2uiSurfaceId: action.payload.surface_id,
 *       };
 *     case "CLEAR_A2UI_MESSAGES":
 *       return { ...state, a2uiMessages: [], a2uiSurfaceId: "" };
 */

// ── Full replacement snippets for copy-paste ────────────────────────────────

// Import addition (merge into existing import from "@/typings/agent"):
export const TYPINGS_IMPORT_ADDITION = `
import {
  ActionStep,
  AgentEvent,
  AVAILABLE_MODELS,
  Message,
  TAB,
  ToolSettings,
  WebSocketConnectionState,
  A2UIMessage,           // ← NEW
  A2UISurfacePayload,    // ← NEW
} from "@/typings/agent";
`;

// AppState interface addition:
export const APP_STATE_ADDITION = `
  // A2UI v0.9 surface state
  a2uiMessages: A2UIMessage[];
  a2uiSurfaceId: string;
`;

// AppAction addition:
export const APP_ACTION_ADDITION = `
  | { type: "SET_A2UI_MESSAGES"; payload: A2UISurfacePayload }
  | { type: "CLEAR_A2UI_MESSAGES" }
`;

// initialState addition:
export const INITIAL_STATE_ADDITION = `
  a2uiMessages: [],
  a2uiSurfaceId: "",
`;

// Reducer case addition (paste inside the switch):
export const REDUCER_CASE_ADDITION = `
    case "SET_A2UI_MESSAGES":
      return {
        ...state,
        a2uiMessages: action.payload.messages,
        a2uiSurfaceId: action.payload.surface_id,
      };
    case "CLEAR_A2UI_MESSAGES":
      return { ...state, a2uiMessages: [], a2uiSurfaceId: "" };
`;
