/**
 * Integration health detection — pattern-matches agent reply text for
 * known auth-failure / connection-failure signals and emits a structured
 * issue list. Shared between the (deprecated) banner and the new
 * notifications bell.
 */

export interface IntegrationIssue {
  /** Stable key for dedupe + dismiss tracking. */
  id: string;
  /** Human label, e.g. "Google Sheets / Drive". */
  integration: string;
  /** The matched substring from the source text (for context tooltip). */
  signal: string;
  /** Severity controls the UI accent. */
  severity: "warning" | "error" | "info";
  /** Optional URL the user can hit to fix (Reconnect / settings). */
  reconnectUrl?: string;
}

interface SignalPattern {
  patterns: RegExp[];
  integration: string;
  severity: IntegrationIssue["severity"];
  reconnectUrl?: string;
}

const SIGNALS: SignalPattern[] = [
  {
    patterns: [
      /Google Sheets authentication (failed|expired)/i,
      /invalid_grant/i,
      /gws authentication/i,
      /Sheets.*auth.*(failed|fail|expired)/i,
      /Drive.*auth.*(failed|fail|expired)/i,
    ],
    integration: "Google Sheets / Drive",
    severity: "warning",
    reconnectUrl: "/api/google/auth",
  },
  {
    patterns: [
      /BaNCS.*authentication.*(failed|expired)/i,
      /OAuth token.*(expired|invalid)/i,
    ],
    integration: "BaNCS OAuth",
    severity: "warning",
  },
  {
    patterns: [
      /MCP.*connection.*(refused|failed)/i,
      /tool not found.*payments_/i,
    ],
    integration: "MCP server",
    severity: "error",
  },
];

/**
 * Scan free-text (e.g. concatenated chat messages) for known integration
 * issues. Returns at most one issue per integration — the first match wins.
 * Stable IDs let callers track dismiss state across renders.
 */
export function detectIntegrationIssues(scanText: string): IntegrationIssue[] {
  if (!scanText) return [];
  const found: IntegrationIssue[] = [];
  const seen = new Set<string>();
  for (const sig of SIGNALS) {
    for (const re of sig.patterns) {
      const m = scanText.match(re);
      if (m && !seen.has(sig.integration)) {
        seen.add(sig.integration);
        found.push({
          id: sig.integration,   // integration name doubles as the dismiss key
          integration: sig.integration,
          signal: m[0],
          severity: sig.severity,
          reconnectUrl: sig.reconnectUrl,
        });
        break;
      }
    }
  }
  return found;
}
