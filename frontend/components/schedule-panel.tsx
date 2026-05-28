"use client";

/**
 * SchedulePanel — workbench tab listing scheduled (cron) tasks across all
 * agents in the current office. Replaces the old "Tasks" tab whose
 * board-checkbox UI is now folded into the Files tab > Board section.
 *
 * Data flow: fetches /api/agents/{id}/scheduled-tasks per office agent
 * in parallel (matches AgentLibraryView pattern); flattens into one list
 * sorted by next_run_at then by name.
 *
 * Each row shows: agent owner, task name, cron preset label, status dot,
 * next-run timestamp, last-run summary. No edit affordances here — that
 * lives in the AgentForm modal where the task was created. This panel
 * is read-only "what's scheduled across this team".
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Clock, Loader2, Calendar, CheckCircle, XCircle, AlertCircle, Pause,
} from "lucide-react";
import { cn } from "@/lib/utils";
import {
  type ScheduledTaskDefinition,
  type AgentDefinition,
  CRON_PRESETS,
} from "@/typings/agent";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

function cronToHuman(expr: string): string {
  const preset = CRON_PRESETS.find((p) => p.value === expr);
  return preset ? preset.label : expr;
}

function fmtRelative(iso?: string): string {
  if (!iso) return "—";
  try {
    const ms = new Date(iso).getTime() - Date.now();
    const abs = Math.abs(ms);
    const fwd = ms >= 0;
    const m = Math.round(abs / 60_000);
    if (m < 60) return fwd ? `in ${m}m` : `${m}m ago`;
    const h = Math.round(m / 60);
    if (h < 24) return fwd ? `in ${h}h` : `${h}h ago`;
    const d = Math.round(h / 24);
    return fwd ? `in ${d}d` : `${d}d ago`;
  } catch {
    return "—";
  }
}

interface ScheduledTaskWithOwner extends ScheduledTaskDefinition {
  owner_name: string;
  owner_emoji?: string;
}

interface SchedulePanelProps {
  deviceId: string;
  officeSlug: string;
  /** The office's roster — agent UUIDs to fetch tasks for. */
  agentIds: string[];
}

export default function SchedulePanel({
  deviceId,
  officeSlug,
  agentIds,
}: SchedulePanelProps) {
  const [agentsById, setAgentsById] = useState<Record<string, AgentDefinition>>({});
  const [tasks, setTasks] = useState<ScheduledTaskWithOwner[]>([]);
  const [loading, setLoading] = useState(true);

  const fetchAll = useCallback(async () => {
    if (!deviceId || !agentIds.length) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      // First fetch agent identities (for owner display name + emoji)
      const agentsRes = await fetch(
        `${API_URL}/api/agents?owner_id=${encodeURIComponent(deviceId)}`,
      );
      const agentsData = agentsRes.ok ? await agentsRes.json() : { agents: [] };
      const map: Record<string, AgentDefinition> = {};
      (agentsData.agents || []).forEach((a: AgentDefinition) => { map[a.id] = a; });
      setAgentsById(map);

      // Then fan out scheduled-task fetches in parallel
      const results = await Promise.allSettled(
        agentIds.map((aid) =>
          fetch(`${API_URL}/api/agents/${aid}/scheduled-tasks`).then(
            (r) => (r.ok ? r.json() : { scheduled_tasks: [] }),
          ),
        ),
      );
      const flat: ScheduledTaskWithOwner[] = [];
      results.forEach((res, i) => {
        if (res.status !== "fulfilled") return;
        const aid = agentIds[i];
        const owner = map[aid];
        const ownerName = owner?.identity?.name || owner?.name || aid.slice(0, 8);
        const ownerEmoji = owner?.identity?.emoji;
        for (const t of (res.value?.scheduled_tasks || []) as ScheduledTaskDefinition[]) {
          flat.push({ ...t, owner_name: ownerName, owner_emoji: ownerEmoji });
        }
      });
      // Sort: enabled first, then by next_run_at ascending, then by name
      flat.sort((a, b) => {
        if (a.is_enabled !== b.is_enabled) return a.is_enabled ? -1 : 1;
        const ax = a.next_run_at ? new Date(a.next_run_at).getTime() : Infinity;
        const bx = b.next_run_at ? new Date(b.next_run_at).getTime() : Infinity;
        if (ax !== bx) return ax - bx;
        return a.name.localeCompare(b.name);
      });
      setTasks(flat);
    } finally {
      setLoading(false);
    }
  }, [deviceId, agentIds.join(",")]);  // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { fetchAll(); }, [fetchAll]);

  const summary = useMemo(() => {
    const enabled = tasks.filter((t) => t.is_enabled).length;
    const errored = tasks.filter((t) => t.last_run_status === "error").length;
    return { total: tasks.length, enabled, errored };
  }, [tasks]);

  return (
    <div className="p-3 space-y-3">
      {/* Header */}
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-medium uppercase tracking-wider text-muted-foreground flex items-center gap-1.5">
          <Calendar className="size-3.5" />
          Scheduled
          <span className="ml-1 text-[10px] font-mono normal-case tracking-normal text-muted-foreground/60">
            {summary.enabled}/{summary.total}
            {summary.errored > 0 && (
              <span className="ml-1 text-danger">· {summary.errored} err</span>
            )}
          </span>
        </h3>
      </div>

      {/* Body */}
      {loading ? (
        <div className="flex justify-center py-8">
          <Loader2 className="size-5 animate-spin text-muted-foreground" />
        </div>
      ) : tasks.length === 0 ? (
        <div className="text-center py-8 text-xs text-muted-foreground italic">
          <Clock className="size-8 mx-auto mb-2 opacity-30" />
          No scheduled tasks across this office's agents.
          <p className="mt-1 text-muted-foreground/60 not-italic">
            Add one via Agent â†’ Edit â†’ Tools & Skills â†’ Scheduled Tasks.
          </p>
        </div>
      ) : (
        <div className="space-y-1.5">
          {tasks.map((t) => (
            <div
              key={`${t.agent_id}:${t.id}`}
              className={cn(
                "p-2 rounded border bg-card transition-colors",
                t.is_enabled
                  ? "border-border/70 hover:border-border"
                  : "border-border/30 opacity-70",
              )}
            >
              <div className="flex items-start gap-2">
                <StatusDot status={t.last_run_status} enabled={t.is_enabled} />
                <div className="flex-1 min-w-0">
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="text-xs font-medium text-foreground truncate" title={t.name}>
                      {t.name}
                    </span>
                    <span className="text-[10px] font-mono text-muted-foreground/70 flex-shrink-0">
                      {cronToHuman(t.cron_expression)}
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 mt-0.5 text-[10px] text-muted-foreground/80">
                    <span>{t.owner_emoji} {t.owner_name}</span>
                    <span>·</span>
                    <span title={t.next_run_at}>next {fmtRelative(t.next_run_at)}</span>
                    {t.last_run_at && (
                      <>
                        <span>·</span>
                        <span title={t.last_run_at}>last {fmtRelative(t.last_run_at)}</span>
                      </>
                    )}
                    {t.consecutive_errors > 0 && (
                      <span className="text-danger">· {t.consecutive_errors} consec err</span>
                    )}
                  </div>
                  {t.description && (
                    <p className="text-[10px] text-muted-foreground/70 mt-0.5 line-clamp-2">
                      {t.description}
                    </p>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function StatusDot({
  status, enabled,
}: {
  status?: "ok" | "error" | "skipped";
  enabled: boolean;
}) {
  if (!enabled) return <Pause className="size-3.5 text-muted-foreground/40 flex-shrink-0 mt-0.5" />;
  if (status === "ok") return <CheckCircle className="size-3.5 text-success flex-shrink-0 mt-0.5" />;
  if (status === "error") return <XCircle className="size-3.5 text-danger flex-shrink-0 mt-0.5" />;
  if (status === "skipped") return <AlertCircle className="size-3.5 text-warn flex-shrink-0 mt-0.5" />;
  return <Clock className="size-3.5 text-muted-foreground/60 flex-shrink-0 mt-0.5" />;
}
