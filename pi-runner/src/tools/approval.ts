/**
 * request_approval tool — Asks the user for approval before performing an action.
 *
 * Shows a UI popup/card with title and description. The user clicks
 * Approve or Reject. Returns the decision to the agent.
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, textResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createRequestApprovalTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "request_approval",
    label: "Request Approval",
    description:
      "Ask the user for approval before performing a sensitive action " +
      "(e.g., sending an email, deleting data, restarting a service). " +
      "Shows a confirmation dialog with the action details. " +
      "Returns 'approved' or 'rejected'.",
    parameters: Type.Object({
      title: Type.String({
        description: "Short title for the approval request (e.g., 'Send Email')",
      }),
      description: Type.String({
        description: "Details of the action to be approved (e.g., recipient, subject, content preview)",
      }),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const title = readStringParam(params, "title", { required: true });
      const description = readStringParam(params, "description", { required: true });

      try {
        const result = await bridge.executeTool("request_approval", {
          title,
          description,
        });
        // bridge.executeTool wraps the Python response via jsonResult(payload),
        // so result = {content: [{type:'text', text: JSON.stringify(payload)}], details: payload}.
        // The Python bridge handler returns {"output": "Approved: ..."} as `payload`,
        // which lands in result.details.output (NOT result.output).
        const details = (result as { details?: Record<string, unknown> }).details;
        if (details && typeof details === "object" && "output" in details) {
          return textResult(String(details.output));
        }
        if (result && typeof result === "object" && "output" in result) {
          return textResult(String((result as Record<string, unknown>).output));
        }
        return textResult(String(result));
      } catch (err) {
        return errorResult(
          "request_approval",
          `Approval request failed: ${err instanceof Error ? err.message : String(err)}`,
        );
      }
    },
  };
}
