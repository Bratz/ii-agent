/**
 * pdf tool — AI-powered PDF analysis (OpenClaw parity).
 *
 * Accepts file paths, workspace paths, or URLs.
 * Routes to Python PdfAnalysisTool which tries Anthropic native
 * document blocks first, falls back to pymupdf text extraction + LLM.
 */

import { Type } from "@sinclair/typebox";
import { textResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createPdfAnalysisTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "pdf",
    label: "PDF Analysis",
    description:
      "Analyze one or more PDF documents with AI. Supports file paths, " +
      "workspace paths, and URLs. Use 'pdf' for a single document or " +
      "'pdfs' for multiple (up to 10). Optionally filter by page range.",
    parameters: Type.Object({
      pdf: Type.Optional(
        Type.String({ description: "Single PDF file path or URL" }),
      ),
      pdfs: Type.Optional(
        Type.Array(Type.String(), {
          description: "Multiple PDF file paths or URLs (up to 10)",
        }),
      ),
      pages: Type.Optional(
        Type.String({
          description: "Page range to analyze, e.g. '1-5', '1,3,7-9'",
        }),
      ),
      prompt: Type.Optional(
        Type.String({
          description:
            "What to analyze in the PDF (default: general analysis)",
        }),
      ),
      maxBytesMb: Type.Optional(
        Type.Number({
          description: "Max file size per PDF in MB (default: 10)",
        }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      try {
        const result = await bridge.executeTool("pdf", params ?? {});
        if (result && typeof result === "object" && "output" in result) {
          return textResult(String((result as Record<string, unknown>).output));
        }
        return textResult(String(result));
      } catch (err) {
        return errorResult(
          "pdf",
          `PDF analysis failed: ${err instanceof Error ? err.message : String(err)}`,
        );
      }
    },
  };
}
