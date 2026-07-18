"use client";

import { useState } from "react";
import { Wrench, Check, AlertCircle, ChevronRight, Copy, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { ChartMessage, detectChartData } from "@/components/chart-message";

/* ── Props ─────────────────────────────────────────────────────────── */

export interface ToolCallCardProps {
  toolName: string;
  toolInput: Record<string, unknown> | string;
  status: "pending" | "completed" | "error";
  toolCallId?: string;
}

export interface ToolResultCardProps {
  toolName: string;
  result: string;
  status: "success" | "error";
  duration?: number; // ms
  toolCallId?: string;
}

/* ── Shared styles ─────────────────────────────────────────────────── */

const cardCn = "rounded-lg border border-border/60 shadow-sm mt-2 bg-white/[0.04] transition-colors duration-150";
const headerCn = "flex w-full items-center gap-2 px-3 py-2 text-left cursor-pointer hover:bg-muted/30 rounded-lg transition-colors duration-150";
const chevronCn = "size-3.5 text-muted-foreground/60 flex-shrink-0 transition-transform duration-200";
const titleCn = "text-sm font-semibold text-foreground truncate";
const preCn = "px-3 pb-2 text-xs font-mono text-muted-foreground whitespace-pre-wrap break-words overflow-y-auto max-h-[180px] scrollbar-thin";

function bodyCn(open: boolean) {
  return cn("overflow-hidden transition-[max-height,opacity] duration-200 ease-out", open ? "max-h-[200px] opacity-100" : "max-h-0 opacity-0");
}

/* ── Helpers ───────────────────────────────────────────────────────── */

function formatInput(input: Record<string, unknown> | string): string {
  if (typeof input === "string") return input;
  try { return JSON.stringify(input, null, 2); } catch { return String(input); }
}

/* ── ToolCallCard ──────────────────────────────────────────────────── */

export function ToolCallCard({ toolName, toolInput, status, toolCallId }: ToolCallCardProps) {
  const [expanded, setExpanded] = useState(false);
  const formatted = formatInput(toolInput);

  return (
    <div data-tool-call-id={toolCallId} className={cardCn}>
      <button type="button" onClick={() => setExpanded((p) => !p)} className={headerCn}>
        <ChevronRight className={cn(chevronCn, expanded && "rotate-90")} />
        <Wrench className="size-3.5 text-muted-foreground/70 flex-shrink-0" />
        <span className={titleCn}>{toolName}</span>
        <span className="ml-auto flex-shrink-0">
          {status === "pending" && <Loader2 className="size-3.5 text-muted-foreground animate-spin" />}
          {status === "completed" && <Check className="size-3.5 text-success" />}
          {status === "error" && <AlertCircle className="size-3.5 text-danger" />}
        </span>
      </button>
      <div className={bodyCn(expanded)}>
        <pre className={preCn}>{formatted}</pre>
      </div>
    </div>
  );
}

/* ── ToolResultCard ────────────────────────────────────────────────── */

const INLINE_THRESHOLD = 80;
const PREVIEW_CHARS = 120;

export function ToolResultCard({ toolName, result, status, duration, toolCallId }: ToolResultCardProps) {
  const [expanded, setExpanded] = useState(false);
  const [copied, setCopied] = useState(false);
  const trimmed = result.trim();

  // Tool results from generate_chart (and other chart-emitting tools) arrive as a
  // fenced ```chart ... ``` block. Detect early and route to the chart renderer
  // \u2014 otherwise we'd display the raw JSON in a <pre>, which is what was happening.
  const chartData = detectChartData(trimmed);

  const handleCopy = (e: React.MouseEvent) => {
    e.stopPropagation();
    navigator.clipboard.writeText(trimmed).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  /* Chart results: render the chart inline; skip the inline-text and collapsible-card paths */
  if (chartData) {
    return (
      <div data-tool-call-id={toolCallId} className="mt-2">
        <ChartMessage chartData={chartData} />
      </div>
    );
  }

  /* Short results render inline */
  if (trimmed.length < INLINE_THRESHOLD) {
    return (
      <div data-tool-call-id={toolCallId} className="text-xs font-mono text-foreground mt-1.5 px-2 py-1.5 bg-secondary rounded whitespace-pre-wrap break-words">
        {trimmed}
      </div>
    );
  }

  const preview = trimmed.length > PREVIEW_CHARS ? trimmed.slice(0, PREVIEW_CHARS) + "\u2026" : trimmed;

  return (
    <div data-tool-call-id={toolCallId} className={cardCn}>
      <div role="button" tabIndex={0} onClick={() => setExpanded((p) => !p)} onKeyDown={(e) => e.key === "Enter" && setExpanded((p) => !p)} className={headerCn}>
        <ChevronRight className={cn(chevronCn, expanded && "rotate-90")} />
        <span className={titleCn}>{toolName}</span>
        <span className={cn(
          "text-xs font-medium px-1.5 py-0.5 rounded-full",
          status === "success" ? "bg-success/15 text-success" : "bg-danger/15 text-danger"
        )}>
          {status === "success" ? "Success" : "Error"}
        </span>
        {duration != null && (
          <span className="text-xs text-muted-foreground/50">
            {duration < 1000 ? `${duration}ms` : `${(duration / 1000).toFixed(1)}s`}
          </span>
        )}
        <button type="button" onClick={handleCopy} className="ml-auto p-1 rounded hover:bg-muted/50 transition-colors flex-shrink-0 cursor-pointer" title="Copy result">
          {copied ? <Check className="size-3 text-success" /> : <Copy className="size-3 text-muted-foreground/60" />}
        </button>
      </div>
      {!expanded && <div className="px-3 pb-2 text-xs font-mono text-muted-foreground truncate">{preview}</div>}
      <div className={bodyCn(expanded)}>
        <pre className={preCn}>{trimmed}</pre>
      </div>
    </div>
  );
}
