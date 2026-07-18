/**
 * Message tool — ported from OpenClaw.
 *
 * Sends messages to the user via the frontend WebSocket.
 * In OpenClaw this supports multiple channels (Discord, Slack, etc.).
 * In ii-agent this routes through the Python backend to the WebSocket.
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createMessageTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "message",
    label: "Message",
    description:
      "Send a message to the user. Use this to communicate status updates, " +
      "ask questions, or deliver results outside the normal conversation flow.",
    parameters: Type.Object({
      content: Type.String({
        description: "The message text (supports markdown)",
      }),
      channel: Type.Optional(
        Type.String({
          description: "Target channel (default: current session)",
        }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const content = readStringParam(params, "content", { required: true });
      const channel = readStringParam(params, "channel");

      return bridge.sendMessage(content, { channel });
    },
  };
}
