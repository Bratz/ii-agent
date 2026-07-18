/**
 * use-app-events.tsx — A2UI handler addition
 *
 * Inside the handleEvent function's switch (data.type) block,
 * ADD the following case BEFORE the `default:` case:
 */

// ────────────────────────────────────────────────────────────────────────────
// PASTE THIS BLOCK inside handleEvent's switch statement, just before default:
// ────────────────────────────────────────────────────────────────────────────
/*
      case AgentEvent.A2UI_SURFACE: {
        // data.content is an A2UISurfacePayload:
        // { messages: A2UIMessage[], surface_id: string, summary?: string }
        const a2uiPayload = data.content as {
          messages: unknown[];
          surface_id: string;
          summary?: string;
        };

        if (a2uiPayload.messages && a2uiPayload.messages.length > 0) {
          dispatch({
            type: "SET_A2UI_MESSAGES",
            payload: {
              messages: a2uiPayload.messages as import("@/typings/agent").A2UIMessage[],
              surface_id: a2uiPayload.surface_id || "bancs-surface",
              summary: a2uiPayload.summary,
            },
          });
          // Switch the right panel to the FORM tab
          dispatch({ type: "SET_ACTIVE_TAB", payload: TAB.FORM });
        }
        break;
      }
*/
// ────────────────────────────────────────────────────────────────────────────
// END PASTE
// ────────────────────────────────────────────────────────────────────────────

// Also add TAB.FORM to the handleClickAction switch (at the very end of the switch):
/*
        case TOOL.RETURN_A2UI_TO_USER:
          dispatch({ type: "SET_ACTIVE_TAB", payload: TAB.FORM });
          break;
*/
