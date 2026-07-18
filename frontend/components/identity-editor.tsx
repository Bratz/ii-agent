"use client";

import React, { useState } from "react";
import { User, ChevronDown } from "lucide-react";
import { AgentIdentity } from "@/typings/agent";
import { AGENT_ICON_MAP } from "@/components/inter-agent-thread";

// ── Preset creatures ─────────────────────────────────────────────────
const CREATURE_PRESETS = [
  "AI Assistant",
  "Banking Specialist",
  "Research Agent",
  "Code Reviewer",
  "Compliance Officer",
  "Data Analyst",
  "Customer Support Agent",
];

// ── Preset vibes ─────────────────────────────────────────────────────
const VIBE_PRESETS = [
  "Professional",
  "Warm",
  "Sharp",
  "Calm",
  "Friendly",
  "Concise",
  "Analytical",
];

// ── Icon options from the icon registry ──────────────────────────────
const ICON_OPTIONS = Object.entries(AGENT_ICON_MAP).map(([key, Icon]) => ({
  key,
  Icon,
  label: key.charAt(0).toUpperCase() + key.slice(1),
}));

interface IdentityEditorProps {
  value: AgentIdentity;
  onChange: (identity: AgentIdentity) => void;
}

export function IdentityEditor({ value, onChange }: IdentityEditorProps) {
  const [expanded, setExpanded] = useState(
    !!(value.name || value.emoji || value.icon || value.creature || value.vibe || value.avatar)
  );

  const update = (field: keyof AgentIdentity, val: string) => {
    onChange({ ...value, [field]: val || undefined });
  };

  return (
    <div className="space-y-3">
      <button
        type="button"
        onClick={() => setExpanded(!expanded)}
        className="flex items-center gap-2 text-sm font-medium text-muted-foreground
                   hover:text-foreground transition-colors w-full text-left"
      >
        <User className="size-4" />
        <span>Agent Identity</span>
        <span className="text-xs text-muted-foreground/60 ml-1">(optional)</span>
        <ChevronDown
          className={`size-4 ml-auto transition-transform ${expanded ? "rotate-180" : ""}`}
        />
      </button>

      {expanded && (
        <div className="space-y-4 border-l-2 border-primary/20 ml-2 pl-4 pt-2">
          {/* Display Name */}
          <div>
            <label className="block text-xs text-muted-foreground mb-1">
              Display Name
              <span className="text-muted-foreground/50 ml-1">(how the agent signs messages)</span>
            </label>
            <input
              value={value.name || ""}
              onChange={(e) => update("name", e.target.value)}
              placeholder="e.g. BankBot, Research Assistant"
              maxLength={100}
              className="w-full px-3 py-2 rounded-lg border border-border
                         bg-muted/30 text-sm text-foreground placeholder-muted-foreground
                         focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none transition-colors"
            />
          </div>

          {/* Icon selector */}
          <div>
            <label className="block text-xs text-muted-foreground mb-1.5">
              Agent Icon
            </label>
            <div className="flex flex-wrap gap-2">
              {ICON_OPTIONS.map(({ key, Icon, label }) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => update("icon", key)}
                  title={label}
                  className={`p-2 rounded-lg transition-all
                    ${value.icon === key
                      ? "border border-primary bg-primary/20 scale-110 shadow-md ring-1 ring-primary/30"
                      : "border border-border bg-muted hover:bg-muted/80"
                    }`}
                >
                  <Icon className="size-5" style={{ color: value.icon === key ? "var(--primary)" : undefined }} />
                </button>
              ))}
            </div>
            <p className="text-xs text-muted-foreground/50 mt-1.5">
              Or leave blank to auto-detect from agent name
            </p>
          </div>

          {/* Creature + Vibe (side by side) */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs text-muted-foreground mb-1">
                Creature Type
                <span className="text-muted-foreground/50 ml-1">(what kind of entity)</span>
              </label>
              <select
                value={value.creature || ""}
                onChange={(e) => update("creature", e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-border
                           bg-background text-sm text-foreground
                           focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none transition-colors
                           [&_option]:bg-background [&_option]:text-foreground"
              >
                <option value="">Select or type below...</option>
                {CREATURE_PRESETS.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
              <input
                value={value.creature && !CREATURE_PRESETS.includes(value.creature) ? value.creature : ""}
                onChange={(e) => update("creature", e.target.value)}
                placeholder="Custom creature type..."
                maxLength={100}
                className="w-full mt-1 px-3 py-1.5 rounded-lg border border-border
                           bg-muted/20 text-xs text-foreground placeholder-muted-foreground/40
                           focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none transition-colors"
              />
            </div>

            <div>
              <label className="block text-xs text-muted-foreground mb-1">
                Communication Vibe
                <span className="text-muted-foreground/50 ml-1">(personality tone)</span>
              </label>
              <select
                value={value.vibe || ""}
                onChange={(e) => update("vibe", e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-border
                           bg-background text-sm text-foreground
                           focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none transition-colors
                           [&_option]:bg-background [&_option]:text-foreground"
              >
                <option value="">Select or type below...</option>
                {VIBE_PRESETS.map((v) => (
                  <option key={v} value={v}>{v}</option>
                ))}
              </select>
              <input
                value={value.vibe && !VIBE_PRESETS.includes(value.vibe) ? value.vibe : ""}
                onChange={(e) => update("vibe", e.target.value)}
                placeholder="Custom vibe..."
                maxLength={100}
                className="w-full mt-1 px-3 py-1.5 rounded-lg border border-border
                           bg-muted/20 text-xs text-foreground placeholder-muted-foreground/40
                           focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none transition-colors"
              />
            </div>
          </div>

          {/* Avatar URL */}
          <div>
            <label className="block text-xs text-muted-foreground mb-1">
              Avatar URL
              <span className="text-muted-foreground/50 ml-1">(optional image URL)</span>
            </label>
            <input
              value={value.avatar || ""}
              onChange={(e) => update("avatar", e.target.value)}
              placeholder="https://example.com/avatar.png"
              className="w-full px-3 py-2 rounded-lg border border-border
                         bg-muted/30 text-sm text-foreground placeholder-muted-foreground
                         focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none transition-colors"
            />
            {value.avatar && (
              <div className="mt-2 flex items-center gap-2">
                <img
                  src={value.avatar}
                  alt="Avatar preview"
                  className="w-8 h-8 rounded-full object-cover border border-border"
                  onError={(e) => {
                    (e.target as HTMLImageElement).style.display = "none";
                  }}
                />
                <span className="text-xs text-muted-foreground">Preview</span>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
