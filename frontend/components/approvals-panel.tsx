"use client";

/**
 * Approvals — Workbench tab
 *
 * Read-only audit feed of every `request_approval` invocation for this
 * office, newest first. Backs the operator question "what did each
 * agent ask permission for, and what did we decide?".
 *
 * Data source: GET /api/offices/{device_id}/{office_slug}/approvals
 * Backing table: memory.approvals (migration 008)
 *
 * Status vocabulary (matches the writer):
 *   pending          — awaiting human
 *   approved         — allow-once via UI
 *   approved_always  — allow-always via UI
 *   denied           — explicit deny
 *   timed_out        — APPROVAL_TIMEOUT_SECONDS elapsed
 *   auto_allowlist   — short-circuited by global allowlist
 *   auto_full        — short-circuited by askFallback=full
 *
 * Surfaces banking design tokens only — no rainbow, no alpha panels.
 */

import { useCallback, useEffect, useState } from "react";
import {
  ShieldCheck,
  ShieldX,
  Clock as ClockIcon,
  HelpCircle,
  Loader2,
  RefreshCw,
} from "lucide-react";
import { cn } from "@/lib/utils";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

type ApprovalStatus =
  | "pending"
  | "approved"
  | "approved_always"
  | "denied"
  | "timed_out"
  | "auto_allowlist"
  | "auto_full";

interface ApprovalRow {
  id: string;
  approval_id: string;
  agent_name: string | null;
  agent_id: string | null;
  session_id: string | null;
  action_description: string;
  command: string | null;
  risk_level: string | null;
  status: ApprovalStatus;
  decided_by: string | null;
  decision_source: string | null;
  requested_at: string | null;
  decided_at: string | null;
}

interface ApprovalsPanelProps {
  deviceId: string;
  officeSlug: string;
}

const STATUS_FILTERS: { key: "all" | ApprovalStatus; label: string }[] = [
  { key: "all", label: "All" },
  { key: "pending", label: "Pending" },
  { key: "approved", label: "Approved" },
  { key: "denied", label: "Denied" },
  { key: "timed_out", label: "Timed out" },
];

// Status → semantic tone mapping. Auto-approvals share the success tone
// since they're a positive outcome, just from a policy rather than a human.
function statusTone(status: ApprovalStatus): {
  bg: string;
  text: string;
  border: string;
  Icon: typeof ShieldCheck;
  label: string;
} {
  switch (status) {
    case "approved":
      return { bg: "bg-success-bg", text: "text-success", border: "border-success", Icon: ShieldCheck, label: "Approved" };
    case "approved_always":
      return { bg: "bg-success-bg", text: "text-success", border: "border-success", Icon: ShieldCheck, label: "Approved · always" };
    case "auto_allowlist":
      return { bg: "bg-success-bg", text: "text-success", border: "border-success", Icon: ShieldCheck, label: "Auto · allowlist" };
    case "auto_full":
      return { bg: "bg-success-bg", text: "text-success", border: "border-success", Icon: ShieldCheck, label: "Auto · trusted" };
    case "denied":
      return { bg: "bg-danger-bg", text: "text-danger", border: "border-danger", Icon: ShieldX, label: "Denied" };
    case "timed_out":
      return { bg: "bg-warn-bg", text: "text-warn", border: "border-warn", Icon: ClockIcon, label: "Timed out" };
    case "pending":
    default:
      return { bg: "bg-muted", text: "text-muted-foreground", border: "border-border", Icon: HelpCircle, label: "Pending" };
  }
}

function formatTimestamp(iso: string | null): string {
  if (!iso) return "—";
  try {
    const d = new Date(iso);
    return d.toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

export default function ApprovalsPanel({ deviceId, officeSlug }: ApprovalsPanelProps) {
  const [rows, setRows] = useState<ApprovalRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<"all" | ApprovalStatus>("all");

  const fetchRows = useCallback(async () => {
    if (!deviceId || !officeSlug) return;
    setLoading(true);
    setError(null);
    try {
      const qs = filter === "all" ? "" : `?status=${encodeURIComponent(filter)}`;
      const res = await fetch(
        `${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${encodeURIComponent(officeSlug)}/approvals${qs}`,
      );
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setRows(Array.isArray(data.approvals) ? data.approvals : []);
      if (data.error === "audit_read_failed") {
        setError("Audit store unavailable. Showing empty list.");
      }
    } catch (err) {
      console.error("Failed to fetch approvals:", err);
      setError("Failed to load approvals. See console.");
      setRows([]);
    } finally {
      setLoading(false);
    }
  }, [deviceId, officeSlug, filter]);

  useEffect(() => {
    fetchRows();
  }, [fetchRows]);

  return (
    <div className="p-4 space-y-3">
      {/* Header — title + refresh */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
            Approvals
          </h3>
          <p className="text-xs text-muted-foreground mt-0.5">
            Audit trail of every `request_approval` invocation in this office.
          </p>
        </div>
        <button
          onClick={fetchRows}
          disabled={loading}
          className={cn(
            "p-1.5 rounded transition-colors",
            "hover:bg-muted text-muted-foreground hover:text-foreground",
            "disabled:opacity-50",
          )}
          title="Refresh"
        >
          <RefreshCw className={cn("size-3.5", loading && "animate-spin")} />
        </button>
      </div>

      {/* Filter row */}
      <div className="flex flex-wrap gap-1.5">
        {STATUS_FILTERS.map((f) => {
          const isActive = filter === f.key;
          return (
            <button
              key={f.key}
              onClick={() => setFilter(f.key)}
              className={cn(
                "text-xs px-2 py-1 rounded border transition-colors",
                isActive
                  ? "bg-primary/10 border-primary text-primary"
                  : "bg-muted/30 border-border text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              {f.label}
            </button>
          );
        })}
      </div>

      {/* Error banner — only when filter wouldn't otherwise hide it */}
      {error && (
        <div className="text-xs text-danger bg-danger-bg border border-danger rounded px-2.5 py-1.5">
          {error}
        </div>
      )}

      {/* Loading */}
      {loading && rows.length === 0 ? (
        <div className="flex justify-center py-10">
          <Loader2 className="size-5 text-muted-foreground animate-spin" />
        </div>
      ) : rows.length === 0 ? (
        <div className="text-center py-10 text-xs text-muted-foreground">
          No approvals recorded
          {filter !== "all" ? ` with status "${filter}"` : ""}.
        </div>
      ) : (
        <div className="space-y-2">
          {rows.map((row) => {
            const tone = statusTone(row.status);
            const ToneIcon = tone.Icon;
            return (
              <div
                key={row.id}
                className="surface-1 rounded border border-border p-3 space-y-2"
              >
                {/* Row 1 — status pill + agent name + timestamp */}
                <div className="flex items-center gap-2 flex-wrap">
                  <span
                    className={cn(
                      "inline-flex items-center gap-1 text-xs px-1.5 py-0.5 rounded border",
                      tone.bg,
                      tone.text,
                      tone.border,
                    )}
                  >
                    <ToneIcon className="size-3" />
                    {tone.label}
                  </span>
                  {row.agent_name && (
                    <span className="text-xs font-medium text-foreground">
                      {row.agent_name}
                    </span>
                  )}
                  {row.risk_level && (
                    <span className="text-xs text-muted-foreground uppercase tracking-wider">
                      {row.risk_level}
                    </span>
                  )}
                  <span className="text-xs text-muted-foreground ml-auto">
                    {formatTimestamp(row.decided_at || row.requested_at)}
                  </span>
                </div>

                {/* Row 2 — action description */}
                <div className="text-sm text-foreground leading-snug">
                  {row.action_description || "(no description)"}
                </div>

                {/* Row 3 — command (if present) */}
                {row.command && (
                  <pre className="text-xs font-mono bg-muted/40 border border-border rounded px-2 py-1.5 overflow-x-auto whitespace-pre-wrap break-all">
                    {row.command}
                  </pre>
                )}

                {/* Row 4 — decision meta */}
                {(row.decided_by || row.decision_source) && (
                  <div className="text-xs text-muted-foreground">
                    Decision: <span className="font-mono">{row.decided_by || "—"}</span>
                    {row.decision_source && (
                      <span className="ml-2">via {row.decision_source}</span>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Footer summary */}
      {!loading && rows.length > 0 && (
        <div className="text-xs text-muted-foreground pt-1">
          Showing {rows.length} {filter === "all" ? "" : `"${filter}" `}
          {rows.length === 1 ? "approval" : "approvals"}.
        </div>
      )}
    </div>
  );
}
