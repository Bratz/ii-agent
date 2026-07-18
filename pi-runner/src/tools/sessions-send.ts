/**
 * Sessions Send — Inter-agent direct messaging.
 *
 * OpenClaw equivalent: sessions_send tool — lets one agent send a message
 * to another active agent session and optionally receive a reply.
 *
 * This is the "agents talking to each other" pattern from:
 * https://medium.com/@chen.yang_50796/teaching-ai-agents-to-talk-to-each-other
 *
 * Two actions:
 *   list  — Discover active agent sessions to message
 *   send  — Deliver a message to a target agent session
 *
 * The target agent receives the message as an injected notification
 * on its next turn and can respond.
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, readNumberParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createSessionsSendTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "sessions_send",
    label: "Send Message to Agent",
    description:
      "Send a message to another active agent session and optionally wait for a reply. " +
      "Use action='list' to discover active sessions, then action='send' to message one. " +
      "You can target by session_id (UUID) or by agent_name. " +
      "IMPORTANT: Set timeout_seconds (e.g. 30-60) to wait for the target's reply " +
      "instead of fire-and-forget. This returns the target agent's actual response. " +
      "Use this for: asking another agent for data, coordinating multi-agent workflows, " +
      "reporting results to a supervisor, or broadcasting updates.",
    parameters: Type.Object({
      action: Type.Union(
        [Type.Literal("list"), Type.Literal("send")],
        { description: "list: show active sessions; send: deliver a message" },
      ),
      target_session_id: Type.Optional(
        Type.String({
          description: "Target session UUID (required for send, unless agent_name is used)",
        }),
      ),
      agent_name: Type.Optional(
        Type.String({
          description:
            "Target agent name (e.g. 'Health Monitor', 'Banking Agent'). " +
            "Use instead of target_session_id for convenience. " +
            "The system will resolve the name to the active session.",
        }),
      ),
      message: Type.Optional(
        Type.String({
          description: "The message to send (required for send)",
        }),
      ),
      sender_label: Type.Optional(
        Type.String({
          description: "Optional label identifying you as the sender",
        }),
      ),
      timeout_seconds: Type.Optional(
        Type.Number({
          description:
            "How long to wait for the target agent's reply (seconds). " +
            "Set to 30-60 to get a synchronous response back from the target. " +
            "0 = fire-and-forget (no reply captured). Max 120. " +
            "RECOMMENDED: Always set this when you need the target's answer.",
        }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const action = readStringParam(params, "action", { required: true });

      return bridge.executeTool("sessions_send", {
        action,
        target_session_id: readStringParam(params, "target_session_id"),
        agent_name: readStringParam(params, "agent_name"),
        message: readStringParam(params, "message"),
        sender_label: readStringParam(params, "sender_label"),
        timeout_seconds: readNumberParam(params, "timeout_seconds"),
      });
    },
  };
}
