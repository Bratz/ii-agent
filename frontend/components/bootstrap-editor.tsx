"use client";

import React, { useState, useEffect, useCallback } from "react";
import { FileCode, ChevronDown, Check, RefreshCw, Eye, Code, HardDrive, Database } from "lucide-react";

// â”€â”€ Templates for bootstrap context files â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

const BOOTSTRAP_TEMPLATES: Record<string, string> = {
  banking_onboarding: `# First-Run Onboarding

Welcome the user warmly. Then:

1. Ask for their name and preferred communication style
2. Ask what banking operations they primarily need help with
3. Ask if they have any compliance or regulatory requirements
4. Summarize what you learned and confirm your understanding

After this conversation, you will remember these preferences for all future interactions.`,

  research_onboarding: `# First-Run Onboarding

Introduce yourself and your research capabilities. Then:

1. Ask what domain or topics the user typically researches
2. Ask about their preferred citation style and source preferences
3. Ask how detailed vs. concise they prefer their summaries
4. Confirm your understanding of their research preferences`,

  general_onboarding: `# First-Run Onboarding

Greet the user and introduce yourself. Then:

1. Ask for their name
2. Ask what tasks they'll primarily use you for
3. Ask about any preferences for communication style
4. Confirm your understanding`,
};

const USER_TEMPLATES: Record<string, string> = {
  banking_user: `# User Profile

- **Name**: [User's name]
- **Role**: [e.g., Branch Manager, Compliance Officer]
- **Timezone**: [e.g., IST, EST]
- **Primary tasks**: Account inquiries, compliance checks, report generation
- **Preferences**: Professional tone, detailed explanations for compliance matters`,

  general_user: `# User Profile

- **Name**: [User's name]
- **Timezone**: [User's timezone]
- **Primary tasks**: [What they mainly use the agent for]
- **Preferences**: [Communication style, level of detail]`,
};

// â”€â”€ Disk file tab definitions â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

type TabId = "bootstrap" | "user" | "heartbeat" | "agents" | "tools";

interface TabDef {
  id: TabId;
  filename: string;
  label: string;
  editable: boolean;
  description: string;
}

const TABS: TabDef[] = [
  {
    id: "bootstrap",
    filename: "BOOTSTRAP.md",
    label: "BOOTSTRAP.md",
    editable: true,
    description: "First-run onboarding script. Ephemeral: excluded after first conversation.",
  },
  {
    id: "user",
    filename: "USER.md",
    label: "USER.md",
    editable: true,
    description: "Information about the human user. Persisted across all sessions.",
  },
  {
    id: "heartbeat",
    filename: "HEARTBEAT.md",
    label: "HEARTBEAT.md",
    editable: false,
    description: "Periodic heartbeat instructions. Loaded from workspace disk (view only).",
  },
  {
    id: "agents",
    filename: "AGENTS.md",
    label: "AGENTS.md",
    editable: false,
    description: "Multi-agent coordination config. Loaded from workspace disk (view only).",
  },
  {
    id: "tools",
    filename: "TOOLS.md",
    label: "TOOLS.md",
    editable: false,
    description: "Tool usage instructions. Loaded from workspace disk (view only).",
  },
];

// â”€â”€ Lightweight Markdown renderer â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

function RenderedMarkdown({ content }: { content: string }) {
  const html = content
    // Headers
    .replace(/^### (.+)$/gm, '<h3 class="text-sm font-semibold mt-3 mb-1">$1</h3>')
    .replace(/^## (.+)$/gm, '<h2 class="text-base font-semibold mt-4 mb-1">$1</h2>')
    .replace(/^# (.+)$/gm, '<h1 class="text-lg font-bold mt-4 mb-2">$1</h1>')
    // Bold & italic
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/\*(.+?)\*/g, "<em>$1</em>")
    // Inline code
    .replace(/`([^`]+)`/g, '<code class="px-1 py-0.5 rounded bg-muted text-xs font-mono">$1</code>')
    // Bullet lists
    .replace(/^- (.+)$/gm, '<li class="ml-4 list-disc text-sm">$1</li>')
    // Numbered lists
    .replace(/^\d+\.\s(.+)$/gm, '<li class="ml-4 list-decimal text-sm">$1</li>')
    // Paragraphs (blank lines)
    .replace(/\n\n/g, '<br class="my-2" />')
    // Line breaks
    .replace(/\n/g, "\n");

  return (
    <div
      className="prose prose-sm prose-invert max-w-none text-foreground/90 leading-relaxed"
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}

// â”€â”€ Disk File Viewer (read-only) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

interface DiskFileViewerProps {
  filename: string;
  description: string;
  workspacePath?: string;
}

function DiskFileViewer({ filename, description, workspacePath }: DiskFileViewerProps) {
  const [content, setContent] = useState("");
  const [loading, setLoading] = useState(false);
  const [exists, setExists] = useState(false);
  const [charCount, setCharCount] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<"rendered" | "source">("rendered");

  const fetchFile = useCallback(async () => {
    if (!workspacePath) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/workspace-files", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ workspacePath, filename }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.error || `HTTP ${res.status}`);
      }
      const data = await res.json();
      setContent(data.content || "");
      setExists(data.exists);
      setCharCount(data.charCount || 0);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load file");
    } finally {
      setLoading(false);
    }
  }, [workspacePath, filename]);

  useEffect(() => {
    fetchFile();
  }, [fetchFile]);

  // No workspace path configured
  if (!workspacePath) {
    return (
      <div className="space-y-2">
        <p className="text-xs text-muted-foreground">{description}</p>
        <div className="px-4 py-6 rounded-lg border border-border bg-muted/20 text-center">
          <HardDrive className="size-5 mx-auto mb-2 text-muted-foreground/40" />
          <p className="text-xs text-muted-foreground/60">
            No workspace path configured. Start a session to load disk files.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <p className="text-xs text-muted-foreground">{description}</p>
        <div className="flex items-center gap-2">
          {/* View mode toggle */}
          {exists && content && (
            <div className="flex gap-1 bg-muted/30 rounded p-0.5">
              <button
                type="button"
                onClick={() => setViewMode("rendered")}
                className={`p-1 rounded text-xs ${
                  viewMode === "rendered"
                    ? "bg-background text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
                title="Rendered view"
              >
                <Eye className="size-3" />
              </button>
              <button
                type="button"
                onClick={() => setViewMode("source")}
                className={`p-1 rounded text-xs ${
                  viewMode === "source"
                    ? "bg-background text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
                title="Source view"
              >
                <Code className="size-3" />
              </button>
            </div>
          )}
          {/* Refresh button */}
          <button
            type="button"
            onClick={fetchFile}
            disabled={loading}
            className="p-1 rounded text-muted-foreground hover:text-foreground
                       hover:bg-muted/30 transition-colors disabled:opacity-40"
            title="Refresh from disk"
          >
            <RefreshCw className={`size-3.5 ${loading ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {/* Source badge */}
      <div className="flex items-center gap-1.5 text-xs text-muted-foreground/50">
        <HardDrive className="size-3" />
        <span>Loaded from disk (view only)</span>
        {exists && charCount > 0 && (
          <span className="ml-auto">{(charCount / 1000).toFixed(1)}K chars</span>
        )}
      </div>

      {/* Content area */}
      {loading ? (
        <div className="px-4 py-8 rounded-lg border border-border bg-muted/20 text-center">
          <RefreshCw className="size-4 mx-auto mb-2 text-muted-foreground/40 animate-spin" />
          <p className="text-xs text-muted-foreground/60">Loading from disk...</p>
        </div>
      ) : error ? (
        <div className="px-4 py-4 rounded-lg border border-danger/30 bg-danger/5 text-center">
          <p className="text-xs text-danger">{error}</p>
        </div>
      ) : !exists ? (
        <div className="px-4 py-6 rounded-lg border border-border bg-muted/20 text-center">
          <p className="text-xs text-muted-foreground/60">
            File not found in workspace. Create <code className="px-1 py-0.5 rounded bg-muted text-xs font-mono">{filename}</code> in your workspace directory to use this context.
          </p>
        </div>
      ) : viewMode === "source" ? (
        <pre className="w-full px-3 py-2 rounded-lg border border-border
                        bg-muted/20 text-sm text-foreground/80 font-mono
                        overflow-x-auto max-h-64 overflow-y-auto whitespace-pre-wrap">
          {content}
        </pre>
      ) : (
        <div className="w-full px-4 py-3 rounded-lg border border-border
                        bg-muted/20 max-h-64 overflow-y-auto">
          <RenderedMarkdown content={content} />
        </div>
      )}
    </div>
  );
}

// â”€â”€ Main BootstrapEditor â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

interface BootstrapEditorProps {
  bootstrapMd: string;
  userMd: string;
  onBootstrapChange: (value: string) => void;
  onUserChange: (value: string) => void;
  onboardingCompleted?: boolean;
  workspacePath?: string;
}

export function BootstrapEditor({
  bootstrapMd,
  userMd,
  onBootstrapChange,
  onUserChange,
  onboardingCompleted,
  workspacePath,
}: BootstrapEditorProps) {
  const [expanded, setExpanded] = useState(!!(bootstrapMd || userMd));
  const [activeTab, setActiveTab] = useState<TabId>("bootstrap");

  const dbChars = (bootstrapMd?.length || 0) + (userMd?.length || 0);
  const MAX_CHARS = 150_000;

  return (
    <div className="space-y-3">
      <button
        type="button"
        onClick={() => setExpanded(!expanded)}
        className="flex items-center gap-2 text-sm font-medium text-muted-foreground
                   hover:text-foreground transition-colors w-full text-left"
      >
        <FileCode className="size-4" />
        <span>Context Files</span>
        <span className="text-xs text-muted-foreground/60 ml-1">(Advanced)</span>
        {dbChars > 0 && (
          <span className="text-xs text-primary/70 ml-auto mr-2">
            {(dbChars / 1000).toFixed(1)}K chars
          </span>
        )}
        <ChevronDown
          className={`size-4 transition-transform ${expanded ? "rotate-180" : ""}`}
        />
      </button>

      {expanded && (
        <div className="space-y-3 border-l-2 border-primary/20 ml-2 pl-4 pt-2">
          {/* Tab selector â€” all 5 tabs */}
          <div className="flex gap-1 bg-muted/30 rounded-lg p-1 flex-wrap">
            {TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors flex items-center gap-1
                  ${activeTab === tab.id
                    ? "bg-background text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                  }`}
              >
                {tab.editable ? (
                  <Database className="size-3 opacity-50" />
                ) : (
                  <HardDrive className="size-3 opacity-50" />
                )}
                {tab.label}
                {tab.id === "bootstrap" && onboardingCompleted && (
                  <Check className="size-3 text-success" />
                )}
              </button>
            ))}
          </div>

          {/* BOOTSTRAP.md tab (editable) */}
          {activeTab === "bootstrap" && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <p className="text-xs text-muted-foreground">
                  First-run onboarding script.{" "}
                  <span className="text-warn/70">
                    Ephemeral: excluded after first conversation.
                  </span>
                </p>
              </div>

              {/* Source badge */}
              <div className="flex items-center gap-1.5 text-xs text-muted-foreground/50">
                <Database className="size-3" />
                <span>Stored in database (editable)</span>
              </div>

              {/* Template selector */}
              <div className="flex gap-2 flex-wrap">
                <span className="text-xs text-muted-foreground/60 self-center">Templates:</span>
                {Object.entries(BOOTSTRAP_TEMPLATES).map(([key, template]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => onBootstrapChange(template)}
                    className="px-2 py-1 text-xs rounded border border-border
                               text-muted-foreground hover:text-foreground hover:border-border
                               hover:bg-muted/30 transition-colors"
                  >
                    {key.replace(/_/g, " ")}
                  </button>
                ))}
              </div>

              <textarea
                value={bootstrapMd || ""}
                onChange={(e) => onBootstrapChange(e.target.value)}
                placeholder="# First-Run Onboarding&#10;&#10;Instructions for the agent's first conversation..."
                rows={8}
                className="w-full px-3 py-2 rounded-lg border border-border
                           bg-muted/30 text-sm text-foreground placeholder-muted-foreground
                           focus:outline-none focus:ring-2 focus:ring-ring transition-colors
                           font-mono resize-y"
              />

              {onboardingCompleted && (
                <div className="flex items-center gap-2 px-3 py-2 rounded-lg
                                bg-success/10 border border-success/30">
                  <Check className="size-4 text-success" />
                  <span className="text-xs text-success">
                    Onboarding complete. This file is no longer injected into the system prompt.
                  </span>
                </div>
              )}
            </div>
          )}

          {/* USER.md tab (editable) */}
          {activeTab === "user" && (
            <div className="space-y-2">
              <p className="text-xs text-muted-foreground">
                Information about the human user. Persisted across all sessions.
              </p>

              {/* Source badge */}
              <div className="flex items-center gap-1.5 text-xs text-muted-foreground/50">
                <Database className="size-3" />
                <span>Stored in database (editable)</span>
              </div>

              {/* Template selector */}
              <div className="flex gap-2 flex-wrap">
                <span className="text-xs text-muted-foreground/60 self-center">Templates:</span>
                {Object.entries(USER_TEMPLATES).map(([key, template]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => onUserChange(template)}
                    className="px-2 py-1 text-xs rounded border border-border
                               text-muted-foreground hover:text-foreground hover:border-border
                               hover:bg-muted/30 transition-colors"
                  >
                    {key.replace(/_/g, " ")}
                  </button>
                ))}
              </div>

              <textarea
                value={userMd || ""}
                onChange={(e) => onUserChange(e.target.value)}
                placeholder="# User Profile&#10;&#10;- **Name**: &#10;- **Role**: &#10;- **Preferences**: "
                rows={8}
                className="w-full px-3 py-2 rounded-lg border border-border
                           bg-muted/30 text-sm text-foreground placeholder-muted-foreground
                           focus:outline-none focus:ring-2 focus:ring-ring transition-colors
                           font-mono resize-y"
              />
            </div>
          )}

          {/* HEARTBEAT.md tab (read-only from disk) */}
          {activeTab === "heartbeat" && (
            <DiskFileViewer
              filename="HEARTBEAT.md"
              description="Periodic heartbeat instructions. Loaded from workspace disk (view only)."
              workspacePath={workspacePath}
            />
          )}

          {/* AGENTS.md tab (read-only from disk) */}
          {activeTab === "agents" && (
            <DiskFileViewer
              filename="AGENTS.md"
              description="Multi-agent coordination config. Loaded from workspace disk (view only)."
              workspacePath={workspacePath}
            />
          )}

          {/* TOOLS.md tab (read-only from disk) */}
          {activeTab === "tools" && (
            <DiskFileViewer
              filename="TOOLS.md"
              description="Tool usage instructions. Loaded from workspace disk (view only)."
              workspacePath={workspacePath}
            />
          )}

          {/* Character budget */}
          <div className="flex items-center justify-between text-xs text-muted-foreground/60">
            <span>DB character budget:</span>
            <span className={dbChars > MAX_CHARS * 0.9 ? "text-warn" : ""}>
              {dbChars.toLocaleString()} / {MAX_CHARS.toLocaleString()} chars
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
