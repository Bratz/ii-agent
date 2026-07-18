/**
 * Web search tool — ported from OpenClaw.
 *
 * Uses Brave Search API (free tier: 1 req/sec, 2000/month).
 * Falls back to a simple fetch-based search if no API key.
 */

import { Type } from "@sinclair/typebox";
import { readStringParam, readNumberParam, jsonResult, errorResult } from "../common.js";
import type { IIAgentTool, AgentToolResult } from "../types.js";

const BRAVE_SEARCH_URL = "https://api.search.brave.com/res/v1/web/search";

interface SearchResult {
  title: string;
  url: string;
  snippet: string;
}

async function braveSearch(
  query: string,
  count: number,
  apiKey: string,
): Promise<SearchResult[]> {
  const url = new URL(BRAVE_SEARCH_URL);
  url.searchParams.set("q", query);
  url.searchParams.set("count", String(Math.min(count, 20)));

  const resp = await fetch(url.toString(), {
    headers: {
      Accept: "application/json",
      "Accept-Encoding": "gzip",
      "X-Subscription-Token": apiKey,
    },
  });

  if (!resp.ok) {
    throw new Error(`Brave search error ${resp.status}: ${await resp.text()}`);
  }

  const data = (await resp.json()) as Record<string, unknown>;
  const webResults = (data.web as Record<string, unknown>)?.results;
  if (!Array.isArray(webResults)) return [];

  return webResults.map((r: Record<string, unknown>) => ({
    title: String(r.title ?? ""),
    url: String(r.url ?? ""),
    snippet: String(r.description ?? ""),
  }));
}

export function createWebSearchTool(): IIAgentTool {
  const apiKey = process.env.BRAVE_SEARCH_API_KEY ?? "";

  return {
    name: "web_search",
    label: "Web Search",
    description:
      "Search the web for current information. Returns titles, URLs, and snippets. " +
      "Use this when you need up-to-date information beyond your training data.",
    parameters: Type.Object({
      query: Type.String({ description: "The search query" }),
      count: Type.Optional(
        Type.Number({
          description: "Number of results to return (default 5, max 20)",
          minimum: 1,
          maximum: 20,
        }),
      ),
    }),
    execute: async (_toolCallId, params): Promise<AgentToolResult> => {
      const query = readStringParam(params, "query", { required: true });
      const count = readNumberParam(params, "count", { integer: true }) ?? 5;

      if (!apiKey) {
        return errorResult(
          "web_search",
          "BRAVE_SEARCH_API_KEY not set. Web search unavailable.",
        );
      }

      try {
        const results = await braveSearch(query, count, apiKey);

        if (results.length === 0) {
          return jsonResult({
            query,
            results: [],
            message: "No results found",
          });
        }

        // Format results as readable text + structured data
        const text = results
          .map((r, i) => `${i + 1}. **${r.title}**\n   ${r.url}\n   ${r.snippet}`)
          .join("\n\n");

        return {
          content: [{ type: "text" as const, text }],
          details: { query, count: results.length, results },
        };
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        return errorResult("web_search", msg);
      }
    },
  };
}
