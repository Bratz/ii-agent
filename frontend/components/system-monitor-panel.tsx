"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Cpu,
  HardDrive,
  Database,
  Wifi,
  WifiOff,
  Users,
  Clock,
  RefreshCw,
  AlertTriangle,
  Loader2,
} from "lucide-react";
import { cn } from "@/lib/utils";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";
const REFRESH_INTERVAL_MS = 60_000;

// â”€â”€ Types â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

interface SystemMetrics {
  cpu: number | null;
  memory: number | null;
  disk: number | null;
  networkOk: boolean | null;
  activeAgents: number | null;
  lastActivity: string | null;
}

interface SystemMonitorPanelProps {
  officeSlug: string;
  deviceId: string;
}

// â”€â”€ Helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

function usageColor(value: number | null): string {
  if (value === null) return "bg-muted-foreground/30";
  if (value < 60) return "bg-success";
  if (value <= 80) return "bg-warn";
  return "bg-danger";
}

function usageTextColor(value: number | null): string {
  if (value === null) return "text-muted-foreground";
  if (value < 60) return "text-success";
  if (value <= 80) return "text-warn";
  return "text-danger";
}

function formatSecondsAgo(ms: number): string {
  const seconds = Math.floor(ms / 1000);
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  return `${Math.floor(minutes / 60)}h ago`;
}

function parseMetricsFromBoard(board: Record<string, unknown>): Partial<SystemMetrics> {
  const metrics: Partial<SystemMetrics> = {};

  // Try to extract metrics from a board response â€” keys vary by backend version
  const raw = (board as Record<string, unknown>) || {};

  if (typeof raw.cpu === "number") metrics.cpu = raw.cpu;
  if (typeof raw.cpu_usage === "number") metrics.cpu = raw.cpu_usage;

  if (typeof raw.memory === "number") metrics.memory = raw.memory;
  if (typeof raw.memory_usage === "number") metrics.memory = raw.memory_usage;
  if (typeof raw.mem === "number") metrics.memory = raw.mem;

  if (typeof raw.disk === "number") metrics.disk = raw.disk;
  if (typeof raw.disk_usage === "number") metrics.disk = raw.disk_usage;

  if (typeof raw.network === "string") {
    metrics.networkOk = raw.network === "ok" || raw.network === "up" || raw.network === "connected";
  }
  if (typeof raw.network_status === "string") {
    metrics.networkOk =
      raw.network_status === "ok" ||
      raw.network_status === "up" ||
      raw.network_status === "connected";
  }

  if (typeof raw.active_agents === "number") metrics.activeAgents = raw.active_agents;
  if (typeof raw.agents_count === "number") metrics.activeAgents = raw.agents_count;
  if (Array.isArray(raw.agents)) metrics.activeAgents = raw.agents.length;

  if (typeof raw.last_activity === "string") metrics.lastActivity = raw.last_activity;
  if (typeof raw.updated_at === "string") metrics.lastActivity = raw.updated_at;

  return metrics;
}

// â”€â”€ Component â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export function SystemMonitorPanel({ officeSlug, deviceId }: SystemMonitorPanelProps) {
  const [metrics, setMetrics] = useState<SystemMetrics>({
    cpu: null,
    memory: null,
    disk: null,
    networkOk: null,
    activeAgents: null,
    lastActivity: null,
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastChecked, setLastChecked] = useState<number>(Date.now());
  const [now, setNow] = useState<number>(Date.now());
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const tickRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // Tick every second to update "last checked" display
  useEffect(() => {
    tickRef.current = setInterval(() => setNow(Date.now()), 1000);
    return () => {
      if (tickRef.current) clearInterval(tickRef.current);
    };
  }, []);

  const fetchMetrics = useCallback(async () => {
    setError(null);

    try {
      // Primary: dedicated health endpoint
      const healthRes = await fetch(
        `${API_URL}/api/office-health?device_id=${encodeURIComponent(deviceId)}&office_slug=${encodeURIComponent(officeSlug)}`
      );

      if (healthRes.ok) {
        const data = await healthRes.json();
        setMetrics({
          cpu: data.cpu ?? data.cpu_usage ?? null,
          memory: data.memory ?? data.memory_usage ?? null,
          disk: data.disk ?? data.disk_usage ?? null,
          networkOk:
            data.network_ok ??
            (typeof data.network_status === "string"
              ? data.network_status.toLowerCase() === "ok" || data.network_status.toLowerCase() === "up"
              : typeof data.network === "string"
                ? data.network === "ok" || data.network === "up"
                : null),
          activeAgents: data.active_agents ?? data.agents_count ?? null,
          lastActivity: data.last_activity ?? data.updated_at ?? null,
        });
        setLastChecked(Date.now());
        setLoading(false);
        return;
      }
    } catch {
      // health endpoint not available â€” fall through to board fallback
    }

    try {
      // Fallback: parse from the office board endpoint
      const boardRes = await fetch(
        `${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${encodeURIComponent(officeSlug)}/board`
      );

      if (boardRes.ok) {
        const board = await boardRes.json();
        const parsed = parseMetricsFromBoard(board);
        setMetrics((prev) => ({
          cpu: parsed.cpu ?? prev.cpu,
          memory: parsed.memory ?? prev.memory,
          disk: parsed.disk ?? prev.disk,
          networkOk: parsed.networkOk ?? prev.networkOk,
          activeAgents: parsed.activeAgents ?? prev.activeAgents,
          lastActivity: parsed.lastActivity ?? prev.lastActivity,
        }));
        setLastChecked(Date.now());
        setLoading(false);
        return;
      }
    } catch {
      // board endpoint also failed
    }

    setError("Unable to reach system monitor endpoints");
    setLoading(false);
    setLastChecked(Date.now());
  }, [deviceId, officeSlug]);

  // Initial fetch + polling
  useEffect(() => {
    fetchMetrics();
    intervalRef.current = setInterval(fetchMetrics, REFRESH_INTERVAL_MS);
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [fetchMetrics]);

  const timeSinceCheck = useMemo(() => now - lastChecked, [now, lastChecked]);

  // â”€â”€ Metric card renderer â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  function MetricCard({
    icon: Icon,
    label,
    value,
    unit,
    percent,
    statusColor,
  }: {
    icon: React.ComponentType<{ className?: string }>;
    label: string;
    value: string;
    unit?: string;
    percent?: number | null;
    statusColor?: string;
  }) {
    return (
      <div
        className={cn(
          "flex items-center gap-2.5 px-3 py-2 rounded-lg",
          "bg-card",
          "border border-border",
          "transition-all hover:border-border"
        )}
      >
        {/* Icon */}
        <div
          className={cn(
            "flex-shrink-0 w-7 h-7 rounded flex items-center justify-center",
            "bg-muted border border-border"
          )}
        >
          <Icon className="size-3.5 text-muted-foreground" />
        </div>

        {/* Content */}
        <div className="flex-1 min-w-0">
          <div className="text-[10px] uppercase tracking-wider text-muted-foreground leading-none mb-1">
            {label}
          </div>
          <div className="flex items-baseline gap-1">
            <span
              className={cn(
                "text-sm font-semibold leading-none",
                statusColor || "text-foreground"
              )}
            >
              {value}
            </span>
            {unit && (
              <span className="text-[10px] text-muted-foreground">{unit}</span>
            )}
          </div>
        </div>

        {/* Indicator bar for percentage values */}
        {percent !== undefined && percent !== null && (
          <div className="flex-shrink-0 w-10">
            <div className="w-full h-1.5 rounded-full bg-muted overflow-hidden">
              <div
                className={cn("h-full rounded-full transition-all duration-500", usageColor(percent))}
                style={{ width: `${Math.min(100, Math.max(0, percent))}%` }}
              />
            </div>
          </div>
        )}
      </div>
    );
  }

  // â”€â”€ Render â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  return (
    <div
      className={cn(
        "w-full rounded-lg overflow-hidden",
        "bg-card",
        "border border-border",
        "shadow-lg"
      )}
    >
      {/* Header */}
      <div
        className={cn(
          "flex items-center justify-between px-3 py-2.5",
          "border-b border-border",
          "bg-muted"
        )}
      >
        <div className="flex items-center gap-2">
          <div className="w-1.5 h-1.5 rounded-full bg-success animate-pulse" />
          <span className="text-xs font-semibold text-foreground uppercase tracking-wider">
            System Monitor
          </span>
        </div>
        <button
          onClick={() => {
            setLoading(true);
            fetchMetrics();
          }}
          className={cn(
            "p-1 rounded transition-all cursor-pointer",
            "hover:bg-muted text-muted-foreground hover:text-foreground"
          )}
          title="Refresh now"
        >
          <RefreshCw className={cn("size-3", loading && "animate-spin")} />
        </button>
      </div>

      {/* Body */}
      <div className="p-2 space-y-1.5">
        {loading && metrics.cpu === null ? (
          <div className="flex items-center justify-center py-6">
            <Loader2 className="size-5 text-muted-foreground animate-spin" />
          </div>
        ) : error && metrics.cpu === null ? (
          <div className="flex flex-col items-center justify-center py-4 gap-2">
            <AlertTriangle className="size-5 text-warn/70" />
            <span className="text-xs text-muted-foreground text-center px-2">
              {error}
            </span>
          </div>
        ) : (
          <>
            {/* CPU */}
            <MetricCard
              icon={Cpu}
              label="CPU"
              value={metrics.cpu !== null ? `${metrics.cpu.toFixed(1)}` : "--"}
              unit="%"
              percent={metrics.cpu}
              statusColor={usageTextColor(metrics.cpu)}
            />

            {/* Memory */}
            <MetricCard
              icon={Database}
              label="Memory"
              value={metrics.memory !== null ? `${metrics.memory.toFixed(1)}` : "--"}
              unit="%"
              percent={metrics.memory}
              statusColor={usageTextColor(metrics.memory)}
            />

            {/* Disk */}
            <MetricCard
              icon={HardDrive}
              label="Disk"
              value={metrics.disk !== null ? `${metrics.disk.toFixed(1)}` : "--"}
              unit="%"
              percent={metrics.disk}
              statusColor={usageTextColor(metrics.disk)}
            />

            {/* Network */}
            <MetricCard
              icon={metrics.networkOk === false ? WifiOff : Wifi}
              label="Network"
              value={
                metrics.networkOk === null
                  ? "--"
                  : metrics.networkOk
                    ? "OK"
                    : "DOWN"
              }
              statusColor={
                metrics.networkOk === null
                  ? "text-muted-foreground"
                  : metrics.networkOk
                    ? "text-success"
                    : "text-danger"
              }
            />

            {/* Active Agents */}
            <MetricCard
              icon={Users}
              label="Active Agents"
              value={
                metrics.activeAgents !== null
                  ? `${metrics.activeAgents}`
                  : "--"
              }
              statusColor="text-foreground"
            />

            {/* Last Activity */}
            <MetricCard
              icon={Clock}
              label="Last Activity"
              value={
                metrics.lastActivity
                  ? new Date(metrics.lastActivity).toLocaleTimeString([], {
                      hour: "2-digit",
                      minute: "2-digit",
                    })
                  : "--"
              }
              statusColor="text-foreground"
            />
          </>
        )}
      </div>

      {/* Footer */}
      <div
        className={cn(
          "px-3 py-2 border-t border-border",
          "bg-muted",
          "flex items-center justify-between"
        )}
      >
        <span className="text-[10px] text-muted-foreground">
          Last checked: {formatSecondsAgo(timeSinceCheck)}
        </span>
        <span className="text-[10px] text-muted-foreground">
          60s auto
        </span>
      </div>
    </div>
  );
}

export default SystemMonitorPanel;
