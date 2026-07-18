/**
 * Sessions History — retrieve another agent session's transcript.
 *
 * OpenClaw equivalent: sessions_history tool — lets one agent review
 * what another agent session has been discussing before coordinating.
 *
 * Parameters:
 *   target_session_id — UUID of the target session (or use agent_name)
 *   agent_name        — fuzzy match by agent name
 *   limit             — max messages to return (default 20, max 100)
 *   include_tools     — include tool call/result messages (default false)
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, readNumberParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createSessionsHistoryTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "sessions_history",
    label: "View Agent History",
    description:
      "Retrieve the conversation transcript of another active agent session. " +
      "Review what another agent has been discussing before coordinating with it. " +
      "Target by session_id (UUID) or agent_name.",
    parameters: Type.Object({
      target_session_id: Type.Optional(
        Type.String({ description: "Target session UUID" }),
      ),
      agent_name: Type.Optional(
        Type.String({ description: "Target agent name (fuzzy match)" }),
      ),
      limit: Type.Optional(
        Type.Number({ description: "Max messages to return (default 20, max 100)" }),
      ),
      include_tools: Type.Optional(
        Type.Boolean({ description: "Include tool call/result messages (default false)" }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      return bridge.executeTool("sessions_history", {
        target_session_id: readStringParam(params, "target_session_id"),
        agent_name: readStringParam(params, "agent_name"),
        limit: readNumberParam(params, "limit"),
        include_tools:
          params && typeof params === "object"
            ? (params as Record<string, unknown>).include_tools
            : undefined,
      });
    },
  };
}
