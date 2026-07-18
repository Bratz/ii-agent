/**
 * Tool assembler — creates the full tool suite for ii-agent.
 *
 * Mirrors OpenClaw's createOpenClawCodingTools() pattern:
 * all tools are custom ToolDefinitions passed to createAgentSession().
 */

import type { IIAgentTool, PiRunnerConfig, SkillCatalogEntry } from "../types.js";
import { ToolBridge } from "../tool-bridge.js";

// ── Ported from OpenClaw (run in Node.js) ────────────────
import { createWebSearchTool } from "./web-search.js";
import { createWebFetchTool } from "./web-fetch.js";

// ── Bridge to Python backend ─────────────────────────────
import { createMemorySearchTool, createMemoryGetTool } from "./memory.js";
import { createCanvasTool } from "./canvas.js";
import { createReturnA2UIToUserTool } from "./return-a2ui.js";
import { createMessageTool } from "./message.js";
import { createCronTool } from "./cron.js";
import { createReadSkillTool } from "./read-skill.js";
import { createChartTool } from "./chart.js";
import { createPdfReportTool, createPrepareReportTool } from "./pdf-report.js";
import {
  createListBankingApisTool,
  createGetApiStructureTool,
  createInvokeBankingApiTool,
} from "./banking.js";
import {
  createEmailSendTool,
  createEmailSearchTool,
  createEmailReadTool,
} from "./email.js";
import {
  createSpawnSubagentTool,
  createManageSubagentsTool,
} from "./subagent.js";
import { createSessionsSendTool } from "./sessions-send.js";
import { createSessionsHistoryTool } from "./sessions-history.js";
import { createBashTool } from "./bash.js";
import { createPdfAnalysisTool } from "./pdf-analysis.js";
import { createRequestApprovalTool } from "./approval.js";

export interface CreateToolsOptions {
  config: PiRunnerConfig;
}

/**
 * Create the full ii-agent tool suite.
 *
 * Tool categories:
 *   - Node-native: web_search, web_fetch (run directly in Node.js)
 *   - Bridge tools: everything else (HTTP calls to Python backend)
 *
 * The enabledTools config can restrict which tools are available.
 * If null/undefined, all tools are enabled.
 */
export function createIIAgentTools(options: CreateToolsOptions): IIAgentTool[] {
  const { config } = options;
  const enabledSet = config.enabledTools
    ? new Set(config.enabledTools.map((t) => t.toLowerCase()))
    : null;

  const bridge = new ToolBridge({
    backendUrl: config.backendUrl,
    agentId: config.agentId,
    sessionId: config.sessionId,
  });

  const skillCatalog: SkillCatalogEntry[] = config.skillCatalog ?? [];

  // Build all available tools
  const allTools: IIAgentTool[] = [
    // ── Node-native tools ────────────────────────────────
    createWebSearchTool(),
    createWebFetchTool(),

    // ── Skill reading (lazy-load from DB) ────────────────
    createReadSkillTool(bridge, skillCatalog),

    // ── Memory tools ─────────────────────────────────────
    createMemorySearchTool(bridge),
    createMemoryGetTool(bridge),

    // ── Canvas / A2UI ────────────────────────────────────
    createCanvasTool(bridge),
    createReturnA2UIToUserTool(bridge),

    // ── Communication ────────────────────────────────────
    createMessageTool(bridge),

    // ── Approval ───────────────────────────────────────
    createRequestApprovalTool(bridge),

    // ── Scheduling ───────────────────────────────────────
    createCronTool(bridge),

    // ── Reporting ────────────────────────────────────────
    createChartTool(bridge),
    createPdfReportTool(bridge),
    createPrepareReportTool(bridge),

    // ── PDF Analysis (OpenClaw parity) ─────────────────
    createPdfAnalysisTool(bridge),

    // ── Banking MCP ──────────────────────────────────────
    createListBankingApisTool(bridge),
    createGetApiStructureTool(bridge),
    createInvokeBankingApiTool(bridge),

    // ── Email ────────────────────────────────────────────
    createEmailSendTool(bridge),
    createEmailSearchTool(bridge),
    createEmailReadTool(bridge),

    // ── Sub-Agent (OpenClaw inter-agent communication) ─
    createSpawnSubagentTool(bridge),
    createManageSubagentsTool(bridge),

    // ── Inter-Agent Messaging (OpenClaw sessions_send) ─
    createSessionsSendTool(bridge),

    // ── Inter-Agent History (OpenClaw sessions_history) ─
    createSessionsHistoryTool(bridge),

    // ── Bash execution (OpenClaw pattern: exec as customTool) ─
    // Only included when keepBuiltinTools=true (exec: true in tool_config).
    // Replaces Pi's native bash — routes through bridge to Python subprocess.
    ...(config.keepBuiltinTools ? [createBashTool(bridge)] : []),
  ];

  // Filter by enabled set if specified.
  // Exception: bash is always included when keepBuiltinTools=true (exec: true),
  // even if not in enabledTools. This matches OpenClaw's coding profile
  // where exec is always available regardless of tool policy.
  if (enabledSet) {
    return allTools.filter((t) =>
      enabledSet.has(t.name.toLowerCase()) ||
      (t.name === "bash" && config.keepBuiltinTools),
    );
  }

  return allTools;
}

/**
 * Convert IIAgentTool[] to Pi SDK's ToolDefinition[] format.
 *
 * Simplified port of OpenClaw's toToolDefinitions() from
 * pi-tool-definition-adapter.ts — without hooks and legacy compat.
 *
 * Uses type assertion because ToolDefinition has complex generics
 * (TSchema, TDetails, ExtensionContext) that our simplified IIAgentTool
 * doesn't carry. The runtime behavior is identical.
 */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function toToolDefinitions(tools: IIAgentTool[]): any[] {
  return tools.map((tool) => ({
    name: tool.name,
    label: tool.label,
    description: tool.description,
    parameters: tool.parameters,
    execute: async (
      toolCallId: string,
      params: unknown,
      signal?: AbortSignal,
      _onUpdate?: unknown,
      _ctx?: unknown,
    ) => {
      try {
        const p = (params && typeof params === "object")
          ? params as Record<string, unknown>
          : {};
        return await tool.execute(toolCallId, p, signal);
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        console.error(`[tools] ${tool.name} failed: ${msg}`);
        return {
          content: [
            {
              type: "text" as const,
              text: JSON.stringify({ status: "error", tool: tool.name, error: msg }),
            },
          ],
          details: { status: "error", tool: tool.name, error: msg },
        };
      }
    },
  }));
}
