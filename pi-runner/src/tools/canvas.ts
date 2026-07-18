/**
 * Canvas tool — ported from OpenClaw + extended for A2UI.
 *
 * Actions:
 *   create   — Create a new A2UI surface with components
 *   update   — Update components on an existing surface
 *   eval     — Execute JavaScript in the frontend canvas
 *   snapshot — Capture the current rendered state
 *   delete   — Remove a surface
 *
 * Creates A2UI v0.9 messages and pushes them to the frontend
 * via the Python backend bridge.
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createCanvasTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "canvas",
    label: "Canvas",
    description:
      "Create and manage interactive dashboards, data tables, forms, and " +
      "visualizations using A2UI surfaces. Supports rich components: " +
      "DataTable, Chart, MetricCard, Timeline, KanbanBoard, ProgressBar, " +
      "CodeBlock, Badge, StatusIndicator, Accordion, AlertBanner, Markdown. " +
      "Actions: create, update, eval, snapshot, delete.",
    parameters: Type.Object({
      action: Type.Union(
        [
          Type.Literal("create"),
          Type.Literal("update"),
          Type.Literal("eval"),
          Type.Literal("snapshot"),
          Type.Literal("delete"),
        ],
        { description: "The canvas action to perform" },
      ),
      surfaceId: Type.Optional(
        Type.String({ description: "Unique surface identifier (auto-generated if omitted)" }),
      ),
      title: Type.Optional(
        Type.String({ description: "Surface title (for create)" }),
      ),
      components: Type.Optional(
        Type.Array(Type.Any(), {
          description: "A2UI component definitions (for create/update)",
        }),
      ),
      dataModel: Type.Optional(
        Type.Record(Type.String(), Type.Any(), {
          description: "Data model for data binding (for create/update)",
        }),
      ),
      a2uiMessages: Type.Optional(
        Type.Array(Type.Any(), {
          description: "Raw A2UI v0.9 messages (advanced — bypasses component helpers)",
        }),
      ),
      code: Type.Optional(
        Type.String({ description: "JavaScript code to execute (for eval action)" }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const action = readStringParam(params, "action", { required: true });
      const surfaceId =
        readStringParam(params, "surfaceId") ??
        `surface-${Date.now().toString(36)}`;

      switch (action) {
        case "create":
          return handleCreate(bridge, surfaceId, params);
        case "update":
          return handleUpdate(bridge, surfaceId, params);
        case "eval":
          return handleEval(bridge, surfaceId, params);
        case "snapshot":
          return handleSnapshot(bridge, surfaceId);
        case "delete":
          return handleDelete(bridge, surfaceId);
        default:
          return errorResult("canvas", `Unknown action: ${action}`);
      }
    },
  };
}

async function handleCreate(
  bridge: ToolBridge,
  surfaceId: string,
  params: Record<string, unknown>,
): Promise<AgentToolResult> {
  // If raw a2uiMessages provided, use them directly
  const rawMessages = params.a2uiMessages;
  if (Array.isArray(rawMessages) && rawMessages.length > 0) {
    return bridge.pushA2UI(surfaceId, rawMessages);
  }

  // Build A2UI v0.9 messages from components
  const components = params.components;
  const dataModel = params.dataModel;
  const title = readStringParam(params, "title") ?? "Dashboard";

  if (!Array.isArray(components) || components.length === 0) {
    return errorResult("canvas", "create requires components[] or a2uiMessages[]");
  }

  const messages: Record<string, unknown>[] = [
    {
      createSurface: {
        surfaceId,
        catalogId: "https://a2ui.org/specification/v0_9/basic_catalog.json",
        title,
      },
    },
    {
      updateComponents: {
        surfaceId,
        components,
      },
    },
  ];

  if (dataModel && typeof dataModel === "object") {
    messages.push({
      updateDataModel: {
        surfaceId,
        dataModel,
      },
    });
  }

  return bridge.pushA2UI(surfaceId, messages);
}

async function handleUpdate(
  bridge: ToolBridge,
  surfaceId: string,
  params: Record<string, unknown>,
): Promise<AgentToolResult> {
  const rawMessages = params.a2uiMessages;
  if (Array.isArray(rawMessages) && rawMessages.length > 0) {
    return bridge.pushA2UI(surfaceId, rawMessages, true);
  }

  const components = params.components;
  const dataModel = params.dataModel;

  const messages: Record<string, unknown>[] = [];

  if (Array.isArray(components) && components.length > 0) {
    messages.push({
      updateComponents: { surfaceId, components },
    });
  }

  if (dataModel && typeof dataModel === "object") {
    messages.push({
      updateDataModel: { surfaceId, dataModel },
    });
  }

  if (messages.length === 0) {
    return errorResult("canvas", "update requires components[] or dataModel{}");
  }

  return bridge.pushA2UI(surfaceId, messages, true);
}

async function handleEval(
  bridge: ToolBridge,
  surfaceId: string,
  params: Record<string, unknown>,
): Promise<AgentToolResult> {
  const code = readStringParam(params, "code", { required: true });

  // Delegate eval to Python backend which forwards to frontend
  return bridge.executeTool("canvas_eval", {
    surface_id: surfaceId,
    code,
  });
}

async function handleSnapshot(
  bridge: ToolBridge,
  surfaceId: string,
): Promise<AgentToolResult> {
  return bridge.executeTool("canvas_snapshot", {
    surface_id: surfaceId,
  });
}

async function handleDelete(
  bridge: ToolBridge,
  surfaceId: string,
): Promise<AgentToolResult> {
  const messages = [{ deleteSurface: { surfaceId } }];
  return bridge.pushA2UI(surfaceId, messages);
}
