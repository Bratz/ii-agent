/**
 * Cron tool — ported from OpenClaw.
 *
 * Manages scheduled tasks. Bridges to Python backend which
 * handles the actual scheduling via PgScheduledTask + daemon.
 *
 * Actions: list, add, update, remove, run, status
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, readNumberParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createCronTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "cron",
    label: "Cron",
    description:
      "Manage scheduled tasks. Actions: list (show all tasks), add (create new), " +
      "update (modify existing), remove (delete), run (execute now), status (check state).",
    parameters: Type.Object({
      action: Type.Union(
        [
          Type.Literal("list"),
          Type.Literal("add"),
          Type.Literal("update"),
          Type.Literal("remove"),
          Type.Literal("run"),
          Type.Literal("status"),
        ],
        { description: "The cron action to perform" },
      ),
      taskId: Type.Optional(
        Type.String({ description: "Task ID (for update/remove/run/status)" }),
      ),
      name: Type.Optional(
        Type.String({ description: "Task name (for add)" }),
      ),
      schedule: Type.Optional(
        Type.String({
          description:
            'Schedule expression: cron syntax (e.g. "0 9 * * 1-5"), ' +
            'interval (e.g. "every 30m"), or one-shot (e.g. "at 2025-03-20T14:00:00Z")',
        }),
      ),
      prompt: Type.Optional(
        Type.String({
          description: "The prompt/task the agent should execute when triggered",
        }),
      ),
      enabled: Type.Optional(
        Type.Boolean({ description: "Whether the task is active (default true)" }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const action = readStringParam(params, "action", { required: true });

      return bridge.executeTool("cron", {
        action,
        task_id: readStringParam(params, "taskId"),
        name: readStringParam(params, "name"),
        schedule: readStringParam(params, "schedule"),
        prompt: readStringParam(params, "prompt"),
        enabled: params.enabled,
      });
    },
  };
}
