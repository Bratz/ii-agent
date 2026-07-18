"use client";

/**
 * IntegrationHealthBanner — surfaces agent-reported integration auth errors
 * (Google Sheets, Drive, etc.) at the top of the office chat so the user
 * sees ONE consolidated alert instead of discovering it inside individual
 * agent replies.
 *
 * Pattern: scan the chain text for known auth-failure substrings; if any
 * match in the last N turns, show an actionable banner. Cleared when the
 * chat is reset or when a new chain succeeds without those signals.
 */

import { AlertTriangle, RefreshCw, X } from "lucide-react";
import { useMemo, useState } from "react";
import { cn } from "@/lib/utils";

interface IntegrationHealthBannerProps {
  /** Recent chain text to scan for auth-failure signals. */
  scanText: string;
  /** When the user clicks reconnect — caller decides how to handle. */
  onReconnect?: (integration: string) => void;
}

interface DetectedIssue {
  integration: string;     // "Google Sheets" / "Google Drive" / etc.
  signal: string;          // The matched substring (for debugging tooltip)
  reconnectUrl?: string;
}

const SIGNALS: Array<{
  patterns: RegExp[];
  integration: string;
  reconnectUrl?: string;
}> = [
  {
    patterns: [
      /Google Sheets authentication (failed|expired)/i,
      /invalid_grant/i,
      /gws authentication/i,
      /Sheets.*auth.*(failed|fail|expired)/i,
    ],
    integration: "Google Sheets / Drive",
    reconnectUrl: "/api/google/auth",
  },
  {
    patterns: [
      /BaNCS.*authentication.*(failed|expired)/i,
      /OAuth token.*(expired|invalid)/i,
    ],
    integration: "BaNCS OAuth",
  },
  {
    patterns: [
      /MCP.*connection.*(refused|failed)/i,
      /tool not found.*payments_/i,
    ],
    integration: "MCP server",
  },
];

export default function IntegrationHealthBanner({
  scanText,
  onReconnect,
}: IntegrationHealthBannerProps) {
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());

  const detected = useMemo<DetectedIssue[]>(() => {
    if (!scanText) return [];
    const found: DetectedIssue[] = [];
    const seen = new Set<string>();
    for (const sig of SIGNALS) {
      for (const re of sig.patterns) {
        const m = scanText.match(re);
        if (m && !seen.has(sig.integration)) {
          seen.add(sig.integration);
          found.push({
            integration: sig.integration,
            signal: m[0],
            reconnectUrl: sig.reconnectUrl,
          });
          break;
        }
      }
    }
    return found;
  }, [scanText]);

  const visible = detected.filter((d) => !dismissed.has(d.integration));
  if (visible.length === 0) return null;

  return (
    <div className="px-4 md:px-8 lg:px-8 pt-2 flex-shrink-0">
      {visible.map((issue) => (
        <div
          key={issue.integration}
          className={cn(
            "flex items-center gap-2 px-3 py-2 mb-2 rounded-lg",
            "bg-warn/10 border border-warn/30",
            "text-warn dark:text-warn text-xs",
          )}
          role="alert"
        >
          <AlertTriangle className="size-4 flex-shrink-0" />
          <div className="flex-1 min-w-0">
            <span className="font-medium">{issue.integration} authentication needs attention.</span>{" "}
            <span className="text-warn/80 dark:text-warn/80">
              Agents reported a failure (<code className="text-[10px] font-mono">{issue.signal.slice(0, 40)}</code>).
            </span>
          </div>
          {issue.reconnectUrl && (
            <button
              onClick={() => {
                if (onReconnect) onReconnect(issue.integration);
                window.open(issue.reconnectUrl, "_blank", "noopener");
              }}
              className={cn(
                "flex items-center gap-1 px-2 py-1 rounded text-xs font-medium",
                "bg-warn/20 hover:bg-warn/30 transition-colors",
                "border border-warn/40",
              )}
              title="Reconnect this integration"
            >
              <RefreshCw className="size-3" />
              Reconnect
            </button>
          )}
          <button
            onClick={() =>
              setDismissed((prev) => {
                const next = new Set(prev);
                next.add(issue.integration);
                return next;
              })
            }
            className="text-warn/60 hover:text-warn dark:text-warn/60 dark:hover:text-warn transition-colors flex-shrink-0"
            title="Dismiss for this session"
            aria-label="Dismiss"
          >
            <X className="size-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
