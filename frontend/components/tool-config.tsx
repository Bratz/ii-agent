"use client";

import React, { useState } from "react";
import { Check, Plus, X } from "lucide-react";
import { ToolCategory, ToolConfig as ToolConfigType } from "@/typings/agent";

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

// Common tools that can be enabled for headless agents
const AVAILABLE_TOOLS = [
  "invoke_banking_api",
  "get_api_structure",
  "list_banking_apis",
  "read_skill",
  "message_user",
  "sessions_send",
  "canvas",
  "return_a2ui_to_user",
  "request_approval",
  "generate_chart",
];

interface ToolConfigProps {
  value: ToolConfigType;
  onChange: (value: ToolConfigType) => void;
}

export function ToolConfig({ value, onChange }: ToolConfigProps) {
  const [newTool, setNewTool] = useState("");
  const enabledTools: string[] = value.enabled_tools || [];

  const toggle = (key: ToolCategory) => {
    onChange({ ...value, [key]: !value[key] });
  };

  const addTool = (toolName: string) => {
    if (!toolName.trim() || enabledTools.includes(toolName.trim())) return;
    onChange({ ...value, enabled_tools: [...enabledTools, toolName.trim()] });
    setNewTool("");
  };

  const removeTool = (toolName: string) => {
    const updated = enabledTools.filter((t) => t !== toolName);
    onChange({ ...value, enabled_tools: updated.length > 0 ? updated : undefined });
  };

  const clearAllTools = () => {
    const { enabled_tools: _, ...rest } = value;
    onChange(rest as ToolConfigType);
  };

  return (
    <div className="space-y-4">
      {/* Category toggles */}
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

      {/* Enabled Tools (per-tool granularity for headless agents) */}
      <div className="space-y-2 pt-3 border-t border-border">
        <label className="block text-sm font-medium text-muted-foreground">
          Enabled Tools (headless agent override)
        </label>
        <p className="text-xs text-muted-foreground/60">
          When set, headless (auto-woken) agents will ONLY have access to these specific tools.
          Leave empty to use category-based defaults.
        </p>

        {/* Current enabled tools */}
        {enabledTools.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {enabledTools.map((tool) => (
              <span
                key={tool}
                className="inline-flex items-center gap-1 px-2 py-1 rounded text-xs
                  bg-primary/10 text-primary border border-primary/20"
              >
                {tool}
                <button
                  type="button"
                  onClick={() => removeTool(tool)}
                  className="hover:text-danger transition-colors"
                >
                  <X className="size-3" />
                </button>
              </span>
            ))}
            <button
              type="button"
              onClick={clearAllTools}
              className="text-xs text-muted-foreground/50 hover:text-danger px-2 py-1 transition-colors"
            >
              Clear all
            </button>
          </div>
        )}

        {/* Add tool */}
        <div className="flex gap-2">
          <select
            value={newTool}
            onChange={(e) => setNewTool(e.target.value)}
            className="flex-1 px-3 py-1.5 rounded-lg border border-border bg-background text-sm
              text-foreground focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none"
          >
            <option value="">Select a tool...</option>
            {AVAILABLE_TOOLS.filter((t) => !enabledTools.includes(t)).map((tool) => (
              <option key={tool} value={tool}>{tool}</option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => addTool(newTool)}
            disabled={!newTool}
            className="px-3 py-1.5 rounded-lg border border-border text-sm
              hover:bg-muted/30 disabled:opacity-30 disabled:cursor-not-allowed
              transition-colors flex items-center gap-1"
          >
            <Plus className="size-3" />
            Add
          </button>
        </div>

        {/* Manual entry for custom tool names */}
        <div className="flex gap-2">
          <input
            type="text"
            placeholder="Or type a custom tool name..."
            value={newTool}
            onChange={(e) => setNewTool(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), addTool(newTool))}
            className="flex-1 px-3 py-1.5 rounded-lg border border-border bg-background text-sm
              text-foreground placeholder:text-muted-foreground/40
              focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none"
          />
        </div>
      </div>
    </div>
  );
}
