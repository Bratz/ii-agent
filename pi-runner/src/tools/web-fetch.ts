/**
 * Web fetch tool — ported from OpenClaw.
 *
 * Fetches a URL, converts HTML to readable text using Readability,
 * and returns the content.
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, readNumberParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";

const MAX_CONTENT_CHARS = 50_000;

async function fetchAndExtract(url: string, maxChars: number): Promise<string> {
  const resp = await fetch(url, {
    headers: {
      "User-Agent":
        "Mozilla/5.0 (compatible; ii-agent/1.0; +https://github.com/anthropics)",
      Accept: "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    },
    redirect: "follow",
  });

  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status}: ${resp.statusText}`);
  }

  const contentType = resp.headers.get("content-type") ?? "";

  // JSON responses — return directly
  if (contentType.includes("application/json")) {
    const text = await resp.text();
    return text.slice(0, maxChars);
  }

  // Plain text
  if (contentType.includes("text/plain")) {
    const text = await resp.text();
    return text.slice(0, maxChars);
  }

  // HTML — extract with Readability
  const html = await resp.text();

  try {
    const { parseHTML } = await import("linkedom");
    const { Readability } = await import("@mozilla/readability");
    const { document } = parseHTML(html);
    const reader = new Readability(document as unknown as Document);
    const article = reader.parse();
    if (article?.textContent) {
      return article.textContent.slice(0, maxChars);
    }
  } catch {
    // Readability failed — fall back to raw text extraction
  }

  // Fallback: strip HTML tags
  const text = html
    .replace(/<script[^>]*>[\s\S]*?<\/script>/gi, "")
    .replace(/<style[^>]*>[\s\S]*?<\/style>/gi, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  return text.slice(0, maxChars);
}

export function createWebFetchTool(): IIAgentTool {
  return {
    name: "web_fetch",
    label: "Web Fetch",
    description:
      "Fetch a web page and extract its text content. Use for reading articles, " +
      "documentation, API responses, or any URL content.",
    parameters: Type.Object({
      url: Type.String({ description: "The URL to fetch" }),
      maxChars: Type.Optional(
        Type.Number({
          description: "Maximum characters to return (default 50000)",
          minimum: 1000,
          maximum: 200000,
        }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const url = readStringParam(params, "url", { required: true });
      const maxChars =
        readNumberParam(params, "maxChars", { integer: true }) ?? MAX_CONTENT_CHARS;

      try {
        const content = await fetchAndExtract(url, maxChars);
        return {
          content: [{ type: "text" as const, text: content }],
          details: { url, chars: content.length },
        };
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        return errorResult("web_fetch", `Failed to fetch ${url}: ${msg}`);
      }
    },
  };
}
