"use client";

/**
 * NotificationsBell — top-toolbar bell icon with a count badge.
 * Replaces the in-content IntegrationHealthBanner (which took horizontal
 * real estate and competed with the chat).
 *
 * Click → popover dropdown listing each detected issue with:
 *   - severity icon + integration name + signal preview
 *   - optional Reconnect button (deep-links to integration auth page)
 *   - dismiss (per-session)
 *
 * The bell consumes the shared `detectIntegrationIssues()` util so any
 * caller can plug it in (office page, home page, etc.).
 */

import { useState, useRef, useEffect, useMemo } from "react";
import { Bell, BellRing, AlertTriangle, AlertCircle, Info, RefreshCw, X, Check } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  detectIntegrationIssues,
  type IntegrationIssue,
} from "@/lib/integration-health";

interface NotificationsBellProps {
  /** Concatenated text the bell should scan for issues. Typically the
   *  joined text of the recent chat messages. */
  scanText: string;
  /** Optional callback fired when user clicks Reconnect on an issue. */
  onReconnect?: (issue: IntegrationIssue) => void;
}

export default function NotificationsBell({
  scanText,
  onReconnect,
}: NotificationsBellProps) {
  const [open, setOpen] = useState(false);
  const [dismissedIds, setDismissedIds] = useState<Set<string>>(new Set());
  const popoverRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);

  // Detect issues from scanText every render (cheap regex scan).
  const allIssues = useMemo(() => detectIntegrationIssues(scanText), [scanText]);
  const visibleIssues = useMemo(
    () => allIssues.filter((i) => !dismissedIds.has(i.id)),
    [allIssues, dismissedIds],
  );
  const count = visibleIssues.length;

  // Click-outside to close
  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      const t = e.target as Node;
      if (
        popoverRef.current &&
        !popoverRef.current.contains(t) &&
        buttonRef.current &&
        !buttonRef.current.contains(t)
      ) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  // Auto-close when count drops to 0 while open
  useEffect(() => {
    if (open && count === 0) setOpen(false);
  }, [open, count]);

  const dismiss = (id: string) =>
    setDismissedIds((prev) => {
      const next = new Set(prev);
      next.add(id);
      return next;
    });

  const dismissAll = () =>
    setDismissedIds(new Set(allIssues.map((i) => i.id)));

  return (
    <div className="relative">
      {/* Bell button */}
      <button
        ref={buttonRef}
        onClick={() => setOpen((o) => !o)}
        className={cn(
          "relative h-9 w-9 rounded flex items-center justify-center transition-colors",
          "hover:bg-muted/60",
          count > 0 && "text-warn dark:text-warn",
          count === 0 && "text-muted-foreground hover:text-foreground",
        )}
        title={
          count === 0
            ? "No notifications"
            : `${count} notification${count === 1 ? "" : "s"}`
        }
        aria-label="Notifications"
      >
        {count > 0 ? (
          <BellRing className="size-4" />
        ) : (
          <Bell className="size-4" />
        )}
        {count > 0 && (
          <span
            className={cn(
              "absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full",
              "bg-warn text-white text-[10px] font-bold leading-none",
              "flex items-center justify-center ring-2 ring-background",
            )}
            aria-hidden="true"
          >
            {count > 9 ? "9+" : count}
          </span>
        )}
      </button>

      {/* Popover */}
      {open && (
        <div
          ref={popoverRef}
          className={cn(
            "absolute right-0 top-full mt-2 w-80 sm:w-96 rounded-lg shadow-xl z-50",
            "bg-popover border border-border",
            "animate-in fade-in-0 zoom-in-95 duration-100",
          )}
          role="dialog"
          aria-label="Notifications"
        >
          {/* Header */}
          <div className="flex items-center justify-between px-3 py-2 border-b border-border/50">
            <div className="flex items-center gap-2">
              <BellRing className="size-3.5 text-warn" />
              <span className="text-sm font-semibold text-foreground">Notifications</span>
              {count > 0 && (
                <span className="text-xs text-muted-foreground">({count})</span>
              )}
            </div>
            {count > 1 && (
              <button
                onClick={dismissAll}
                className="text-xs text-muted-foreground hover:text-foreground flex items-center gap-1 transition-colors"
                title="Dismiss all"
              >
                <Check className="size-3" />
                Mark all read
              </button>
            )}
          </div>

          {/* Body */}
          <div className="max-h-96 overflow-y-auto">
            {visibleIssues.length === 0 ? (
              <div className="px-4 py-8 text-center text-sm text-muted-foreground">
                <Bell className="size-8 mx-auto mb-2 opacity-30" />
                No notifications
              </div>
            ) : (
              <ul className="py-1">
                {visibleIssues.map((issue) => (
                  <li
                    key={issue.id}
                    className={cn(
                      "px-3 py-2.5 border-b border-border/30 last:border-b-0",
                      "hover:bg-muted/40 transition-colors",
                    )}
                  >
                    <div className="flex items-start gap-2.5">
                      <SeverityIcon severity={issue.severity} />
                      <div className="flex-1 min-w-0">
                        <div className="text-sm font-medium text-foreground">
                          {issue.integration}
                          <span className="ml-1.5 text-xs font-normal text-muted-foreground">
                            authentication needs attention
                          </span>
                        </div>
                        <div
                          className="text-xs text-muted-foreground mt-0.5 truncate"
                          title={issue.signal}
                        >
                          Reported: <code className="text-[10px] font-mono bg-muted/50 px-1 py-0.5 rounded">{issue.signal.slice(0, 60)}</code>
                        </div>
                        {/* Action row */}
                        <div className="flex items-center gap-2 mt-2">
                          {issue.reconnectUrl && (
                            <button
                              onClick={() => {
                                if (onReconnect) onReconnect(issue);
                                window.open(issue.reconnectUrl, "_blank", "noopener");
                              }}
                              className={cn(
                                "flex items-center gap-1 px-2 py-1 rounded text-xs font-medium",
                                "bg-warn/15 hover:bg-warn/25 text-warn dark:text-warn",
                                "border border-warn/30 transition-colors",
                              )}
                            >
                              <RefreshCw className="size-3" />
                              Reconnect
                            </button>
                          )}
                          <button
                            onClick={() => dismiss(issue.id)}
                            className={cn(
                              "flex items-center gap-1 px-2 py-1 rounded text-xs",
                              "text-muted-foreground hover:text-foreground hover:bg-muted/60",
                              "transition-colors",
                            )}
                            title="Dismiss"
                          >
                            <X className="size-3" />
                            Dismiss
                          </button>
                        </div>
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function SeverityIcon({ severity }: { severity: IntegrationIssue["severity"] }) {
  if (severity === "error") {
    return <AlertCircle className="size-4 text-danger flex-shrink-0 mt-0.5" />;
  }
  if (severity === "warning") {
    return <AlertTriangle className="size-4 text-warn flex-shrink-0 mt-0.5" />;
  }
  return <Info className="size-4 text-primary flex-shrink-0 mt-0.5" />;
}
