"use client";

import React, { useState } from "react";
import { Clock, ChevronDown, Circle, X as XIcon } from "lucide-react";
import {
  ScheduledTaskDefinition,
  CreateScheduledTaskRequest,
  CRON_PRESETS,
} from "@/typings/agent";

// â”€â”€ Timezone options â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
const TIMEZONES = [
  "UTC",
  "America/New_York",
  "America/Chicago",
  "America/Denver",
  "America/Los_Angeles",
  "Europe/London",
  "Europe/Berlin",
  "Asia/Kolkata",
  "Asia/Tokyo",
  "Asia/Shanghai",
  "Australia/Sydney",
];

// â”€â”€ Task templates â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
const TASK_TEMPLATES: Record<string, { name: string; instruction: string; cron: string }> = {
  compliance_check: {
    name: "Daily Compliance Check",
    instruction:
      "Review all flagged transactions from the last 24 hours for AML compliance. " +
      "Report any suspicious patterns, high-value transfers, or policy violations. " +
      "Generate a summary with risk scores.",
    cron: "0 9 * * 1-5",
  },
  balance_monitor: {
    name: "Balance Monitor",
    instruction:
      "Check all monitored account balances and compare against their configured thresholds. " +
      "Alert if any account is below minimum balance or shows unusual activity.",
    cron: "0 */4 * * *",
  },
  weekly_report: {
    name: "Weekly Summary Report",
    instruction:
      "Generate a weekly summary report covering: total transactions processed, " +
      "error rates, system health metrics, and key business KPIs. Format as a " +
      "structured markdown report with tables.",
    cron: "0 8 * * 1",
  },
};

interface ScheduledTasksEditorProps {
  tasks: ScheduledTaskDefinition[];
  onTasksChange: (tasks: ScheduledTaskDefinition[]) => void;
}

interface EditingTask {
  name: string;
  description: string;
  cron_expression: string;
  timezone: string;
  instruction: string;
  delete_after_run: boolean;
}

const EMPTY_TASK: EditingTask = {
  name: "",
  description: "",
  cron_expression: "",
  timezone: "UTC",
  instruction: "",
  delete_after_run: false,
};

export function ScheduledTasksEditor({
  tasks,
  onTasksChange,
}: ScheduledTasksEditorProps) {
  const [expanded, setExpanded] = useState(tasks.length > 0);
  const [editing, setEditing] = useState<EditingTask | null>(null);
  const [editingIndex, setEditingIndex] = useState<number | null>(null);

  const startNew = () => {
    setEditing({ ...EMPTY_TASK });
    setEditingIndex(null);
  };

  const startEdit = (idx: number) => {
    const t = tasks[idx];
    setEditing({
      name: t.name,
      description: t.description || "",
      cron_expression: t.cron_expression,
      timezone: t.timezone || "UTC",
      instruction: t.instruction,
      delete_after_run: t.delete_after_run,
    });
    setEditingIndex(idx);
  };

  const applyTemplate = (key: string) => {
    const tpl = TASK_TEMPLATES[key];
    if (!tpl || !editing) return;
    setEditing({
      ...editing,
      name: tpl.name,
      instruction: tpl.instruction,
      cron_expression: tpl.cron,
    });
  };

  const saveTask = () => {
    if (!editing || !editing.name.trim() || !editing.cron_expression.trim() || !editing.instruction.trim()) return;

    const taskData: Partial<ScheduledTaskDefinition> = {
      name: editing.name.trim(),
      description: editing.description.trim() || undefined,
      cron_expression: editing.cron_expression.trim(),
      timezone: editing.timezone,
      instruction: editing.instruction.trim(),
      delete_after_run: editing.delete_after_run,
      is_enabled: true,
      consecutive_errors: 0,
    };

    if (editingIndex !== null) {
      // Update existing
      const updated = [...tasks];
      updated[editingIndex] = { ...updated[editingIndex], ...taskData };
      onTasksChange(updated);
    } else {
      // Add new (temporary ID for local state â€” real ID comes from backend)
      const newTask: ScheduledTaskDefinition = {
        id: `temp-${Date.now()}`,
        agent_id: "",
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
        ...taskData,
      } as ScheduledTaskDefinition;
      onTasksChange([...tasks, newTask]);
    }

    setEditing(null);
    setEditingIndex(null);
  };

  const removeTask = (idx: number) => {
    const updated = tasks.filter((_, i) => i !== idx);
    onTasksChange(updated);
  };

  const toggleTask = (idx: number) => {
    const updated = [...tasks];
    updated[idx] = { ...updated[idx], is_enabled: !updated[idx].is_enabled };
    onTasksChange(updated);
  };

  const cronToHuman = (expr: string): string => {
    const preset = CRON_PRESETS.find((p) => p.expression === expr);
    if (preset) return preset.label;
    return expr;
  };

  const statusColor = (status?: string) => {
    if (status === "ok") return "text-success";
    if (status === "error") return "text-danger";
    return "text-muted-foreground/50";
  };

  const statusDot = (status?: string) => {
    if (status === "ok") return <Circle className="size-3 fill-success text-success" />;
    if (status === "error") return <Circle className="size-3 fill-danger text-danger" />;
    return <Circle className="size-3 text-muted-foreground/50" />;
  };

  return (
    <div className="space-y-3">
      <button
        type="button"
        onClick={() => setExpanded(!expanded)}
        className="flex items-center gap-2 text-sm font-medium text-muted-foreground
                   hover:text-foreground transition-colors w-full text-left"
      >
        <Clock className="size-4" />
        <span>Scheduled Tasks</span>
        {tasks.length > 0 && (
          <span className="text-xs text-primary/70 ml-auto mr-2">
            {tasks.filter((t) => t.is_enabled).length} active
          </span>
        )}
        <ChevronDown
          className={`size-4 transition-transform ${expanded ? "rotate-180" : ""}`}
        />
      </button>

      {expanded && (
        <div className="space-y-3 border-l-2 border-primary/20 ml-2 pl-4 pt-2">
          {/* Task list */}
          {tasks.map((task, idx) => (
            <div
              key={task.id || idx}
              className={`rounded-lg border p-3 space-y-1 transition-colors ${
                task.is_enabled
                  ? "border-border bg-muted/20"
                  : "border-border/30 bg-muted/10 opacity-60"
              }`}
            >
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2 min-w-0">
                  <span title={task.last_run_status || "never run"}>
                    {statusDot(task.last_run_status)}
                  </span>
                  <span className="text-sm font-medium text-foreground truncate">
                    {task.name}
                  </span>
                </div>
                <div className="flex items-center gap-1 flex-shrink-0">
                  <button
                    type="button"
                    onClick={() => toggleTask(idx)}
                    className={`px-2 py-0.5 text-xs rounded border transition-colors ${
                      task.is_enabled
                        ? "border-success/30 bg-success/10 text-success"
                        : "border-border/30 text-muted-foreground"
                    }`}
                  >
                    {task.is_enabled ? "On" : "Off"}
                  </button>
                  <button
                    type="button"
                    onClick={() => startEdit(idx)}
                    className="px-2 py-0.5 text-xs text-muted-foreground hover:text-foreground transition-colors"
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    onClick={() => removeTask(idx)}
                    className="px-1 py-0.5 text-muted-foreground hover:text-destructive transition-colors"
                  >
                    <XIcon className="size-3.5" />
                  </button>
                </div>
              </div>
              <div className="flex gap-2 flex-wrap text-xs text-muted-foreground">
                <span className="px-2 py-0.5 rounded-full bg-muted/50">
                  {cronToHuman(task.cron_expression)}
                </span>
                {task.next_run_at && (
                  <span>
                    Next: {new Date(task.next_run_at).toLocaleString()}
                  </span>
                )}
                {task.last_run_at && (
                  <span className={statusColor(task.last_run_status)}>
                    Last: {new Date(task.last_run_at).toLocaleString()}
                    {task.last_duration_ms != null && ` (${task.last_duration_ms}ms)`}
                  </span>
                )}
                {task.consecutive_errors > 0 && (
                  <span className="text-danger">
                    {task.consecutive_errors} error{task.consecutive_errors !== 1 ? "s" : ""}
                  </span>
                )}
              </div>
              {task.last_error && task.last_run_status === "error" && (
                <details className="text-xs">
                  <summary className="text-danger cursor-pointer">Show error</summary>
                  <pre className="mt-1 p-2 rounded bg-danger/10 text-danger overflow-x-auto whitespace-pre-wrap text-xs">
                    {task.last_error}
                  </pre>
                </details>
              )}
            </div>
          ))}

          {/* Inline editor form */}
          {editing ? (
            <div className="rounded-lg border border-primary/30 bg-muted/20 p-4 space-y-3">
              <h4 className="text-sm font-medium text-foreground">
                {editingIndex !== null ? "Edit Task" : "New Scheduled Task"}
              </h4>

              {/* Templates (only for new tasks) */}
              {editingIndex === null && (
                <div className="flex gap-2 flex-wrap">
                  <span className="text-xs text-muted-foreground/60 self-center">Templates:</span>
                  {Object.entries(TASK_TEMPLATES).map(([key, tpl]) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => applyTemplate(key)}
                      className="px-2 py-1 text-xs rounded border border-border
                                 text-muted-foreground hover:text-foreground hover:border-border
                                 hover:bg-muted/30 transition-colors"
                    >
                      {tpl.name}
                    </button>
                  ))}
                </div>
              )}

              {/* Name */}
              <input
                value={editing.name}
                onChange={(e) => setEditing({ ...editing, name: e.target.value })}
                placeholder="Task name"
                className="w-full px-3 py-2 rounded-lg border border-border
                           bg-muted/30 text-sm text-foreground placeholder-muted-foreground
                           focus:outline-none focus:ring-2 focus:ring-ring transition-colors"
              />

              {/* Description */}
              <input
                value={editing.description}
                onChange={(e) => setEditing({ ...editing, description: e.target.value })}
                placeholder="Description (optional)"
                className="w-full px-3 py-1.5 rounded-lg border border-border
                           bg-muted/20 text-xs text-foreground placeholder-muted-foreground/40
                           focus:outline-none focus:ring-1 focus:ring-ring transition-colors"
              />

              {/* Cron expression + presets */}
              <div className="space-y-2">
                <div className="flex gap-2 items-center">
                  <input
                    value={editing.cron_expression}
                    onChange={(e) =>
                      setEditing({ ...editing, cron_expression: e.target.value })
                    }
                    placeholder="Cron expression (e.g. 0 9 * * 1-5)"
                    className="flex-1 px-3 py-2 rounded-lg border border-border
                               bg-muted/30 text-sm text-foreground placeholder-muted-foreground
                               font-mono focus:outline-none focus:ring-2 focus:ring-ring
                               transition-colors"
                  />
                  <select
                    value={editing.timezone}
                    onChange={(e) => setEditing({ ...editing, timezone: e.target.value })}
                    className="px-3 py-2 rounded-lg border border-border
                               bg-background text-xs text-foreground
                               focus:outline-none focus:ring-2 focus:ring-ring transition-colors
                               [&_option]:bg-background [&_option]:text-foreground"
                  >
                    {TIMEZONES.map((tz) => (
                      <option key={tz} value={tz}>
                        {tz}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="flex gap-1.5 flex-wrap">
                  {CRON_PRESETS.map((preset) => (
                    <button
                      key={preset.expression}
                      type="button"
                      onClick={() =>
                        setEditing({ ...editing, cron_expression: preset.expression })
                      }
                      className={`px-2 py-0.5 text-xs rounded border transition-colors ${
                        editing.cron_expression === preset.expression
                          ? "border-primary bg-primary/20 text-primary"
                          : "border-border text-muted-foreground hover:border-border hover:text-foreground"
                      }`}
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* Instruction textarea */}
              <textarea
                value={editing.instruction}
                onChange={(e) => setEditing({ ...editing, instruction: e.target.value })}
                placeholder="Instructions for the agent to execute on each scheduled run..."
                rows={5}
                className="w-full px-3 py-2 rounded-lg border border-border
                           bg-muted/30 text-sm text-foreground placeholder-muted-foreground
                           focus:outline-none focus:ring-2 focus:ring-ring transition-colors
                           font-mono resize-y"
              />

              {/* One-shot toggle */}
              <label className="flex items-center gap-2 cursor-pointer text-xs">
                <input
                  type="checkbox"
                  checked={editing.delete_after_run}
                  onChange={(e) =>
                    setEditing({ ...editing, delete_after_run: e.target.checked })
                  }
                  className="rounded border-border bg-muted/30 text-primary
                             focus:ring-ring h-3.5 w-3.5"
                />
                <span className="text-muted-foreground">
                  One-shot (disable after first successful run)
                </span>
              </label>

              {/* Actions */}
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => {
                    setEditing(null);
                    setEditingIndex(null);
                  }}
                  className="px-4 py-1.5 text-xs text-muted-foreground hover:text-foreground
                             transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={saveTask}
                  disabled={
                    !editing.name.trim() ||
                    !editing.cron_expression.trim() ||
                    !editing.instruction.trim()
                  }
                  className="px-4 py-1.5 text-xs rounded-lg bg-primary text-primary-foreground
                             hover:bg-primary/90 disabled:opacity-40 disabled:cursor-not-allowed
                             transition-colors font-medium"
                >
                  {editingIndex !== null ? "Save" : "Add Task"}
                </button>
              </div>
            </div>
          ) : (
            <button
              type="button"
              onClick={startNew}
              className="w-full py-2 text-xs text-muted-foreground hover:text-foreground
                         border border-dashed border-border hover:border-border
                         rounded-lg transition-colors"
            >
              + Add Scheduled Task
            </button>
          )}
        </div>
      )}
    </div>
  );
}
