"use client";

import React from "react";
import { Check } from "lucide-react";
import { ToolCategory } from "@/typings/agent";

const TOOL_CATEGORIES: { key: ToolCategory; label: string; desc: string }[] = [
  { key: "deep_research", label: "Deep Research", desc: "Web search & page analysis" },
  { key: "pdf", label: "PDF Processing", desc: "Generate and read PDFs" },
  { key: "browser", label: "Browser", desc: "Playwright browser automation" },
  { key: "exec", label: "Exec / CLI", desc: "Run CLI tools (ii-mail, gog, etc.)" },
  { key: "media_generation", label: "Media Generation", desc: "Image & video generation" },
  { key: "audio_generation", label: "Audio Generation", desc: "Speech & audio tools" },
  { key: "banking", label: "Banking Mode", desc: "TCS BaNCS MCP integration" },
  { key: "pi_coding", label: "Pi Code Execution", desc: "Autonomous coding agent (Read/Write/Edit/Bash)" },
  { key: "subagent", label: "Sub-Agents", desc: "Spawn child agents for parallel task delegation" },
  { key: "cron", label: "Scheduled Tasks", desc: "Agent can schedule recurring tasks (cron)" },
];

interface ToolConfigProps {
  value: Record<ToolCategory, boolean>;
  onChange: (value: Record<ToolCategory, boolean>) => void;
}

export function ToolConfig({ value, onChange }: ToolConfigProps) {
  const toggle = (key: ToolCategory) => {
    onChange({ ...value, [key]: !value[key] });
  };

  return (
    <div className="space-y-2">
      <label className="block text-sm font-medium text-muted-foreground">
        Tools (enable / disable categories)
      </label>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        {TOOL_CATEGORIES.map(({ key, label, desc }) => (
          <button
            key={key}
            type="button"
            onClick={() => toggle(key)}
            className={`flex items-center gap-2 px-3 py-2 rounded-lg border text-left text-sm
              transition-all duration-200 ${
                value[key]
                  ? "border-primary/50 bg-primary/10 text-primary"
                  : "border-border bg-muted/20 text-muted-foreground hover:border-border hover:bg-muted/30"
              }`}
          >
            <span className={`w-4 h-4 rounded border flex items-center justify-center text-xs
              transition-colors ${
                value[key]
                  ? "bg-primary border-primary text-primary-foreground"
                  : "border-muted-foreground/40"
              }`}>
              {value[key] && <Check className="size-3" />}
            </span>
            <div>
              <div className="font-medium">{label}</div>
              <div className="text-xs text-muted-foreground/70">{desc}</div>
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}
