/**
 * PDF report tool — bridges to Python backend's PdfReportTool.
 *
 * Generates professional PDF reports from markdown content
 * with optional charts, tables, and headers/footers.
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createPdfReportTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "generate_pdf_report",
    label: "PDF Report",
    description:
      "Generate a professional corporate PDF report. Pass structured data for best results:\n" +
      "- report_title: Main title\n" +
      "- executive_summary: 2-4 sentence overview of key findings\n" +
      "- key_metrics: Array of {label, value, trend} for highlight cards\n" +
      "- sections: Array of {title, content} for report body sections\n" +
      "- notes: Footer disclaimer text\n" +
      "Returns a download URL for the generated PDF.",
    parameters: Type.Object({
      report_title: Type.String({ description: "Main report title" }),
      report_subtitle: Type.Optional(
        Type.String({ description: "Subtitle (e.g. 'Q1 2026 Assessment')" }),
      ),
      customer_name: Type.Optional(
        Type.String({ description: "Customer or system name" }),
      ),
      executive_summary: Type.Optional(
        Type.String({
          description:
            "2-4 sentence summary of key findings. Appears in a highlighted box at the top.",
        }),
      ),
      key_metrics: Type.Optional(
        Type.Array(
          Type.Object({
            label: Type.String({ description: "Metric name (e.g. 'Disk Usage')" }),
            value: Type.String({ description: "Metric value (e.g. '98%')" }),
            trend: Type.Optional(
              Type.String({
                description: "'up' or 'down' — shows arrow indicator",
              }),
            ),
          }),
          { description: "3-6 key metric cards shown as highlights" },
        ),
      ),
      sections: Type.Optional(
        Type.Array(
          Type.Object({
            title: Type.String({ description: "Section heading" }),
            content: Type.String({
              description: "Section body — markdown text, bullet lists, or data",
            }),
          }),
          {
            description:
              "Report body sections. Each becomes a headed section in the PDF. " +
              "Use multiple sections for different topics (e.g. 'System Status', " +
              "'Findings', 'Recommendations').",
          },
        ),
      ),
      // Legacy: single content blob (still supported for backward compat)
      content: Type.Optional(
        Type.String({
          description:
            "Alternative: full report body as single markdown string. " +
            "Prefer 'sections' array for better PDF structure.",
        }),
      ),
      notes: Type.Optional(
        Type.String({ description: "Footer disclaimer / notes text" }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const p = params as Record<string, unknown>;

      // Build selected_items from sections array or legacy content
      const sections = p.sections as Array<{ title: string; content: string }> | undefined;
      let selectedItems: Array<Record<string, string>>;

      if (sections && Array.isArray(sections) && sections.length > 0) {
        // Structured: each section becomes a separate selected_item
        selectedItems = sections.map((s, i) => ({
          id: `section-${i}`,
          title: s.title || `Section ${i + 1}`,
          type: "text",
          content: s.content || "",
        }));
      } else if (p.content) {
        // Legacy: single content blob
        selectedItems = [
          {
            id: "main-content",
            title: (p.report_title as string) || "Report",
            type: "text",
            content: (p.content as string) || "",
          },
        ];
      } else {
        selectedItems = [];
      }

      const transformed: Record<string, unknown> = {
        report_title: p.report_title || "Report",
        report_subtitle: (p.report_subtitle as string) || "",
        customer_name: (p.customer_name as string) || "",
        executive_summary: (p.executive_summary as string) || "",
        key_metrics: p.key_metrics || [],
        notes: (p.notes as string) || "",
        selected_items: selectedItems,
      };

      return bridge.executeTool("generate_pdf_report", transformed);
    },
  };
}

export function createPrepareReportTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "prepare_report",
    label: "Prepare Report",
    description:
      "Structure raw content into a report-ready format with sections, " +
      "executive summary, and appendices. Use before pdf_report.",
    parameters: Type.Object({
      rawContent: Type.String({
        description: "Unstructured content to organize into a report",
      }),
      format: Type.Optional(
        Type.Union(
          [Type.Literal("executive"), Type.Literal("technical"), Type.Literal("summary")],
          { description: "Report format style (default: executive)" },
        ),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      return bridge.executeTool("prepare_report", params as Record<string, unknown>);
    },
  };
}
