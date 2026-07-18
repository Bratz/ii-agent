/**
 * bash tool — Bridge tool for shell command execution.
 *
 * Replaces Pi's built-in bash tool. Routes commands through the
 * HTTP bridge to Python's subprocess.run(). This ensures bash
 * is at the same level as read_skill, memory_search, etc. —
 * no tool has "native" priority over others.
 *
 * Matches OpenClaw's createExecTool pattern (simplified).
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, textResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createBashTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "bash",
    label: "Bash",
    description:
      "Execute a shell command on Windows (Git Bash / MINGW64). " +
      "IMPORTANT: Linux commands like free, top, uptime, dmesg, systemctl are NOT available. " +
      "For system info use: powershell -Command '...', systeminfo, tasklist, netstat. " +
      "Available: df -h, hostname, ls, cat, grep, find, echo, curl, python, node, gws. " +
      "For disk/memory/CPU use PowerShell: Get-WmiObject, Get-Process, Get-PSDrive. " +
      "Do NOT use du -sh /* (hangs). Do NOT use wmic (removed in modern Windows).",
    parameters: Type.Object({
      command: Type.String({
        description: "The shell command to execute",
      }),
      timeout: Type.Optional(
        Type.Number({
          description: "Timeout in seconds (default 30, max 120)",
        }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const command = readStringParam(params, "command", { required: true });
      const timeout = Math.min(
        typeof params?.timeout === "number" ? params.timeout : 30,
        120,
      );
      return bridge.executeTool("bash", { command, timeout });
    },
  };
}
