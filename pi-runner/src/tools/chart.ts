/**
 * Chart tool — bridges to Python backend's ChartTool.
 *
 * Generates charts (bar, line, pie, scatter, etc.) server-side
 * and returns the rendered image or URL.
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createChartTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "chart",
    label: "Chart",
    description:
      "Generate data visualizations. Supported chart types: bar, line, pie, " +
      "scatter, histogram, heatmap. Provide data as arrays and the tool " +
      "renders the chart server-side.",
    parameters: Type.Object({
      type: Type.Union(
        [
          Type.Literal("bar"),
          Type.Literal("line"),
          Type.Literal("pie"),
          Type.Literal("scatter"),
          Type.Literal("histogram"),
          Type.Literal("heatmap"),
        ],
        { description: "Chart type" },
      ),
      title: Type.Optional(Type.String({ description: "Chart title" })),
      data: Type.Object({}, {
        description:
          "Chart data object. For bar/line: {labels: string[], datasets: [{label, data: number[]}]}. " +
          "For pie: {labels: string[], values: number[]}. For scatter: {points: [{x,y}]}.",
        additionalProperties: true,
      }),
      options: Type.Optional(
        Type.Object({}, {
          description: "Additional chart options (colors, axes, legend, etc.)",
          additionalProperties: true,
        }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      return bridge.executeTool("chart", params as Record<string, unknown>);
    },
  };
}
