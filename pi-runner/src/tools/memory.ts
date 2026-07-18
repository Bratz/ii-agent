/**
 * Memory tools — memory_search and memory_get.
 * Ported from OpenClaw's src/agents/tools/memory-tool.ts
 *
 * These bridge to the Python backend's memory system for DB-backed
 * semantic search and file-based memory retrieval.
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, readNumberParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createMemorySearchTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "memory_search",
    label: "Memory Search",
    description:
      "Search your persistent memory for prior work, decisions, preferences, " +
      "people, dates, or TODOs. Use natural language queries. Always search " +
      "memory before answering from recall.",
    parameters: Type.Object({
      query: Type.String({
        description: "Natural language search query",
      }),
      maxResults: Type.Optional(
        Type.Number({
          description: "Maximum results to return (default 5)",
          minimum: 1,
          maximum: 20,
        }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const query = readStringParam(params, "query", { required: true });
      const maxResults = readNumberParam(params, "maxResults", { integer: true }) ?? 5;

      return bridge.executeTool("memory_search", { query, max_results: maxResults });
    },
  };
}

export function createMemoryGetTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "memory_get",
    label: "Memory Get",
    description:
      "Retrieve a specific memory file or snippet by path. " +
      "Use after memory_search to read full content of a matched file.",
    parameters: Type.Object({
      path: Type.String({
        description: "Relative path to the memory file (e.g. 'memory/2025-03-15.md')",
      }),
      from: Type.Optional(
        Type.Number({ description: "Start line (1-indexed)" }),
      ),
      lines: Type.Optional(
        Type.Number({ description: "Number of lines to read" }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const path = readStringParam(params, "path", { required: true });
      const from = readNumberParam(params, "from", { integer: true });
      const lines = readNumberParam(params, "lines", { integer: true });

      return bridge.executeTool("memory_get", { path, from, lines });
    },
  };
}
