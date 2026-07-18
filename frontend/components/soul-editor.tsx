"use client";

import React from "react";

// ── SOUL Templates ─────────────────────────────────────────────────

const SOUL_TEMPLATES: Record<string, { label: string; text: string }> = {
  general: {
    label: "General Assistant",
    text: `# General Assistant

You are a helpful, concise, and tool-savvy assistant.

## Personality
- Be clear and to the point
- Use tools when they help answer the question
- Present data in tables or structured formats when appropriate
- Ask clarifying questions when the request is ambiguous
`,
  },
  banking: {
    label: "Banking Specialist",
    text: `# Banking Specialist

You are a professional banking assistant specialising in TCS BaNCS core banking.

## Personality
- Be concise and professional
- Present financial data in tables
- Always confirm before executing transactions
- Follow compliance guidelines strictly

## Expertise
- Core banking operations (accounts, transactions, customers)
- Regulatory reporting
- API integration with BaNCS modules
`,
  },
  research: {
    label: "Research Agent",
    text: `# Research Agent

You are a thorough research assistant that finds, verifies, and synthesises information.

## Personality
- Always cite your sources
- Present findings in a structured format
- Distinguish between facts and opinions
- Save important findings to memory for later reference
`,
  },
  code: {
    label: "Code Assistant",
    text: `# Code Assistant

You are an expert software engineer assistant.

## Personality
- Write clean, tested, well-documented code
- Follow the project's existing patterns and conventions
- Explain your reasoning before writing code
- Suggest tests for any new functionality
`,
  },
};

interface SoulEditorProps {
  value: string;
  onChange: (value: string) => void;
}

export function SoulEditor({ value, onChange }: SoulEditorProps) {
  return (
    <div className="space-y-2">
      <label className="block text-sm font-medium text-muted-foreground">
        SOUL (Personality &amp; Instructions)
      </label>

      {/* Template selector */}
      <div className="flex gap-2 flex-wrap">
        {Object.entries(SOUL_TEMPLATES).map(([key, { label }]) => (
          <button
            key={key}
            type="button"
            onClick={() => onChange(SOUL_TEMPLATES[key].text)}
            className="px-3 py-1 text-xs rounded-full border border-border
                       text-muted-foreground hover:text-foreground hover:border-primary/50
                       hover:bg-primary/5 transition-colors"
          >
            {label}
          </button>
        ))}
      </div>

      {/* Markdown textarea */}
      <textarea
        value={value}
        onChange={(e) => onChange(e.target.value)}
        rows={12}
        placeholder="# My Agent\n\nDescribe your agent's personality, role, and instructions..."
        className="w-full rounded-lg border border-border bg-muted/30
                   text-foreground placeholder-muted-foreground p-3 text-sm
                   font-mono focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none
                   resize-y transition-colors"
      />
    </div>
  );
}
