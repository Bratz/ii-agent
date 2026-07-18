/**
 * Banking MCP tools — bridges to Python backend's MCP banking server.
 *
 * Three tools matching the existing Python-side banking MCP tools:
 *   list_banking_apis  — discover available API endpoints
 *   get_api_structure  — get request/response schema for an API
 *   invoke_banking_api — call a banking API with parameters
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createListBankingApisTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "list_banking_apis",
    label: "List Banking APIs",
    description:
      "Discover available TCS BaNCS banking API endpoints. Returns a list " +
      "of API names with descriptions. Use this first to find what APIs exist.",
    parameters: Type.Object({
      category: Type.Optional(
        Type.String({
          description: "Filter by category (e.g. 'loans', 'accounts', 'transactions')",
        }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      return bridge.executeTool("list_banking_apis", params as Record<string, unknown>);
    },
  };
}

export function createGetApiStructureTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "get_api_structure",
    label: "Get API Structure",
    description:
      "Get the request/response schema for a specific banking API endpoint. " +
      "Returns field names, types, required fields, and example values.",
    parameters: Type.Object({
      apiName: Type.String({
        description: "The API name (from list_banking_apis results)",
      }),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      return bridge.executeTool("get_api_structure", params as Record<string, unknown>);
    },
  };
}

export function createInvokeBankingApiTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "invoke_banking_api",
    label: "Invoke Banking API",
    description:
      "Call a TCS BaNCS banking API with parameters. Required headers " +
      "(userId, entity, languageCode) are auto-injected. " +
      "NEVER fabricate data — always call this tool to get real results.",
    parameters: Type.Object({
      apiName: Type.String({
        description: "The API endpoint name",
      }),
      parameters: Type.Optional(
        Type.Object({}, {
          description: "API request parameters as key-value pairs",
          additionalProperties: true,
        }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      return bridge.executeTool("invoke_banking_api", params as Record<string, unknown>);
    },
  };
}
