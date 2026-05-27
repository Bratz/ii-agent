"use client";

import React, { useState, useCallback, useEffect } from "react";
import {
  Activity,
  Clock,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  Loader2,
  Play,
  ChevronDown,
  ChevronRight,
  Timer,
  RefreshCw,
} from "lucide-react";
import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import { ScheduledTaskDefinition, ScheduledTaskRun } from "@/typings/agent";
import { cn } from "@/lib/utils";

dayjs.extend(relativeTime);

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

// â”€â”€ Types â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

interface TaskWithAgent extends ScheduledTaskDefinition {
  agent_name?: string;
}

interface SidebarMonitoringProps {
  /** List of agents (id + name) for cross-referencing */
  agents: { id: string; name: string }[];
  /** Auto-refresh interval in ms (0 = disabled) */
  refreshInterval?: number;
}

// â”€â”€ Status helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

function statusIcon(task: TaskWithAgent) {
  if (task.running_since) {
    return <Loader2 className="h-3 w-3 text-primary animate-spin" />;
  }
  if (!task.is_enabled) {
    return <Clock className="h-3 w-3 text-muted-foreground/50" />;
  }
  switch (task.last_run_status) {
    case "ok":
      return <CheckCircle2 className="h-3 w-3 text-success" />;
    case "error":
      return <XCircle className="h-3 w-3 text-danger" />;
    default:
      return <Clock className="h-3 w-3 text-warn" />;
  }
}

function statusLabel(task: TaskWithAgent): string {
  if (task.running_since) return "Running";
  if (!task.is_enabled) return "Disabled";
  if (!task.last_run_status) return "Pending";
  return task.last_run_status === "ok" ? "OK" : "Error";
}

function nextRunLabel(task: TaskWithAgent): string {
  if (!task.next_run_at) return "â€”";
  const next = dayjs(task.next_run_at);
  if (next.isBefore(dayjs())) return "Overdue";
  return next.fromNow();
}

// â”€â”€ Component â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export function SidebarMonitoring({ agents, refreshInterval = 30000 }: SidebarMonitoringProps) {
  const [tasks, setTasks] = useState<TaskWithAgent[]>([]);
  const [loading, setLoading] = useState(false);
  const [expandedTask, setExpandedTask] = useState<string | null>(null);
  const [runs, setRuns] = useState<Record<string, ScheduledTaskRun[]>>({});
  const [loadingRuns, setLoadingRuns] = useState<string | null>(null);

  // Fetch all tasks across all agents
  const fetchAllTasks = useCallback(async () => {
    if (agents.length === 0) return;
    setLoading(true);
    try {
      const allTasks: TaskWithAgent[] = [];
      // Fetch tasks for each agent in parallel
      const results = await Promise.allSettled(
        agents.map(async (agent) => {
          const res = await fetch(
            `${API_URL}/api/agents/${agent.id}/scheduled-tasks`
          );
          if (!res.ok) return [];
          const data = await res.json();
          return (data.scheduled_tasks || []).map((t: ScheduledTaskDefinition) => ({
            ...t,
            agent_name: agent.name,
          }));
        })
      );
      for (const result of results) {
        if (result.status === "fulfilled") {
          allTasks.push(...result.value);
        }
      }
      // Sort: running first, then by next_run_at
      allTasks.sort((a, b) => {
        if (a.running_since && !b.running_since) return -1;
        if (!a.running_since && b.running_since) return 1;
        if (a.next_run_at && b.next_run_at) {
          return new Date(a.next_run_at).getTime() - new Date(b.next_run_at).getTime();
        }
        return 0;
      });
      setTasks(allTasks);
    } catch (err) {
      console.error("Failed to fetch scheduled tasks:", err);
    } finally {
      setLoading(false);
    }
  }, [agents]);

  // Fetch run history for a specific task
  const fetchRunHistory = useCallback(async (agentId: string, taskId: string) => {
    setLoadingRuns(taskId);
    try {
      const res = await fetch(
        `${API_URL}/api/agents/${agentId}/scheduled-tasks/${taskId}/runs?limit=5`
      );
      if (res.ok) {
        const data = await res.json();
        setRuns((prev) => ({ ...prev, [taskId]: data.runs || [] }));
      }
    } catch (err) {
      console.error("Failed to fetch run history:", err);
    } finally {
      setLoadingRuns(null);
    }
  }, []);

  // Trigger a task immediately
  const triggerTask = useCallback(async (agentId: string, taskId: string) => {
    try {
      await fetch(
        `${API_URL}/api/agents/${agentId}/scheduled-tasks/${taskId}/run-now`,
        { method: "POST" }
      );
      // Refresh after trigger
      setTimeout(fetchAllTasks, 2000);
    } catch (err) {
      console.error("Failed to trigger task:", err);
    }
  }, [fetchAllTasks]);

  // Toggle expanded task (loads run history)
  const toggleExpand = (task: TaskWithAgent) => {
    if (expandedTask === task.id) {
      setExpandedTask(null);
    } else {
      setExpandedTask(task.id);
      if (!runs[task.id]) {
        fetchRunHistory(task.agent_id, task.id);
      }
    }
  };

  // Auto-refresh
  useEffect(() => {
    fetchAllTasks();
    if (refreshInterval > 0) {
      const interval = setInterval(fetchAllTasks, refreshInterval);
      return () => clearInterval(interval);
    }
  }, [fetchAllTasks, refreshInterval]);

  // Summary counts
  const enabledCount = tasks.filter((t) => t.is_enabled).length;
  const errorCount = tasks.filter((t) => t.last_run_status === "error").length;
  const runningCount = tasks.filter((t) => t.running_since).length;

  if (tasks.length === 0 && !loading) {
    return (
      <div className="p-2">
        <div className="flex items-center gap-2 px-2 py-2">
          <Activity className="h-3.5 w-3.5 text-muted-foreground" />
          <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
            Monitoring
          </span>
        </div>
        <div className="text-muted-foreground/50 text-xs px-2 py-3 text-center">
          No scheduled tasks configured
        </div>
      </div>
    );
  }

  return (
    <div className="p-2">
      {/* Section header */}
      <div className="flex items-center justify-between px-2 py-2">
        <div className="flex items-center gap-2">
          <Activity className="h-3.5 w-3.5 text-muted-foreground" />
          <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
            Monitoring
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          {/* Quick status badges */}
          {runningCount > 0 && (
            <span className="px-1.5 py-0.5 rounded-full bg-primary/20 text-primary text-[10px] font-medium">
              {runningCount} running
            </span>
          )}
          {errorCount > 0 && (
            <span className="px-1.5 py-0.5 rounded-full bg-danger/20 text-danger text-[10px] font-medium">
              {errorCount} errors
            </span>
          )}
          <button
            onClick={fetchAllTasks}
            className="p-0.5 rounded hover:bg-muted/50 text-muted-foreground transition-colors"
            title="Refresh"
          >
            <RefreshCw className={cn("h-3 w-3", loading && "animate-spin")} />
          </button>
        </div>
      </div>

      {loading && tasks.length === 0 ? (
        <div className="flex justify-center py-3">
          <Loader2 className="h-4 w-4 text-muted-foreground animate-spin" />
        </div>
      ) : (
        <div className="space-y-0.5">
          {tasks.map((task) => (
            <div key={task.id} className="rounded-lg">
              {/* Task row */}
              <div
                className={cn(
                  "flex items-center gap-2 px-2 py-1.5 rounded-md cursor-pointer",
                  "hover:bg-muted/30 transition-colors",
                  expandedTask === task.id && "bg-muted/20"
                )}
                onClick={() => toggleExpand(task)}
              >
                {/* Expand chevron */}
                {expandedTask === task.id ? (
                  <ChevronDown className="h-3 w-3 text-muted-foreground shrink-0" />
                ) : (
                  <ChevronRight className="h-3 w-3 text-muted-foreground shrink-0" />
                )}

                {/* Status icon */}
                {statusIcon(task)}

                {/* Task info */}
                <div className="flex-1 min-w-0">
                  <div className="text-xs font-medium text-foreground truncate">
                    {task.name}
                  </div>
                  <div className="text-[10px] text-muted-foreground truncate">
                    {task.agent_name} Â· {nextRunLabel(task)}
                  </div>
                </div>

                {/* Quick actions */}
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    triggerTask(task.agent_id, task.id);
                  }}
                  className="p-0.5 rounded hover:bg-primary/20 text-muted-foreground hover:text-primary transition-colors opacity-0 group-hover:opacity-100"
                  title="Run now"
                >
                  <Play className="h-3 w-3" />
                </button>
              </div>

              {/* Expanded: run history */}
              {expandedTask === task.id && (
                <div className="ml-5 pl-3 border-l border-border/50 pb-2">
                  {/* Task details */}
                  <div className="text-[10px] text-muted-foreground space-y-0.5 py-1">
                    <div className="flex items-center gap-1">
                      <Timer className="h-2.5 w-2.5" />
                      <span>{task.cron_expression} ({task.timezone})</span>
                    </div>
                    <div>Status: {statusLabel(task)}</div>
                    {task.last_run_at && (
                      <div>Last: {dayjs(task.last_run_at).fromNow()}</div>
                    )}
                    {task.consecutive_errors > 0 && (
                      <div className="text-danger flex items-center gap-1">
                        <AlertTriangle className="h-2.5 w-2.5" />
                        {task.consecutive_errors} consecutive errors
                      </div>
                    )}
                  </div>

                  {/* Run history */}
                  <div className="text-[10px] font-medium text-muted-foreground mt-1 mb-0.5">
                    Recent Runs
                  </div>
                  {loadingRuns === task.id ? (
                    <Loader2 className="h-3 w-3 text-muted-foreground animate-spin ml-2" />
                  ) : (runs[task.id] || []).length === 0 ? (
                    <div className="text-[10px] text-muted-foreground/50 ml-1">
                      No runs yet
                    </div>
                  ) : (
                    <div className="space-y-0.5">
                      {(runs[task.id] || []).map((run) => (
                        <div
                          key={run.id}
                          className="flex items-center gap-1.5 text-[10px] px-1 py-0.5 rounded hover:bg-muted/20"
                        >
                          {run.status === "ok" ? (
                            <CheckCircle2 className="h-2.5 w-2.5 text-success shrink-0" />
                          ) : (
                            <XCircle className="h-2.5 w-2.5 text-danger shrink-0" />
                          )}
                          <span className="text-muted-foreground">
                            {dayjs(run.started_at).format("MMM D HH:mm")}
                          </span>
                          {run.duration_ms && (
                            <span className="text-muted-foreground/60">
                              {run.duration_ms < 1000
                                ? `${run.duration_ms}ms`
                                : `${(run.duration_ms / 1000).toFixed(1)}s`}
                            </span>
                          )}
                          <span className="flex-1 truncate text-muted-foreground/80">
                            {run.result_summary || run.error_message || "â€”"}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
