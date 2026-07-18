"use client";

/**
 * Agent Library — full-width main-content view.
 *
 * Replaces the inline accordion list inside <SidebarButton>. Mounted by
 * <HomeContent> when `mainView === "agents"`. Click an agent → chat or edit;
 * Create New Agent button at the top.
 */

import { useCallback, useEffect, useState } from "react";
import { Bot, Plus, MessageCircle, Pencil, Trash2, ArrowLeft, Loader2, Clock } from "lucide-react";
import Cookies from "js-cookie";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { AgentAvatar } from "@/components/inter-agent-thread";
import { useAgentApi } from "@/hooks/use-agent-api";
import { AgentDefinition, ScheduledTaskDefinition, CRON_PRESETS } from "@/typings/agent";

/** Convert a cron expression to a friendly label using known presets,
 *  fall back to the raw expression for custom schedules. */
function cronToHuman(expr: string): string {
  const preset = CRON_PRESETS.find((p) => p.value === expr);
  return preset ? preset.label : expr;
}

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

interface AgentLibraryViewProps {
  onChat: (agentId: string) => void;
  onEdit: (agentId: string) => void;
  onCreate: () => void;
  onBack: () => void;
}

export default function AgentLibraryView({
  onChat,
  onEdit,
  onCreate,
  onBack,
}: AgentLibraryViewProps) {
  const [agents, setAgents] = useState<AgentDefinition[]>([]);
  const [loading, setLoading] = useState(true);
  // agentId -> scheduled tasks for that agent. Populated in parallel
  // after the agent list loads. Empty arrays mean "fetched, no tasks".
  // Missing keys mean "still loading or fetch failed".
  const [tasksByAgent, setTasksByAgent] = useState<Record<string, ScheduledTaskDefinition[]>>({});
  const deviceId = Cookies.get("device_id") || "";
  const { deleteAgent } = useAgentApi();

  const fetchAgents = useCallback(async () => {
    if (!deviceId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const res = await fetch(
        `${API_URL}/api/agents?owner_id=${encodeURIComponent(deviceId)}`,
      );
      if (res.ok) {
        const data = await res.json();
        setAgents(data.agents || []);
      }
    } catch (err) {
      console.error("Failed to fetch agents:", err);
    } finally {
      setLoading(false);
    }
  }, [deviceId]);

  useEffect(() => {
    fetchAgents();
  }, [fetchAgents]);

  // Fan out scheduled-task fetches in parallel once we know the agent
  // IDs. Backend has only a per-agent endpoint
  // (/api/agents/{id}/scheduled-tasks); 29 agents × small JSON ≈ negligible
  // cost and keeps the card render simple. Promise.allSettled so one
  // failed fetch doesn't poison the rest.
  useEffect(() => {
    if (!agents.length) return;
    let cancelled = false;
    (async () => {
      const results = await Promise.allSettled(
        agents.map((a) =>
          fetch(`${API_URL}/api/agents/${a.id}/scheduled-tasks`).then(
            (r) => (r.ok ? r.json() : { scheduled_tasks: [] }),
          ),
        ),
      );
      if (cancelled) return;
      const map: Record<string, ScheduledTaskDefinition[]> = {};
      results.forEach((res, i) => {
        const aid = agents[i].id;
        if (res.status === "fulfilled") {
          map[aid] = (res.value?.scheduled_tasks as ScheduledTaskDefinition[]) || [];
        }
      });
      setTasksByAgent(map);
    })();
    return () => { cancelled = true; };
  }, [agents]);

  const handleDelete = async (agent: AgentDefinition) => {
    if (!confirm(`Delete agent "${agent.identity?.name || agent.name}"? This cannot be undone.`)) return;
    try {
      await deleteAgent(agent.id);
      await fetchAgents();
    } catch (err) {
      console.error("Failed to delete agent:", err);
    }
  };

  return (
    <div className="w-full max-w-6xl px-6 pt-20 pb-8 mx-auto">
      {/* Header */}
      <div className="flex items-center justify-between mb-6">
        <div className="flex items-center gap-3">
          <Button variant="ghost" size="icon" onClick={onBack} title="Back to chat">
            <ArrowLeft className="size-5" />
          </Button>
          <Bot className="size-6 text-foreground" aria-hidden="true" />
          <h1 className="text-2xl font-semibold text-foreground tracking-tight">
            Agent Library
          </h1>
          <span className="text-sm text-muted-foreground ml-2">
            {agents.length} {agents.length === 1 ? "agent" : "agents"}
          </span>
        </div>
        <Button onClick={onCreate} className="gap-1.5">
          <Plus className="size-4" />
          New Agent
        </Button>
      </div>

      {/* Body */}
      {loading ? (
        <div className="flex justify-center py-16">
          <Loader2 className="size-8 text-muted-foreground animate-spin" />
        </div>
      ) : agents.length === 0 ? (
        <div className="text-center py-20 text-muted-foreground">
          <Bot className="size-12 mx-auto mb-3 opacity-30" />
          <p className="text-lg font-medium mb-1">No agents yet</p>
          <p className="text-sm mb-4">Create your first agent to get started.</p>
          <Button onClick={onCreate} className="gap-1.5">
            <Plus className="size-4" />
            Create Agent
          </Button>
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {agents.map((agent) => {
            const identity = agent.identity;
            const displayName = identity?.name || agent.name;
            const skillCount = (agent as any).skill_count ?? agent.skills?.length ?? 0;
            const modelShort = (agent as any).model
              ? (agent as any).model
                  .replace(/^(claude-|gpt-|gemini-)/, "")
                  .split("-")
                  .slice(0, 2)
                  .join("-")
              : null;
            return (
              <div
                key={agent.id}
                className={cn(
                  // flex-col + flex-1 spacer below pin the action row to
                  // the card bottom regardless of description length.
                  "p-4 rounded-lg transition-all group flex flex-col",
                  "bg-card border border-border",
                  // Hover: ring sits outside the border box (no layout
                  // shift) + brighter border + stronger shadow. Triple-cue
                  // so the lift is obvious without being noisy.
                  "hover:border-foreground/60 hover:ring-2 hover:ring-foreground/15 hover:shadow-lg",
                )}
              >
                <div className="flex items-start gap-3 mb-3">
                  {identity?.avatar ? (
                    <img
                      src={identity.avatar}
                      alt={displayName}
                      className="w-12 h-12 rounded-full object-cover border-2 border-border/50 shadow-sm flex-shrink-0"
                    />
                  ) : (
                    <AgentAvatar name={displayName} emoji={identity?.emoji} size="lg" />
                  )}
                  <div className="min-w-0 flex-1">
                    <h3 className="text-base font-semibold text-foreground truncate">
                      {displayName}
                    </h3>
                    {identity?.creature && (
                      <p className="text-xs text-primary/80 line-clamp-2 leading-snug mt-0.5">
                        {identity.creature}
                      </p>
                    )}
                  </div>
                </div>

                {/* Description / soul preview — min-height reserves space
                    so cards in the same row align their action rows.
                    leading-snug matches OfficeCard for cross-grid rhyme. */}
                {((agent as any).description || agent.soul_text) ? (
                  <p className="text-xs text-muted-foreground line-clamp-3 mb-3 leading-snug min-h-[3rem]">
                    {(agent as any).description || agent.soul_text?.slice(0, 200)}
                  </p>
                ) : (
                  <div className="min-h-[3rem] mb-3" aria-hidden="true" />
                )}

                {/* Spacer that grows so the action row pins to bottom */}
                <div className="flex-1" />

                {/* Badges */}
                {(() => {
                  const tasks = tasksByAgent[agent.id] || [];
                  const enabledTasks = tasks.filter((t) => t.is_enabled);
                  return (
                    <>
                      <div className="flex items-center gap-1.5 mb-2 flex-wrap">
                        {modelShort && (
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-muted/50 text-muted-foreground border border-border">
                            {modelShort}
                          </span>
                        )}
                        {skillCount > 0 && (
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-primary/10 text-primary border border-primary/15">
                            {skillCount} skill{skillCount !== 1 ? "s" : ""}
                          </span>
                        )}
                        {tasks.length > 0 && (
                          <span
                            className="text-[10px] px-1.5 py-0.5 rounded bg-warn/10 text-warn dark:text-warn border border-warn/20 flex items-center gap-1"
                            title={`${enabledTasks.length}/${tasks.length} scheduled task${tasks.length !== 1 ? "s" : ""} enabled`}
                          >
                            <Clock className="size-3" />
                            {tasks.length} scheduled
                          </span>
                        )}
                      </div>

                      {/* Scheduled-task preview — top 2, with "+N more" tail */}
                      {tasks.length > 0 && (
                        <div className="mb-3 space-y-1">
                          {tasks.slice(0, 2).map((task) => {
                            const dot =
                              task.last_run_status === "ok"
                                ? "bg-success"
                                : task.last_run_status === "error"
                                  ? "bg-danger"
                                  : "bg-muted-foreground/40";
                            return (
                              <div
                                key={task.id}
                                className={cn(
                                  "flex items-center gap-1.5 text-[11px]",
                                  task.is_enabled ? "text-muted-foreground" : "text-muted-foreground/50 italic",
                                )}
                                title={`${task.name} — ${cronToHuman(task.cron_expression)}${task.last_run_status ? ` · last: ${task.last_run_status}` : ""}`}
                              >
                                <span className={cn("w-1.5 h-1.5 rounded-full flex-shrink-0", dot)} />
                                <span className="truncate flex-1">{task.name}</span>
                                <span className="text-[10px] opacity-70 flex-shrink-0">
                                  {cronToHuman(task.cron_expression)}
                                </span>
                              </div>
                            );
                          })}
                          {tasks.length > 2 && (
                            <div className="text-[10px] text-muted-foreground/60 pl-3">
                              +{tasks.length - 2} more
                            </div>
                          )}
                        </div>
                      )}
                    </>
                  );
                })()}

                {/* Actions */}
                <div className="flex gap-1.5">
                  <button
                    onClick={() => onChat(agent.id)}
                    className={cn(
                      "flex-1 flex items-center justify-center gap-1.5 px-3 py-1.5 text-xs rounded",
                      "bg-primary/90 text-primary-foreground hover:bg-primary",
                      "border border-primary/30 transition-all cursor-pointer font-medium",
                    )}
                  >
                    <MessageCircle className="size-3.5" />
                    Chat
                  </button>
                  <button
                    onClick={() => onEdit(agent.id)}
                    className={cn(
                      "px-2 py-1.5 rounded transition-all cursor-pointer",
                      "bg-muted/30 border border-border/50",
                      "hover:bg-muted hover:border-primary/40 hover:text-primary",
                    )}
                    title="Edit"
                  >
                    <Pencil className="size-3.5" />
                  </button>
                  <button
                    onClick={() => handleDelete(agent)}
                    className={cn(
                      "px-2 py-1.5 rounded transition-all cursor-pointer",
                      "bg-muted/30 border border-border/50",
                      "hover:bg-destructive/10 hover:border-destructive/40 hover:text-destructive",
                    )}
                    title="Delete"
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
