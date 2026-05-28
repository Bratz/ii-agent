"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import { Clock, Activity, ChevronDown } from "lucide-react";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

/* â”€â”€ Agent identity â”€â”€
   AGENT_COLORS (rainbow per-agent palette) retired in the
   rainbow-palette phase. Agents are identified by emoji + name; the
   timeline dot uses a single navy accent token. */

const AGENT_EMOJIS: Record<string, string> = {
  Navigator: "\u{1F9ED}",
  Coder: "\u{1F4BB}",
  Planner: "\u{1F4CB}",
  Reviewer: "\u{1F50D}",
  Researcher: "\u{1F4DA}",
  // Payments roster â€” match identities set in setup_payments_offices.py
  "Intake Concierge": "\u{1F9FE}",
  "Form Builder": "\u{1F4CB}",
  "Status Agent": "\u{1F50D}",
  "Repair Specialist": "\u{1F527}",
  "Cut-off Concierge": "\u{23F0}",
  default: "\u{1F916}",
};

/* â”€â”€ Types â”€â”€ */
interface ParsedEntry {
  raw: string;
  time: string;
  agent: string;
  marker: string;     // e.g. "turn 1"
  description: string;
  date: string;       // YYYY-MM-DD derived or "today"
  hour: number;
}

// Backend returns entries shaped like this. Keeping a separate type so
// we don't conflate it with our local ParsedEntry (which adds derived
// fields like `hour` and `date`).
interface ServerEntry {
  time?: string;
  agent?: string;
  marker?: string;
  body?: string;
  raw?: string;
}

interface MemoryTimelinePanelProps {
  deviceId: string;
  officeSlug: string;
}

/* â”€â”€ Helpers â”€â”€ */
// Legacy fallback for entries that come back as plain strings.
// log.md format: "[HH:MM] **Agent Name** (turn N): ...optional same-line desc..."
const ENTRY_RE = /^\[(\d{2}:\d{2})\]\s+\*\*([^*]+)\*\*\s*(?:\((.*?)\))?\s*:?\s*(.*)$/;

function parseEntry(raw: string, fallbackDate: string): ParsedEntry | null {
  const match = raw.match(ENTRY_RE);
  if (!match) return null;
  const [, time, agent, marker, description] = match;
  const hour = parseInt(time.split(":")[0], 10);
  return {
    raw,
    time,
    agent: agent.trim(),
    marker: (marker || "").trim(),
    description: (description || "").trim(),
    date: fallbackDate,
    hour,
  };
}

function entryFromServer(e: ServerEntry, fallbackDate: string): ParsedEntry | null {
  // Prefer structured fields; fall back to parsing `raw`.
  if (e && e.time && e.agent) {
    const hour = parseInt(e.time.split(":")[0], 10);
    return {
      raw: e.raw || `[${e.time}] **${e.agent}**: ${e.body || ""}`,
      time: e.time,
      agent: e.agent,
      marker: e.marker || "",
      description: (e.body || "").trim(),
      date: fallbackDate,
      hour,
    };
  }
  if (e && e.raw) return parseEntry(e.raw, fallbackDate);
  return null;
}

function groupByHour(entries: ParsedEntry[]): Map<string, ParsedEntry[]> {
  const map = new Map<string, ParsedEntry[]>();
  for (const e of entries) {
    const key = `${e.date} ${String(e.hour).padStart(2, "0")}:00`;
    if (!map.has(key)) map.set(key, []);
    map.get(key)!.push(e);
  }
  return map;
}

function agentEmoji(name: string): string {
  return AGENT_EMOJIS[name] ?? AGENT_EMOJIS.default;
}

/* â”€â”€ Component â”€â”€ */
export default function MemoryTimelinePanel({
  deviceId,
  officeSlug,
}: MemoryTimelinePanelProps) {
  const [entries, setEntries] = useState<ParsedEntry[]>([]);
  const [visibleCount, setVisibleCount] = useState(50);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchLog = useCallback(async () => {
    const today = new Date().toISOString().slice(0, 10);

    // Helper: normalise an entries array that may contain either plain
    // strings (legacy) or {time, agent, body, raw} objects (current
    // backend) into ParsedEntry[].
    const normalise = (arr: any[]): ParsedEntry[] =>
      arr
        .map((e) => {
          if (typeof e === "string") return parseEntry(e, today);
          if (e && typeof e === "object") return entryFromServer(e as ServerEntry, today);
          return null;
        })
        .filter(Boolean) as ParsedEntry[];

    try {
      /* primary endpoint */
      const res = await fetch(
        `${API_URL}/api/offices/${deviceId}/${officeSlug}/log`
      );
      if (res.ok) {
        const data = await res.json();
        const arr: any[] = data.entries ?? data.raw ?? [];
        const parsed = normalise(arr);
        setEntries(parsed.reverse()); // most recent first
        setError(null);
        setLoading(false);
        return;
      }
      throw new Error("primary failed");
    } catch {
      /* fallback endpoint */
      try {
        const res2 = await fetch(
          `${API_URL}/api/offices/${deviceId}/${officeSlug}`
        );
        if (!res2.ok) throw new Error("fallback failed");
        const data2 = await res2.json();
        const arr: any[] = data2.log_entries ?? [];
        const parsed = normalise(arr);
        setEntries(parsed.reverse());
        setError(null);
      } catch {
        setError("Unable to load activity log");
      } finally {
        setLoading(false);
      }
    }
  }, [deviceId, officeSlug]);

  /* initial + auto-refresh every 30s */
  useEffect(() => {
    fetchLog();
    const id = setInterval(fetchLog, 30_000);
    return () => clearInterval(id);
  }, [fetchLog]);

  const visible = useMemo(
    () => entries.slice(0, visibleCount),
    [entries, visibleCount]
  );
  const grouped = useMemo(() => groupByHour(visible), [visible]);
  const hasMore = entries.length > visibleCount;

  /* â”€â”€ Render â”€â”€ */
  return (
    <div
      className="flex flex-col h-full overflow-hidden rounded-lg"
      style={{
        background: "rgba(15, 23, 42, 0.65)",
        backdropFilter: "blur(16px)",
        WebkitBackdropFilter: "blur(16px)",
        border: "1px solid rgba(148, 163, 184, 0.12)",
      }}
    >
      {/* Header */}
      <div
        className="flex items-center gap-2 px-5 py-4 shrink-0"
        style={{ borderBottom: "1px solid rgba(148, 163, 184, 0.10)" }}
      >
        <Activity size={18} className="text-primary" />
        <span className="text-sm font-semibold text-slate-200 tracking-wide">
          Memory Timeline
        </span>
        <span className="ml-auto text-xs text-slate-500">
          {entries.length} entries
        </span>
      </div>

      {/* Body */}
      <div className="flex-1 overflow-y-auto px-5 py-4 custom-scrollbar">
        {loading && (
          <div className="flex items-center justify-center py-12">
            <Clock size={20} className="animate-spin text-slate-500" />
            <span className="ml-2 text-sm text-slate-500">Loading...</span>
          </div>
        )}

        {error && !loading && (
          <div className="text-center py-12 text-sm text-danger/80">
            {error}
          </div>
        )}

        {!loading && !error && entries.length === 0 && (
          <div className="text-center py-12 text-sm text-slate-500">
            No activity yet.
          </div>
        )}

        {!loading &&
          !error &&
          Array.from(grouped.entries()).map(([hourKey, items]) => (
            <div key={hourKey} className="mb-5">
              {/* Hour header */}
              <div className="flex items-center gap-2 mb-2">
                <Clock size={12} className="text-slate-500" />
                <span className="text-[11px] font-medium text-slate-500 uppercase tracking-wider">
                  {hourKey}
                </span>
                <div className="flex-1 h-px bg-slate-700/50" />
              </div>

              {/* Entries */}
              <div className="relative pl-5">
                {/* Connecting line */}
                <div
                  className="absolute left-[7px] top-1 bottom-1 w-px"
                  style={{
                    background:
                      "linear-gradient(to bottom, rgba(96,165,250,0.35), rgba(96,165,250,0.05))",
                  }}
                />

                {items.map((entry, idx) => (
                  <div key={`${hourKey}-${idx}`} className="relative flex items-start gap-3 mb-3 last:mb-0">
                    {/* Dot on the connecting line â€” single navy accent;
                        identity is conveyed by the emoji + name below. */}
                    <div
                      className="absolute -left-5 top-[6px] w-[9px] h-[9px] rounded-full shrink-0"
                      style={{ background: "var(--color-navy)" }}
                    />

                    {/* Time */}
                    <span className="text-[11px] text-muted-foreground font-mono w-10 shrink-0 pt-[2px]">
                      {entry.time}
                    </span>

                    {/* Content */}
                    <div className="flex-1 min-w-0">
                      <div className="flex items-baseline gap-1.5 flex-wrap">
                        <span className="text-xs font-semibold text-foreground">
                          {agentEmoji(entry.agent)} {entry.agent}
                        </span>
                        {entry.marker && (() => {
                          // Status markers (OK / ERR / PROPOSE / STATUS) get
                          // a coloured pill; chain markers (turn 1 / turn 2)
                          // render plain.
                          const m = entry.marker.toUpperCase();
                          if (m === "OK") {
                            return <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-success/15 text-success">OK</span>;
                          }
                          if (m === "ERR" || m === "ERROR") {
                            return <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-danger/15 text-danger">ERR</span>;
                          }
                          if (m === "PROPOSE" || m === "STATUS" || m === "WARN") {
                            return <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-warn/15 text-warn">{m}</span>;
                          }
                          return (
                            <span className="text-[10px] text-slate-500 font-mono">
                              ({entry.marker})
                            </span>
                          );
                        })()}
                      </div>
                      {entry.description && (
                        <p className="text-xs text-slate-300 leading-relaxed mt-0.5 whitespace-pre-wrap line-clamp-3">
                          {entry.description}
                        </p>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ))}

        {/* Load more */}
        {hasMore && (
          <button
            onClick={() => setVisibleCount((c) => c + 50)}
            className="flex items-center gap-1.5 mx-auto mt-4 px-4 py-1.5 rounded-lg text-xs
              text-slate-400 hover:text-slate-200
              bg-slate-800/50 hover:bg-slate-700/60
              border border-slate-700/40 hover:border-slate-600/50
              transition-colors duration-200"
          >
            <ChevronDown size={14} />
            Load more
          </button>
        )}
      </div>
    </div>
  );
}
