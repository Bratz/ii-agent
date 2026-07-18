/**
 * Sub-agent tools — bridges to Python backend's SpawnSubagentTool + ManageSubagentsTool.
 *
 * Implements OpenClaw's inter-agent communication pattern:
 *   1. Parent agent spawns a child agent with a task (async, returns immediately)
 *   2. Child runs in background with own context but shared workspace + tools
 *   3. On completion, result is injected into parent's conversation as a synthetic message
 *   4. Parent can list, inspect, and cancel spawned children
 *
 * The Python backend handles the actual agent lifecycle:
 *   - SubagentRegistry (thread-safe singleton) tracks all runs
 *   - SpawnSubagentTool creates child AnthropicFC agents in daemon threads
 *   - Completion queue delivers results back to parent's turn loop
 *
 * Depth limit: 8 levels of nesting
 * Concurrency: max 5 children per parent
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, readNumberParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createSpawnSubagentTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "spawn_subagent",
    label: "Spawn Sub-Agent",
    description:
      "Spawn an asynchronous sub-agent to handle a task in the background. " +
      "The sub-agent runs independently with its own context but shares your workspace. " +
      "Returns immediately with a run_id. Use manage_subagents to check status/results. " +
      "Use this for: parallel research, long-running tasks, delegating specialized work, " +
      "or breaking complex tasks into concurrent sub-tasks. " +
      "Max depth: 8 levels, max concurrent: 5 children.",
    parameters: Type.Object({
      task: Type.String({
        description:
          "Clear, specific instructions for the sub-agent. " +
          "Include all context it needs — it cannot see your conversation history. " +
          "Be explicit about the expected output format.",
      }),
      label: Type.Optional(
        Type.String({
          description:
            'Short label for tracking (e.g. "research-competitor-analysis"). ' +
            "Used in status displays and logs.",
        }),
      ),
      max_turns: Type.Optional(
        Type.Number({
          description: "Maximum turns the sub-agent can take (default 10, max 25)",
        }),
      ),
      run_timeout_seconds: Type.Optional(
        Type.Number({
          description: "Maximum run time in seconds before auto-abort (default: 300, max: 3600). 0 = no timeout.",
        }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const task = readStringParam(params, "task", { required: true });
      if (!task) {
        return errorResult("spawn_subagent", "Task is required");
      }

      return bridge.executeTool("spawn_subagent", {
        task,
        label: readStringParam(params, "label"),
        max_turns: readNumberParam(params, "max_turns"),
        run_timeout_seconds: readNumberParam(params, "run_timeout_seconds"),
      });
    },
  };
}

export function createManageSubagentsTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "manage_subagents",
    label: "Manage Sub-Agents",
    description:
      "List, inspect, or cancel spawned sub-agents. " +
      "Actions: list (show all children with status), " +
      "get_result (fetch completed sub-agent's output), " +
      "cancel (stop a running sub-agent).",
    parameters: Type.Object({
      action: Type.Union(
        [
          Type.Literal("list"),
          Type.Literal("get_result"),
          Type.Literal("cancel"),
        ],
        {
          description:
            "list: show all sub-agents and their status; " +
            "get_result: fetch output from a completed sub-agent; " +
            "cancel: stop a running sub-agent",
        },
      ),
      run_id: Type.Optional(
        Type.String({
          description: "Sub-agent run ID (required for get_result and cancel)",
        }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const action = readStringParam(params, "action", { required: true });

      return bridge.executeTool("manage_subagents", {
        action,
        run_id: readStringParam(params, "run_id"),
      });
    },
  };
}
