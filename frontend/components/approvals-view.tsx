"use client";

/**
 * Approvals — full-width main-content view (home page LHS menu entry).
 *
 * Cross-office audit feed of every `request_approval` invocation for this
 * device, grouped by agent. Each agent section is collapsible. Within a
 * section, rows are sorted newest-first and carry status pill + office
 * pill + decision metadata.
 *
 * Data source: GET /api/approvals?device_id=X
 * Backing table: memory.approvals (migration 008)
 *
 * Surfaces banking design tokens only — no rainbow, no alpha panels.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ShieldCheck,
  ShieldX,
  Clock as ClockIcon,
  HelpCircle,
  Loader2,
  RefreshCw,
  ArrowLeft,
  ChevronDown,
  ChevronRight,
  Bot,
  Building2,
} from "lucide-react";
import Cookies from "js-cookie";

import { Button } from "@/components/ui/button";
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
  office_slug: string | null;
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

interface ApprovalsViewProps {
  onBack: () => void;
}

const STATUS_FILTERS: { key: "all" | ApprovalStatus; label: string }[] = [
  { key: "all", label: "All" },
  { key: "pending", label: "Pending" },
  { key: "approved", label: "Approved" },
  { key: "denied", label: "Denied" },
  { key: "timed_out", label: "Timed out" },
];

// Mirrors approvals-panel.tsx — kept as a free function so the workbench
// tab and this view stay visually identical.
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

function agentInitials(name: string | null): string {
  if (!name) return "?";
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase() || "")
    .join("") || "?";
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

export default function ApprovalsView({ onBack }: ApprovalsViewProps) {
  const [rows, setRows] = useState<ApprovalRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<"all" | ApprovalStatus>("all");
  const [collapsedAgents, setCollapsedAgents] = useState<Set<string>>(new Set());
  const deviceId = Cookies.get("device_id") || "";

  const fetchRows = useCallback(async () => {
    if (!deviceId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ device_id: deviceId });
      if (filter !== "all") qs.set("status", filter);
      const res = await fetch(`${API_URL}/api/approvals?${qs.toString()}`);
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
  }, [deviceId, filter]);

  useEffect(() => {
    fetchRows();
  }, [fetchRows]);

  // Group rows by agent (agent_id when present, else agent_name).
  const grouped = useMemo(() => {
    const map = new Map<string, { key: string; agentName: string; rows: ApprovalRow[] }>();
    rows.forEach((r) => {
      const key = r.agent_id || `name:${r.agent_name || "unknown"}`;
      const display = r.agent_name || "(unknown agent)";
      const existing = map.get(key);
      if (existing) {
        existing.rows.push(r);
      } else {
        map.set(key, { key, agentName: display, rows: [r] });
      }
    });
    // Sort agent groups by most-recent row's requested_at desc
    return Array.from(map.values()).sort((a, b) => {
      const aT = a.rows[0]?.requested_at || "";
      const bT = b.rows[0]?.requested_at || "";
      return bT.localeCompare(aT);
    });
  }, [rows]);

  const toggleAgent = (key: string) => {
    setCollapsedAgents((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  return (
    <div className="w-full max-w-6xl px-6 pt-20 pb-8 mx-auto">
      {/* Header */}
      <div className="flex items-center justify-between mb-6">
        <div className="flex items-center gap-3">
          <Button variant="ghost" size="icon" onClick={onBack} title="Back to chat">
            <ArrowLeft className="size-5" />
          </Button>
          <ShieldCheck className="size-6 text-foreground" aria-hidden="true" />
          <h1 className="text-2xl font-semibold text-foreground tracking-tight">
            Approvals
          </h1>
          <span className="text-sm text-muted-foreground ml-2">
            {rows.length} {rows.length === 1 ? "request" : "requests"} · {grouped.length}{" "}
            {grouped.length === 1 ? "agent" : "agents"}
          </span>
        </div>
        <Button
          onClick={fetchRows}
          variant="ghost"
          size="icon"
          disabled={loading}
          title="Refresh"
        >
          <RefreshCw className={cn("size-4", loading && "animate-spin")} />
        </Button>
      </div>

      {/* Filter row */}
      <div className="flex flex-wrap gap-1.5 mb-4">
        {STATUS_FILTERS.map((f) => {
          const isActive = filter === f.key;
          return (
            <button
              key={f.key}
              onClick={() => setFilter(f.key)}
              className={cn(
                "text-xs px-2.5 py-1 rounded border transition-colors",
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

      {/* Error banner */}
      {error && (
        <div className="text-sm text-danger bg-danger-bg border border-danger rounded px-3 py-2 mb-4">
          {error}
        </div>
      )}

      {/* Body */}
      {loading && rows.length === 0 ? (
        <div className="flex justify-center py-16">
          <Loader2 className="size-8 text-muted-foreground animate-spin" />
        </div>
      ) : grouped.length === 0 ? (
        <div className="text-center py-20 text-muted-foreground">
          <ShieldCheck className="size-12 mx-auto mb-3 opacity-30" />
          <p className="text-lg font-medium mb-1">No approvals yet</p>
          <p className="text-sm">
            When an agent calls <code className="text-xs font-mono px-1 py-0.5 bg-muted rounded">request_approval</code>,
            the request and your decision appear here.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {grouped.map((group) => {
            const isCollapsed = collapsedAgents.has(group.key);
            return (
              <section
                key={group.key}
                className="surface-1 rounded border border-border overflow-hidden"
              >
                {/* Agent header */}
                <button
                  onClick={() => toggleAgent(group.key)}
                  className={cn(
                    "w-full flex items-center gap-3 px-4 py-3",
                    "border-b border-border hover:bg-muted transition-colors text-left",
                  )}
                >
                  {/* Avatar — monochrome typographic initials, mirrors office tiles */}
                  <div className="w-9 h-9 rounded-full flex items-center justify-center flex-shrink-0 bg-muted border border-border text-foreground text-xs font-semibold">
                    {agentInitials(group.agentName)}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <Bot className="size-3.5 text-muted-foreground flex-shrink-0" />
                      <h2 className="text-base font-semibold text-foreground truncate">
                        {group.agentName}
                      </h2>
                    </div>
                    <p className="text-xs text-muted-foreground mt-0.5">
                      {group.rows.length}{" "}
                      {group.rows.length === 1 ? "request" : "requests"} ·{" "}
                      {new Set(group.rows.map((r) => r.office_slug).filter(Boolean)).size}{" "}
                      offices
                    </p>
                  </div>
                  {isCollapsed ? (
                    <ChevronRight className="size-4 text-muted-foreground" />
                  ) : (
                    <ChevronDown className="size-4 text-muted-foreground" />
                  )}
                </button>

                {/* Rows */}
                {!isCollapsed && (
                  <div className="divide-y divide-border">
                    {group.rows.map((row) => {
                      const tone = statusTone(row.status);
                      const ToneIcon = tone.Icon;
                      return (
                        <div key={row.id} className="px-4 py-3 space-y-2">
                          {/* Row 1 — status + office + risk + timestamp */}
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
                            {row.office_slug && (
                              <span className="inline-flex items-center gap-1 text-xs text-muted-foreground border border-border rounded px-1.5 py-0.5">
                                <Building2 className="size-3" />
                                {row.office_slug}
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
                              Decision:{" "}
                              <span className="font-mono">{row.decided_by || "—"}</span>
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
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
