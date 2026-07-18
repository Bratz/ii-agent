/**
 * HTTP bridge client for calling Python backend tools.
 *
 * Tools that need Python-side execution (chart, pdf_report, banking,
 * email, canvas push, memory DB queries) use this bridge to call
 * ws_server.py REST endpoints.
 */

import type { AgentToolResult } from "./types.js";
import { jsonResult, errorResult } from "./common.js";

export interface BridgeConfig {
  backendUrl: string;  // e.g. "http://localhost:8765"
  agentId: string;
  sessionId?: string;
}

export class ToolBridge {
  private baseUrl: string;
  private agentId: string;
  private sessionId: string;

  constructor(config: BridgeConfig) {
    this.baseUrl = config.backendUrl.replace(/\/$/, "");
    this.agentId = config.agentId;
    this.sessionId = config.sessionId ?? "";
  }

  /**
   * Execute a Python-side tool via the internal bridge endpoint.
   *
   * POST /api/internal/tool-execute
   * Body: { tool_name, input, agent_id, session_id }
   * Returns: { output, artifacts? }
   */
  async executeTool(
    toolName: string,
    input: Record<string, unknown>,
  ): Promise<AgentToolResult> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/internal/tool-execute`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tool_name: toolName,
          input,
          agent_id: this.agentId,
          session_id: this.sessionId,
        }),
      });

      if (!resp.ok) {
        const text = await resp.text();
        return errorResult(toolName, `Backend error ${resp.status}: ${text}`);
      }

      const data = await resp.json() as Record<string, unknown>;
      return jsonResult(data);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      return errorResult(toolName, `Bridge call failed: ${msg}`);
    }
  }

  /**
   * Read a skill's full text by name.
   *
   * GET /api/agents/{agentId}/skills/{name}/text
   */
  async readSkill(skillName: string): Promise<string | null> {
    try {
      const resp = await fetch(
        `${this.baseUrl}/api/agents/${this.agentId}/skills/by-name/${encodeURIComponent(skillName)}/text`,
      );
      if (!resp.ok) return null;
      const data = await resp.json() as Record<string, unknown>;
      return (data.skill_text as string) ?? null;
    } catch {
      return null;
    }
  }

  /**
   * Push A2UI messages to the frontend via the backend.
   *
   * POST /api/internal/a2ui-push
   */
  async pushA2UI(
    surfaceId: string,
    messages: unknown[],
    isUpdate = false,
  ): Promise<AgentToolResult> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/internal/a2ui-push`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          surface_id: surfaceId,
          messages,
          is_update: isUpdate,
          agent_id: this.agentId,
          session_id: this.sessionId,
        }),
      });

      if (!resp.ok) {
        const text = await resp.text();
        return errorResult("canvas", `A2UI push failed ${resp.status}: ${text}`);
      }

      return jsonResult({ status: "ok", surfaceId });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      return errorResult("canvas", `A2UI push failed: ${msg}`);
    }
  }

  /**
   * Send a message to the frontend via WebSocket (through backend).
   *
   * POST /api/internal/message
   */
  async sendMessage(
    content: string,
    metadata?: Record<string, unknown>,
  ): Promise<AgentToolResult> {
    try {
      const resp = await fetch(`${this.baseUrl}/api/internal/message`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          content,
          metadata,
          agent_id: this.agentId,
          session_id: this.sessionId,
        }),
      });

      if (!resp.ok) {
        const text = await resp.text();
        return errorResult("message", `Message send failed ${resp.status}: ${text}`);
      }

      return jsonResult({ status: "sent" });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      return errorResult("message", `Message send failed: ${msg}`);
    }
  }
}
