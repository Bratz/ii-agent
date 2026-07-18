/**
 * return_a2ui_to_user — Pi-runner factory for the A2UI surface-emit tool.
 *
 * Mirrors the Python ReturnA2UIToUserTool (src/ii_agent/tools/complete_tool.py)
 * so that headless agents whose enabled_tools include "return_a2ui_to_user"
 * actually receive a tool with that name. Without this factory the pi-runner
 * tools/index.ts filter silently drops the request and the LLM has no path to
 * emit a surface (see tasks/lessons.md P8.a-14 — "return_a2ui_to_user
 * registration drop" for the saga).
 *
 * Behaviour
 * ─────────
 * - Accepts `a2ui_messages` as either a JSON string or an already-parsed
 *   array (LLMs in tool-use sometimes pre-parse it).
 * - Robust JSON extraction: if the string contains prose around the array,
 *   pulls out the first top-level [...] (same lenient parser the Python
 *   tool uses).
 * - Reads `surfaceId` from the first createSurface message; falls back to a
 *   timestamp-based id if missing (validation, not correction).
 * - Pushes the surface to the customer via the same a2ui-push endpoint
 *   canvas uses — single source of truth for surface delivery.
 * - Echoes the `summary` text back in the tool result so the LLM has a
 *   one-liner to use as its chat-panel reply.
 *
 * Out of scope here
 * ─────────────────
 * The Python equivalent has a `should_stop` mechanism that hard-ends the
 * agent turn after this tool call. Pi's loop is naturally LLM-paced and
 * doesn't expose that primitive — the LLM will produce a follow-up text
 * after the tool result. The tool-result instructions ask it to echo
 * `summary` verbatim; the prompt rules in soul_text reinforce that. If the
 * LLM adds prose anyway, that's a separate UX concern handled at the BFF
 * curation layer (P8.b).
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";
import type { ToolBridge } from "../tool-bridge.js";

export function createReturnA2UIToUserTool(bridge: ToolBridge): IIAgentTool {
  return {
    name: "return_a2ui_to_user",
    label: "Return A2UI to User",
    description: [
      "Present an A2UI v0.9 surface (form, confirmation card, structured display) to the user.",
      "Use this WHENEVER you need the user to make a structured choice, confirm a payment,",
      "or see structured data that benefits from native widgets.",
      "",
      "PREFER this tool over message_user and over sessions_send when a structured surface",
      "would serve the user better than plain text. Calling this tool effectively ENDS your",
      "turn for the customer — their tap on the surface arrives as the next user message.",
      "",
      "The `summary` parameter is the ONLY chat-panel text the customer should see. Do NOT",
      "also call message_user with the same data, and after this tool reply with the summary",
      "verbatim (no extra prose).",
    ].join(" "),
    parameters: Type.Object({
      a2ui_messages: Type.Union(
        [
          Type.String({
            description:
              "JSON-string array of A2UI v0.9 server→client messages: " +
              "[createSurface, updateComponents, updateDataModel]. " +
              "Must be valid JSON; the array MUST start with a createSurface message.",
          }),
          Type.Array(Type.Any(), {
            description:
              "Already-parsed A2UI v0.9 message array " +
              "(some LLMs / tool wrappers pre-parse JSON params).",
          }),
        ],
        { description: "The A2UI message sequence to render as the surface." },
      ),
      summary: Type.Optional(
        Type.String({
          description:
            "One-line plain-text summary shown in the chat panel alongside the surface. " +
            "Recommended <=120 chars. Example: 'Sending $25 to Maya Singh. Confirm?'",
        }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      // ── Parse a2ui_messages — accept string OR already-parsed array. ──
      const raw = params.a2ui_messages;
      let messages: unknown[];

      if (Array.isArray(raw)) {
        messages = raw;
      } else if (typeof raw === "string") {
        const trimmed = raw.trim();
        if (!trimmed) {
          return errorResult("return_a2ui_to_user", "a2ui_messages must not be empty");
        }
        const parsed = tryParseJsonArray(trimmed);
        if (parsed === null) {
          return errorResult(
            "return_a2ui_to_user",
            "a2ui_messages is not valid JSON; could not extract a top-level array",
          );
        }
        messages = parsed;
      } else {
        return errorResult(
          "return_a2ui_to_user",
          "a2ui_messages must be a JSON string or array",
        );
      }

      if (messages.length === 0) {
        return errorResult("return_a2ui_to_user", "a2ui_messages must not be an empty array");
      }

      // ── Extract surfaceId from the first createSurface message. ──
      const first = messages[0];
      let surfaceId = "";
      if (first && typeof first === "object") {
        const createSurface = (first as Record<string, unknown>).createSurface;
        if (createSurface && typeof createSurface === "object") {
          const sid = (createSurface as Record<string, unknown>).surfaceId;
          if (typeof sid === "string" && sid.length > 0) {
            surfaceId = sid;
          }
        }
      }
      if (!surfaceId) {
        // Fall back to a timestamp-based id; matches canvas tool's pattern so
        // logs stay consistent.
        surfaceId = `a2ui-${Date.now().toString(36)}`;
      }

      // ── Push the surface via the same path canvas uses (single source of
      //    truth for a2ui-push semantics). ──
      const pushResult = await bridge.pushA2UI(surfaceId, messages);
      const pushDetails = (pushResult.details ?? {}) as Record<string, unknown>;
      if (pushDetails.status === "error") {
        return pushResult;
      }

      // ── Build the LLM-visible tool result. ──
      // The summary is echoed back so the LLM has a one-liner to use as its
      // final chat-panel text. The `instructions` field tells the LLM what
      // to do next (echo summary, end turn).
      const summary = readStringParam(params, "summary") ?? "";
      return jsonResult({
        status: "ok",
        surfaceId,
        summary,
        instructions: summary
          ? `Surface emitted. Reply with the summary verbatim and nothing else: "${summary}"`
          : "Surface emitted. End your turn — no further text needed.",
      });
    },
  };
}

// ── Helpers ────────────────────────────────────────────────────

/**
 * Attempt to parse a JSON array from a string.
 *
 * First tries a direct JSON.parse. If that fails, falls back to extracting
 * the first top-level `[...]` from the string — LLMs sometimes wrap the
 * array in prose or trailing whitespace. Returns null on total failure.
 *
 * Matches the lenient parser in complete_tool.py:run_impl.
 */
function tryParseJsonArray(s: string): unknown[] | null {
  try {
    const parsed = JSON.parse(s);
    if (Array.isArray(parsed)) return parsed;
    return null;
  } catch {
    // Fall through to bracket-matching.
  }

  const start = s.indexOf("[");
  if (start === -1) return null;

  let depth = 0;
  let end = -1;
  for (let i = start; i < s.length; i++) {
    if (s[i] === "[") {
      depth++;
    } else if (s[i] === "]") {
      depth--;
      if (depth === 0) {
        end = i + 1;
        break;
      }
    }
  }
  if (end === -1) return null;

  try {
    const parsed = JSON.parse(s.slice(start, end));
    return Array.isArray(parsed) ? parsed : null;
  } catch {
    return null;
  }
}
