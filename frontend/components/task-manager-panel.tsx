"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import {
  CheckCircle2,
  Circle,
  AlertTriangle,
  Plus,
  RefreshCw,
  ListTodo,
  Loader2,
  ChevronUp,
  ChevronDown,
  X,
} from "lucide-react";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

/* ------------------------------------------------------------------ */
/*  Types                                                              */
/* ------------------------------------------------------------------ */

type TaskStatus = "pending" | "in-progress" | "done" | "blocked";
type TaskPriority = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW" | null;

interface ParsedTask {
  id: string;
  text: string;
  status: TaskStatus;
  priority: TaskPriority;
  agent: string | null;
  /** The original line index in the markdown source */
  lineIndex: number;
  /** Whether it came from a checkbox line */
  isCheckbox: boolean;
}

interface TaskManagerPanelProps {
  deviceId: string;
  officeSlug: string;
}

/* ------------------------------------------------------------------ */
/*  Helpers                                                            */
/* ------------------------------------------------------------------ */

function detectPriority(text: string): TaskPriority {
  const upper = text.toUpperCase();
  if (upper.includes("CRITICAL")) return "CRITICAL";
  if (upper.includes("HIGH")) return "HIGH";
  if (upper.includes("MEDIUM")) return "MEDIUM";
  if (upper.includes("LOW")) return "LOW";
  return null;
}

function detectAgent(text: string): string | null {
  const match = text.match(/@(\w[\w.-]*)/);
  return match ? match[1] : null;
}

function detectStatus(text: string, checked: boolean | null): TaskStatus {
  if (checked === true) return "done";
  const lower = text.toLowerCase();
  if (lower.includes("blocked") || lower.includes("🔴")) return "blocked";
  if (
    lower.includes("in-progress") ||
    lower.includes("in progress") ||
    lower.includes("🔵") ||
    lower.includes("wip")
  )
    return "in-progress";
  if (lower.includes("done") || lower.includes("✅") || lower.includes("completed"))
    return "done";
  return "pending";
}

// Status dots use the semantic-tone tokens directly: pending = muted,
// in-progress = navy accent, done = success, blocked = danger. No
// hardcoded RGBA primitives.
const STATUS_COLORS: Record<TaskStatus, string> = {
  pending: "var(--color-text-meta)",
  "in-progress": "var(--color-navy)",
  done: "var(--color-success)",
  blocked: "var(--color-danger)",
};

// Priority pills use the semantic tone-bg / tone / tone-border pattern
// from Phase 14, mapped onto a 4-level severity scale. CRITICAL/HIGH
// share the danger tone (only the label distinguishes them); MEDIUM is
// warn; LOW is success. No bespoke RGBA primitives.
const PRIORITY_STYLES: Record<string, { bg: string; text: string; border: string }> = {
  CRITICAL: {
    bg: "var(--color-danger-bg)",
    text: "var(--color-danger)",
    border: "var(--color-danger)",
  },
  HIGH: {
    bg: "var(--color-danger-bg)",
    text: "var(--color-danger)",
    border: "var(--color-danger)",
  },
  MEDIUM: {
    bg: "var(--color-warn-bg)",
    text: "var(--color-warn)",
    border: "var(--color-warn)",
  },
  LOW: {
    bg: "var(--color-success-bg)",
    text: "var(--color-success)",
    border: "var(--color-success)",
  },
};

/* ------------------------------------------------------------------ */
/*  Markdown parser                                                    */
/* ------------------------------------------------------------------ */

function parseMarkdownTasks(md: string): ParsedTask[] {
  const lines = md.split("\n");
  const tasks: ParsedTask[] = [];
  let id = 0;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];

    // Checkbox list: - [ ] or - [x]
    const cbMatch = line.match(/^(\s*[-*])\s*\[([ xX])\]\s+(.+)/);
    if (cbMatch) {
      const checked = cbMatch[2].toLowerCase() === "x";
      const text = cbMatch[3].trim();
      tasks.push({
        id: `task-${id++}`,
        text,
        status: detectStatus(text, checked),
        priority: detectPriority(text),
        agent: detectAgent(text),
        lineIndex: i,
        isCheckbox: true,
      });
      continue;
    }

    // Numbered list: 1. Task description
    const numMatch = line.match(/^\s*(\d+)\.\s+(.+)/);
    if (numMatch) {
      const text = numMatch[2].trim();
      tasks.push({
        id: `task-${id++}`,
        text,
        status: detectStatus(text, null),
        priority: detectPriority(text),
        agent: detectAgent(text),
        lineIndex: i,
        isCheckbox: false,
      });
      continue;
    }

    // Table row: | # | ... | (skip header / separator rows)
    const tableMatch = line.match(/^\s*\|(.+)\|\s*$/);
    if (tableMatch) {
      const cells = tableMatch[1].split("|").map((c) => c.trim());
      // Skip separator rows (---) and header rows (first cell is #)
      if (cells.some((c) => /^-+$/.test(c))) continue;
      if (cells[0] === "#") continue;
      // Try to build a meaningful task from cells
      const combined = cells.filter(Boolean).join(" — ");
      if (combined.length > 2) {
        tasks.push({
          id: `task-${id++}`,
          text: combined,
          status: detectStatus(combined, null),
          priority: detectPriority(combined),
          agent: detectAgent(combined),
          lineIndex: i,
          isCheckbox: false,
        });
      }
    }
  }

  return tasks;
}

function toggleTaskInMarkdown(md: string, task: ParsedTask, newDone: boolean): string {
  const lines = md.split("\n");
  const line = lines[task.lineIndex];
  if (!line) return md;

  if (task.isCheckbox) {
    // Toggle [x] <-> [ ]
    lines[task.lineIndex] = newDone
      ? line.replace(/\[\s\]/, "[x]")
      : line.replace(/\[[xX]\]/, "[ ]");
  } else {
    // For numbered items, append/remove a ✅ marker
    if (newDone && !line.includes("✅")) {
      lines[task.lineIndex] = line.trimEnd() + " ✅";
    } else if (!newDone) {
      lines[task.lineIndex] = line.replace(/\s*✅/g, "");
    }
  }

  return lines.join("\n");
}

function addTaskToMarkdown(md: string, taskText: string): string {
  const lines = md.split("\n");

  // Find last checkbox line
  let lastCbIdx = -1;
  for (let i = lines.length - 1; i >= 0; i--) {
    if (/^\s*[-*]\s*\[[ xX]\]/.test(lines[i])) {
      lastCbIdx = i;
      break;
    }
  }
  if (lastCbIdx >= 0) {
    lines.splice(lastCbIdx + 1, 0, `- [ ] ${taskText}`);
    return lines.join("\n");
  }

  // Find last numbered item
  let lastNumIdx = -1;
  let lastNum = 0;
  for (let i = lines.length - 1; i >= 0; i--) {
    const m = lines[i].match(/^\s*(\d+)\.\s+/);
    if (m) {
      lastNumIdx = i;
      lastNum = parseInt(m[1], 10);
      break;
    }
  }
  if (lastNumIdx >= 0) {
    lines.splice(lastNumIdx + 1, 0, `${lastNum + 1}. ${taskText}`);
    return lines.join("\n");
  }

  // Fallback: append as checkbox
  const trimmed = md.trimEnd();
  return trimmed + (trimmed.length > 0 ? "\n" : "") + `- [ ] ${taskText}\n`;
}

/* ------------------------------------------------------------------ */
/*  Component                                                          */
/* ------------------------------------------------------------------ */

export default function TaskManagerPanel({ deviceId, officeSlug }: TaskManagerPanelProps) {
  const [markdown, setMarkdown] = useState<string>("");
  const [tasks, setTasks] = useState<ParsedTask[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [newTaskText, setNewTaskText] = useState("");
  const [showAddInput, setShowAddInput] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  /* ---- Fetch board ---- */
  const fetchBoard = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(
        `${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${encodeURIComponent(officeSlug)}/board`
      );
      if (!res.ok) throw new Error(`Failed to fetch board: ${res.statusText}`);
      const data = await res.json();
      const content: string = typeof data === "string" ? data : data.content ?? data.markdown ?? "";
      setMarkdown(content);
      setTasks(parseMarkdownTasks(content));
    } catch (err: any) {
      setError(err.message ?? "Failed to load board");
    } finally {
      setLoading(false);
    }
  }, [deviceId, officeSlug]);

  useEffect(() => {
    fetchBoard();
  }, [fetchBoard]);

  /* ---- Save board ---- */
  const saveBoard = useCallback(
    async (updatedMd: string) => {
      setSaving(true);
      try {
        const res = await fetch(
          `${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${encodeURIComponent(officeSlug)}/board`,
          {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ content: updatedMd }),
          }
        );
        if (!res.ok) throw new Error(`Failed to save board: ${res.statusText}`);
        setMarkdown(updatedMd);
        setTasks(parseMarkdownTasks(updatedMd));
      } catch (err: any) {
        setError(err.message ?? "Failed to save");
      } finally {
        setSaving(false);
      }
    },
    [deviceId, officeSlug]
  );

  /* ---- Toggle task ---- */
  const handleToggle = (task: ParsedTask) => {
    const newDone = task.status !== "done";
    const updated = toggleTaskInMarkdown(markdown, task, newDone);
    saveBoard(updated);
  };

  /* ---- Add task ---- */
  const handleAddTask = () => {
    const text = newTaskText.trim();
    if (!text) return;
    const updated = addTaskToMarkdown(markdown, text);
    setNewTaskText("");
    setShowAddInput(false);
    saveBoard(updated);
  };

  useEffect(() => {
    if (showAddInput && inputRef.current) {
      inputRef.current.focus();
    }
  }, [showAddInput]);

  /* ---- Counts ---- */
  const doneCount = tasks.filter((t) => t.status === "done").length;
  const totalCount = tasks.length;

  /* ---- Styles (inline; banking tokens via CSS vars) ----
     This panel was originally a floating dark-glass widget. It now sits
     inside the Workbench slide-over which already provides a surface; the
     panel only needs hairline dividers + the muted token background for
     task cards. The deprecated `--card-rgb` / `--border-rgb` fallback
     vars (which never existed in the design tokens) are gone — the panel
     consumes the real banking tokens instead. */
  const panelStyle: React.CSSProperties = {
    width: "100%",
    maxHeight: expanded ? "none" : "480px",
    background: "transparent",
    border: "1px solid var(--color-border)",
    borderRadius: "var(--radius-md)",
    display: "flex",
    flexDirection: "column",
    overflow: "hidden",
    fontFamily: "inherit",
    color: "var(--color-ink)",
    fontSize: "var(--text-sm)",
    transition: "width 0.25s ease",
  };

  const headerStyle: React.CSSProperties = {
    display: "flex",
    alignItems: "center",
    gap: "8px",
    padding: "10px 12px",
    borderBottom: "1px solid var(--color-border)",
    background: "transparent",
    flexShrink: 0,
  };

  const iconBtnStyle: React.CSSProperties = {
    background: "none",
    border: "none",
    color: "var(--color-text-meta)",
    cursor: "pointer",
    padding: "4px",
    borderRadius: "var(--radius-sm)",
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    transition: "background 0.15s, color 0.15s",
  };

  const cardStyle: React.CSSProperties = {
    padding: "8px 10px",
    borderRadius: "var(--radius-md)",
    border: "1px solid var(--color-border)",
    background: "var(--color-surface-alt)",
    display: "flex",
    alignItems: "flex-start",
    gap: "8px",
    cursor: "pointer",
    transition: "background 0.15s",
  };

  return (
    <div style={panelStyle}>
      {/* ── Header ── */}
      <div style={headerStyle}>
        <ListTodo size={16} style={{ flexShrink: 0, opacity: 0.7 }} />
        <span style={{ fontWeight: 600, fontSize: "13px", flex: 1 }}>
          Tasks
        </span>
        {totalCount > 0 && (
          <span
            style={{
              fontSize: "11px",
              opacity: 0.55,
              marginRight: "4px",
            }}
          >
            {doneCount}/{totalCount}
          </span>
        )}
        <button
          style={iconBtnStyle}
          title="Refresh"
          onClick={fetchBoard}
          onMouseEnter={(e) => (e.currentTarget.style.background = "var(--color-surface-alt)")}
          onMouseLeave={(e) => (e.currentTarget.style.background = "none")}
        >
          <RefreshCw size={14} className={loading ? "animate-spin" : ""} />
        </button>
        <button
          style={iconBtnStyle}
          title={expanded ? "Collapse" : "Expand"}
          onClick={() => setExpanded((v) => !v)}
          onMouseEnter={(e) => (e.currentTarget.style.background = "var(--color-surface-alt)")}
          onMouseLeave={(e) => (e.currentTarget.style.background = "none")}
        >
          {expanded ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
        </button>
      </div>

      {/* ── Body ── */}
      <div
        style={{
          flex: 1,
          overflowY: "auto",
          padding: "8px",
          display: "flex",
          flexDirection: "column",
          gap: "6px",
        }}
      >
        {loading && tasks.length === 0 && (
          <div
            style={{
              display: "flex",
              justifyContent: "center",
              padding: "24px 0",
            }}
          >
            <Loader2 size={20} className="animate-spin" style={{ opacity: 0.5 }} />
          </div>
        )}

        {error && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: "6px",
              padding: "8px",
              borderRadius: "8px",
              background: "var(--color-danger-bg)",
              border: "1px solid var(--color-danger)",
              fontSize: "12px",
              color: "rgb(248,113,113)",
            }}
          >
            <AlertTriangle size={14} />
            <span style={{ flex: 1 }}>{error}</span>
            <button
              style={{ ...iconBtnStyle, color: "rgb(248,113,113)" }}
              onClick={() => setError(null)}
            >
              <X size={12} />
            </button>
          </div>
        )}

        {!loading && !error && tasks.length === 0 && (
          <div
            style={{
              textAlign: "center",
              padding: "20px 8px",
              opacity: 0.45,
              fontSize: "12px",
            }}
          >
            No tasks found in board.md
          </div>
        )}

        {tasks.map((task) => (
          <div
            key={task.id}
            style={cardStyle}
            onClick={() => handleToggle(task)}
            onMouseEnter={(e) => (e.currentTarget.style.background = "var(--color-surface-alt)")}
            onMouseLeave={(e) => (e.currentTarget.style.background = "var(--color-surface)")}
          >
            {/* Status icon / checkbox */}
            <div style={{ paddingTop: "1px", flexShrink: 0 }}>
              {task.status === "done" ? (
                <CheckCircle2
                  size={16}
                  style={{ color: STATUS_COLORS.done }}
                />
              ) : (
                <Circle
                  size={16}
                  style={{ color: STATUS_COLORS[task.status] }}
                />
              )}
            </div>

            {/* Content */}
            <div style={{ flex: 1, minWidth: 0 }}>
              <div
                style={{
                  lineHeight: 1.4,
                  wordBreak: "break-word",
                  textDecoration: task.status === "done" ? "line-through" : "none",
                  opacity: task.status === "done" ? 0.55 : 1,
                }}
              >
                {task.text}
              </div>

              {/* Badges row */}
              {(task.priority || task.agent || task.status === "blocked" || task.status === "in-progress") && (
                <div
                  style={{
                    display: "flex",
                    gap: "4px",
                    marginTop: "4px",
                    flexWrap: "wrap",
                  }}
                >
                  {task.priority && (
                    <span
                      style={{
                        fontSize: "10px",
                        padding: "1px 6px",
                        borderRadius: "4px",
                        background: PRIORITY_STYLES[task.priority].bg,
                        color: PRIORITY_STYLES[task.priority].text,
                        border: `1px solid ${PRIORITY_STYLES[task.priority].border}`,
                        fontWeight: 600,
                        letterSpacing: "0.02em",
                      }}
                    >
                      {task.priority}
                    </span>
                  )}
                  {task.status === "blocked" && (
                    <span
                      style={{
                        fontSize: "10px",
                        padding: "1px 6px",
                        borderRadius: "4px",
                        background: "var(--color-danger-bg)",
                        color: "rgb(248,113,113)",
                        border: "1px solid var(--color-danger)",
                        fontWeight: 500,
                      }}
                    >
                      BLOCKED
                    </span>
                  )}
                  {task.status === "in-progress" && (
                    <span
                      style={{
                        fontSize: "10px",
                        padding: "1px 6px",
                        borderRadius: "4px",
                        background: "var(--color-accent-bg)",
                        color: "rgb(96,165,250)",
                        border: "1px solid var(--color-navy)",
                        fontWeight: 500,
                      }}
                    >
                      IN PROGRESS
                    </span>
                  )}
                  {task.agent && (
                    <span
                      style={{
                        fontSize: "10px",
                        padding: "1px 6px",
                        borderRadius: "4px",
                        background: "var(--color-accent-bg)",
                        color: "rgb(167,139,250)",
                        border: "1px solid var(--color-navy)",
                        fontWeight: 500,
                      }}
                    >
                      @{task.agent}
                    </span>
                  )}
                </div>
              )}
            </div>
          </div>
        ))}
      </div>

      {/* ── Footer: Add Task ── */}
      <div
        style={{
          padding: "8px",
          borderTop: "1px solid var(--color-border)",
          background: "var(--color-surface-alt)",
          flexShrink: 0,
        }}
      >
        {showAddInput ? (
          <div style={{ display: "flex", gap: "6px" }}>
            <input
              ref={inputRef}
              type="text"
              placeholder="New task..."
              value={newTaskText}
              onChange={(e) => setNewTaskText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") handleAddTask();
                if (e.key === "Escape") {
                  setShowAddInput(false);
                  setNewTaskText("");
                }
              }}
              style={{
                flex: 1,
                background: "var(--color-surface-alt)",
                border: "1px solid var(--color-border)",
                borderRadius: "6px",
                padding: "5px 8px",
                fontSize: "12px",
                color: "inherit",
                outline: "none",
              }}
            />
            <button
              onClick={handleAddTask}
              disabled={!newTaskText.trim() || saving}
              style={{
                padding: "5px 10px",
                borderRadius: "var(--radius-sm)",
                border: "1px solid var(--color-navy)",
                background: "var(--color-accent-bg)",
                color: "var(--color-navy)",
                fontSize: "var(--text-xs)",
                fontWeight: 500,
                cursor: newTaskText.trim() ? "pointer" : "not-allowed",
                opacity: newTaskText.trim() ? 1 : 0.5,
                transition: "background 0.15s",
              }}
            >
              {saving ? <Loader2 size={12} className="animate-spin" /> : "Add"}
            </button>
            <button
              onClick={() => {
                setShowAddInput(false);
                setNewTaskText("");
              }}
              style={{
                ...iconBtnStyle,
                padding: "5px",
              }}
            >
              <X size={14} />
            </button>
          </div>
        ) : (
          <button
            onClick={() => setShowAddInput(true)}
            style={{
              width: "100%",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              gap: "6px",
              padding: "6px",
              borderRadius: "6px",
              border: "1px dashed var(--color-border)",
              background: "none",
              color: "var(--color-text-meta)",
              fontSize: "12px",
              cursor: "pointer",
              transition: "background 0.15s, color 0.15s",
            }}
            onMouseEnter={(e) => {
              e.currentTarget.style.background = "var(--color-surface-alt)";
              e.currentTarget.style.color = "var(--color-ink)";
            }}
            onMouseLeave={(e) => {
              e.currentTarget.style.background = "none";
              e.currentTarget.style.color = "var(--color-text-meta)";
            }}
          >
            <Plus size={14} />
            Add Task
          </button>
        )}
      </div>
    </div>
  );
}
