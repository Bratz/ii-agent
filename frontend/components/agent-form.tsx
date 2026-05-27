"use client";

import React, { useState } from "react";
import {
  FileText,
  User,
  Settings,
  Wrench,
} from "lucide-react";
import {
  AgentDefinition,
  AgentIdentity,
  CreateAgentRequest,
  SkillDefinition,
  ScheduledTaskDefinition,
  ToolCategory,
  RoutingConfig,
  AVAILABLE_MODELS,
} from "@/typings/agent";
import { SoulEditor } from "./soul-editor";
import { ToolConfig } from "./tool-config";
import { SkillEditor } from "./skill-editor";
import { IdentityEditor } from "./identity-editor";
import { BootstrapEditor } from "./bootstrap-editor";
import { ScheduledTasksEditor } from "./scheduled-tasks-editor";

// â”€â”€ Model groups (Anthropic-first) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

const MODEL_GROUPS: { label: string; models: string[] }[] = [
  {
    label: "Claude (Anthropic)",
    models: AVAILABLE_MODELS.filter((m) => m.startsWith("claude")),
  },
  {
    label: "Chutes / DeepSeek",
    models: AVAILABLE_MODELS.filter(
      (m) =>
        m.startsWith("deepseek") ||
        m.startsWith("Qwen") ||
        m.startsWith("chutesai") ||
        m.startsWith("NVIDIA") ||
        m.startsWith("RekaAI")
    ),
  },
  {
    label: "Google Gemini",
    models: AVAILABLE_MODELS.filter(
      (m) => m.startsWith("gemini") || m.startsWith("google/")
    ),
  },
  {
    label: "OpenAI",
    models: AVAILABLE_MODELS.filter((m) => m.startsWith("gpt")),
  },
  {
    label: "Local (Ollama)",
    models: AVAILABLE_MODELS.filter(
      (m) => m.includes(":") && !m.startsWith("google/")
    ),
  },
];

// Default tool config
const DEFAULT_TOOL_CONFIG: Record<ToolCategory, boolean> = {
  deep_research: false,
  pdf: true,
  browser: true,
  exec: false,
  media_generation: false,
  audio_generation: false,
  banking: false,
  pi_coding: false,
  subagent: false,
  cron: false,
};

// â”€â”€ Tab definitions â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

type TabId = "general" | "identity" | "model" | "tools";

const TABS: { id: TabId; label: string; icon: React.ReactNode }[] = [
  { id: "general", label: "General", icon: <FileText className="size-4" /> },
  { id: "identity", label: "Identity", icon: <User className="size-4" /> },
  { id: "model", label: "Model", icon: <Settings className="size-4" /> },
  { id: "tools", label: "Tools & Skills", icon: <Wrench className="size-4" /> },
];

interface AgentFormProps {
  /** If provided, form is in edit mode */
  agent?: AgentDefinition;
  /** Scheduled tasks loaded from API (edit mode) */
  initialScheduledTasks?: ScheduledTaskDefinition[];
  /** Owner ID (device_id) */
  ownerId: string;
  /** Available models (live list from backend) */
  availableModels?: string[];
  /** Workspace path for loading disk-based context files */
  workspacePath?: string;
  onSubmit: (
    data: CreateAgentRequest,
    skills: SkillDefinition[],
    scheduledTasks: ScheduledTaskDefinition[]
  ) => Promise<void>;
  onCancel: () => void;
}

export function AgentForm({
  agent,
  initialScheduledTasks,
  ownerId,
  availableModels,
  workspacePath,
  onSubmit,
  onCancel,
}: AgentFormProps) {
  const isEdit = !!agent;
  const [activeTab, setActiveTab] = useState<TabId>("general");

  const [name, setName] = useState(agent?.name || "");
  const [description, setDescription] = useState(agent?.description || "");
  const [soulText, setSoulText] = useState(agent?.soul_text || "");
  const [modelName, setModelName] = useState(
    agent?.model_name || "claude-sonnet-4@20250514"
  );
  const [thinkingTokens, setThinkingTokens] = useState(
    agent?.thinking_tokens || 10000
  );
  const [toolConfig, setToolConfig] = useState<Record<ToolCategory, boolean>>(
    (agent?.tool_config as Record<ToolCategory, boolean>) || DEFAULT_TOOL_CONFIG
  );
  const [skills, setSkills] = useState<SkillDefinition[]>(agent?.skills || []);
  const [scheduledTasks, setScheduledTasks] = useState<ScheduledTaskDefinition[]>(
    initialScheduledTasks || []
  );

  // Identity (from OpenClaw IDENTITY.md)
  const [identity, setIdentity] = useState<AgentIdentity>(
    agent?.identity || {}
  );

  // Bootstrap context files
  const [bootstrapMd, setBootstrapMd] = useState(agent?.bootstrap_prompt_md || "");
  const [userMd, setUserMd] = useState(agent?.bootstrap_user_md || "");

  // Routing
  const [routingEnabled, setRoutingEnabled] = useState(
    agent?.routing_config?.enabled || false
  );
  const [simpleModel, setSimpleModel] = useState(
    agent?.routing_config?.simple_model || ""
  );
  const [complexModel, setComplexModel] = useState(
    agent?.routing_config?.complex_model || ""
  );
  const [routingThreshold, setRoutingThreshold] = useState(
    agent?.routing_config?.threshold || 0.5
  );

  const [submitting, setSubmitting] = useState(false);

  const models = availableModels || AVAILABLE_MODELS;
  const isClaude = modelName.includes("claude");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !modelName) return;

    setSubmitting(true);
    try {
      const routing: RoutingConfig | undefined = routingEnabled
        ? {
            enabled: true,
            simple_model: simpleModel,
            complex_model: complexModel,
            threshold: routingThreshold,
          }
        : undefined;

      // Only include identity if any field is set
      const hasIdentity = Object.values(identity).some(Boolean);

      await onSubmit(
        {
          name: name.trim(),
          description: description.trim() || undefined,
          soul_text: soulText,
          model_name: modelName,
          thinking_tokens: thinkingTokens,
          routing_config: routing,
          tool_config: toolConfig,
          identity: hasIdentity ? identity : undefined,
          bootstrap_prompt_md: bootstrapMd.trim() || undefined,
          bootstrap_user_md: userMd.trim() || undefined,
          owner_id: ownerId,
        },
        skills,
        scheduledTasks
      );
    } finally {
      setSubmitting(false);
    }
  };

  // â”€â”€ Select styling (shared) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
  const selectClass =
    "w-full px-3 py-2 rounded-lg border border-border/60 bg-background text-[13px] text-foreground " +
    "focus:outline-none focus:ring-2 focus:ring-ring/40 transition-colors " +
    "[&_option]:bg-background [&_option]:text-foreground " +
    "[&_optgroup]:bg-background [&_optgroup]:text-foreground";

  const inputClass =
    "w-full px-3 py-2 rounded-lg border border-border/60 bg-muted/30 text-[13px] text-foreground " +
    "placeholder-muted-foreground/50 focus:outline-none focus:ring-2 focus:ring-ring/40 transition-colors";

  const labelClass = "block text-[13px] font-medium text-muted-foreground mb-1.5";
  const labelSecondary = "text-muted-foreground/50 text-[11px]";

  return (
    <form
      onSubmit={handleSubmit}
      className="flex flex-col glass-strong rounded-lg
                 shadow-2xl overflow-hidden"
      style={{ maxHeight: "calc(100vh - 120px)" }}
    >
      {/* â”€â”€ Header â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="flex items-center justify-between px-6 py-4 border-b border-border/50 glass-medium">
        <h2 className="text-lg font-semibold text-foreground tracking-tight">
          {isEdit ? "Edit Agent" : "Create Your Agent"}
        </h2>
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onCancel}
            className="px-4 py-2 text-[13px] text-muted-foreground hover:text-foreground transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={!name.trim() || submitting}
            className="px-6 py-2 text-[13px] rounded-lg bg-primary text-primary-foreground
                       hover:bg-primary/90 disabled:opacity-40 disabled:cursor-not-allowed
                       transition-colors font-medium shadow-lg shadow-primary/20"
          >
            {submitting ? "Saving..." : isEdit ? "Save Changes" : "Create Agent"}
          </button>
        </div>
      </div>

      {/* â”€â”€ Tab Bar â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="flex border-b border-border/50 glass-subtle">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setActiveTab(tab.id)}
            className={`flex items-center gap-2 px-5 py-3 text-[13px] font-medium transition-colors
              border-b-2 ${
                activeTab === tab.id
                  ? "border-primary text-foreground bg-background/50"
                  : "border-transparent text-muted-foreground hover:text-foreground hover:bg-muted/30"
              }`}
          >
            {tab.icon}
            {tab.label}
          </button>
        ))}
      </div>

      {/* â”€â”€ Tab Content (scrollable) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="flex-1 overflow-y-auto scrollbar-thin p-6">
        {/* â”€â”€ General Tab â”€â”€ */}
        {activeTab === "general" && (
          <div className="space-y-6 max-w-4xl">
            {/* Name & description */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className={labelClass}>
                  Name
                </label>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="My Banking Agent"
                  required
                  className={inputClass}
                />
              </div>
              <div>
                <label className={labelClass}>
                  Description <span className={labelSecondary}>(optional)</span>
                </label>
                <input
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="A helpful banking assistant"
                  className={inputClass}
                />
              </div>
            </div>

            {/* SOUL editor */}
            <SoulEditor value={soulText} onChange={setSoulText} />
          </div>
        )}

        {/* â”€â”€ Identity Tab â”€â”€ */}
        {activeTab === "identity" && (
          <div className="space-y-6 max-w-4xl">
            {/* Identity editor (from OpenClaw IDENTITY.md) */}
            <IdentityEditor value={identity} onChange={setIdentity} />

            {/* Bootstrap context files (BOOTSTRAP.md + USER.md) */}
            <BootstrapEditor
              bootstrapMd={bootstrapMd}
              userMd={userMd}
              onBootstrapChange={setBootstrapMd}
              onUserChange={setUserMd}
              onboardingCompleted={agent?.onboarding_completed}
              workspacePath={workspacePath}
            />
          </div>
        )}

        {/* â”€â”€ Model Tab â”€â”€ */}
        {activeTab === "model" && (
          <div className="space-y-6 max-w-4xl">
            {/* Model selector */}
            <div className="space-y-3">
              <label className={labelClass}>
                Model
              </label>
              <select
                value={modelName}
                onChange={(e) => setModelName(e.target.value)}
                className={selectClass}
              >
                {MODEL_GROUPS.map((group) =>
                  group.models.length > 0 ? (
                    <optgroup key={group.label} label={group.label}>
                      {group.models.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                    </optgroup>
                  ) : null
                )}
                {/* Models not in any group */}
                {models
                  .filter(
                    (m) => !MODEL_GROUPS.some((g) => g.models.includes(m))
                  )
                  .map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
              </select>
            </div>

            {/* Thinking tokens (Claude only) */}
            {isClaude && (
              <div className="space-y-2">
                <label className={labelClass}>
                  Reasoning Effort
                </label>
                <select
                  value={thinkingTokens}
                  onChange={(e) => setThinkingTokens(Number(e.target.value))}
                  className={selectClass}
                >
                  <option value={0}>Standard</option>
                  <option value={10000}>High (10k tokens)</option>
                  <option value={32000}>Very High (32k tokens)</option>
                </select>
              </div>
            )}

            {/* Intelligent routing */}
            <div className="space-y-3 pt-4 border-t border-border">
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={routingEnabled}
                  onChange={(e) => setRoutingEnabled(e.target.checked)}
                  className="rounded border-border bg-muted/30 text-primary
                             focus:ring-ring h-4 w-4"
                />
                <span className="text-[13px] font-medium text-muted-foreground">
                  Enable Intelligent Routing
                </span>
              </label>
              <p className="text-[11px] text-muted-foreground/70 pl-6">
                Route queries to different models based on complexity
              </p>

              {routingEnabled && (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 pl-6 pt-2">
                  <div>
                    <label className="block text-[11px] text-muted-foreground mb-1">
                      Simple Model (Fast)
                    </label>
                    <select
                      value={simpleModel}
                      onChange={(e) => setSimpleModel(e.target.value)}
                      className={selectClass}
                    >
                      <option value="">Select...</option>
                      {models.map((m) => (
                        <option key={m} value={m}>{m}</option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] text-muted-foreground mb-1">
                      Complex Model (Smart)
                    </label>
                    <select
                      value={complexModel}
                      onChange={(e) => setComplexModel(e.target.value)}
                      className={selectClass}
                    >
                      <option value="">Select...</option>
                      {models.map((m) => (
                        <option key={m} value={m}>{m}</option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] text-muted-foreground mb-1">
                      Threshold: {routingThreshold.toFixed(2)}
                    </label>
                    <input
                      type="range"
                      min="0"
                      max="1"
                      step="0.05"
                      value={routingThreshold}
                      onChange={(e) => setRoutingThreshold(Number(e.target.value))}
                      className="w-full accent-primary mt-2"
                    />
                    <div className="flex justify-between text-xs text-muted-foreground mt-1">
                      <span>Simple</span>
                      <span>Complex</span>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* â”€â”€ Tools & Skills Tab â”€â”€ */}
        {activeTab === "tools" && (
          <div className="space-y-6 max-w-4xl">
            {/* Tool config */}
            <ToolConfig value={toolConfig} onChange={setToolConfig} />

            {/* Skills */}
            <div className="pt-4 border-t border-border">
              <SkillEditor skills={skills} onSkillsChange={setSkills} />
            </div>

            {/* Scheduled Tasks */}
            <div className="pt-4 border-t border-border">
              <ScheduledTasksEditor tasks={scheduledTasks} onTasksChange={setScheduledTasks} />
            </div>
          </div>
        )}
      </div>
    </form>
  );
}
