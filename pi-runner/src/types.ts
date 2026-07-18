/**
 * Core type definitions for ii-agent pi-runner.
 *
 * Uses the actual Pi SDK types for AgentToolResult to ensure compatibility.
 * IIAgentTool is our simplified interface; toToolDefinitions() in index.ts
 * converts to the full SDK ToolDefinition with proper type assertions.
 */

import type { TSchema } from "@sinclair/typebox";
import type { AgentToolResult as PiAgentToolResult } from "@mariozechner/pi-agent-core";

// Re-export SDK type so all tools return the same type
export type AgentToolResult = PiAgentToolResult<unknown>;

// ── Tool execute function signature ──────────────────────

export type ToolExecuteFn = (
  toolCallId: string,
  params: Record<string, unknown>,
  signal?: AbortSignal,
) => Promise<AgentToolResult>;

// ── Our simplified tool interface ────────────────────────
// Converted to the full SDK ToolDefinition by toToolDefinitions()

export interface IIAgentTool {
  name: string;
  label: string;
  description: string;
  parameters: TSchema;
  execute: ToolExecuteFn;
}

// ── Config passed from Python via first JSONL line ───────────

export interface PiRunnerConfig {
  model: string;
  thinkingLevel?: string;
  apiKey?: string;
  backendUrl: string;         // e.g. "http://localhost:8765"
  agentId: string;
  sessionId?: string;
  skillCatalog?: SkillCatalogEntry[];
  enabledTools?: string[];    // tool names to enable (null = all)
  keepBuiltinTools?: boolean; // when true, keep Pi's built-in tools even with enabledTools (exec mode)
  systemPrompt?: string;
  workspaceDir?: string;
  agentMode?: "bridge" | "coding" | "hybrid";   // bridge=default (no Pi tools), coding=Pi native, hybrid=both
  appendSystemPrompt?: string;                   // appended after Pi's default prompt (used in coding mode for identity)
  // Session persistence (OpenClaw-aligned). Default "inmemory" preserves
  // back-compat. "continue_recent" gives multi-turn continuity.
  sessionMode?: "inmemory" | "continue_recent" | "create";
  sessionDir?: string;                            // explicit path; if omitted, pi falls back to ~/.pi/agent/sessions/<encoded-cwd>/
}

export interface SkillCatalogEntry {
  name: string;
  description: string;
}

// ── JSONL RPC protocol (Python ↔ pi-runner) ──────────────────

export interface RpcPromptCommand {
  type: "prompt";
  message: string;
  extraSystemPrompt?: string;  // OpenClaw pattern: per-turn system prompt injection
  promptId?: string;           // Unique ID for per-prompt event routing
}

export interface RpcSetModelCommand {
  type: "setModel";
  model: string;
}

export interface RpcAbortCommand {
  type: "abort";
}

export type RpcCommand = RpcPromptCommand | RpcSetModelCommand | RpcAbortCommand;
