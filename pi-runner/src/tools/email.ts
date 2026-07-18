/**
 * Email tools — bridges to Python backend's email_tools.py.
 *
 * Wraps ii_mail.py functionality as proper Pi tools.
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, readStringArrayParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createEmailSendTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "email_send",
    label: "Email Send",
    description:
      "Send an email. Supports to, cc, bcc, subject, body (plain or HTML), " +
      "and attachments. Requires approval before sending.",
    parameters: Type.Object({
      to: Type.Union([Type.String(), Type.Array(Type.String())], {
        description: "Recipient email address(es)",
      }),
      subject: Type.String({ description: "Email subject line" }),
      body: Type.String({ description: "Email body (markdown or HTML)" }),
      cc: Type.Optional(
        Type.Union([Type.String(), Type.Array(Type.String())], {
          description: "CC recipients",
        }),
      ),
      bcc: Type.Optional(
        Type.Union([Type.String(), Type.Array(Type.String())], {
          description: "BCC recipients",
        }),
      ),
      isHtml: Type.Optional(
        Type.Boolean({ description: "Send as HTML (default false)" }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      return bridge.executeTool("email_send", params as Record<string, unknown>);
    },
  };
}

export function createEmailSearchTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "email_search",
    label: "Email Search",
    description:
      "Search emails in the inbox. Filter by sender, subject, date range, " +
      "folder, and read/unread status.",
    parameters: Type.Object({
      query: Type.Optional(Type.String({ description: "Search text" })),
      folder: Type.Optional(
        Type.String({ description: "Folder name (default INBOX)" }),
      ),
      from: Type.Optional(
        Type.String({ description: "Filter by sender email/name" }),
      ),
      since: Type.Optional(
        Type.String({ description: "Emails since date (YYYY-MM-DD)" }),
      ),
      before: Type.Optional(
        Type.String({ description: "Emails before date (YYYY-MM-DD)" }),
      ),
      unreadOnly: Type.Optional(
        Type.Boolean({ description: "Only unread emails (default false)" }),
      ),
      maxResults: Type.Optional(
        Type.Number({ description: "Max results (default 10)" }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      return bridge.executeTool("email_search", params as Record<string, unknown>);
    },
  };
}

export function createEmailReadTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "email_read",
    label: "Email Read",
    description: "Read the full content of a specific email by ID.",
    parameters: Type.Object({
      emailId: Type.String({ description: "The email ID to read" }),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      return bridge.executeTool("email_read", params as Record<string, unknown>);
    },
  };
}
