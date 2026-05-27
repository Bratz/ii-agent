"use client";

import React from "react";
import { AgentDefinition } from "@/typings/agent";

interface AgentCardProps {
  agent: AgentDefinition;
  onChat: (agent: AgentDefinition) => void;
  onEdit: (agent: AgentDefinition) => void;
  onDelete: (agent: AgentDefinition) => void;
}

export function AgentCard({ agent, onChat, onEdit, onDelete }: AgentCardProps) {
  const modelShort = agent.model_name.split("/").pop()?.split("@")[0] || agent.model_name;
  const skillCount = agent.skill_count ?? agent.skills?.length ?? 0;
  const identity = agent.identity;
  const displayName = identity?.name || agent.name;
  const emoji = identity?.emoji || "🤖";

  return (
    <div className="flex flex-col gap-2 p-4 surface-1
                    hover:border-border-2 transition-colors duration-200">
      {/* Header with identity */}
      <div className="flex items-start justify-between">
        <div className="flex items-center gap-2.5">
          {/* Avatar or emoji */}
          {identity?.avatar ? (
            <img
              src={identity.avatar}
              alt={displayName}
              className="w-8 h-8 rounded-full object-cover border border-border/50 flex-shrink-0"
              onError={(e) => {
                // Fallback to emoji on load error
                const target = e.target as HTMLImageElement;
                target.style.display = "none";
                target.nextElementSibling?.classList.remove("hidden");
              }}
            />
          ) : null}
          <span
            className={`text-xl flex-shrink-0 ${identity?.avatar ? "hidden" : ""}`}
            role="img"
            aria-label="agent emoji"
          >
            {emoji}
          </span>
          <div className="min-w-0">
            <h3 className="text-sm font-semibold text-foreground truncate">{displayName}</h3>
            {agent.description && (
              <p className="text-xs text-muted-foreground mt-0.5 line-clamp-2">{agent.description}</p>
            )}
          </div>
        </div>
        <button
          onClick={() => onDelete(agent)}
          className="text-muted-foreground hover:text-destructive text-xs p-1 transition-colors flex-shrink-0"
          title="Delete agent"
          aria-label="Delete agent"
        >
          ✕
        </button>
      </div>

      {/* Meta badges */}
      <div className="flex gap-2 flex-wrap">
        {identity?.creature && (
          <span className="px-2 py-0.5 rounded-full bg-secondary text-secondary-foreground text-xs border border-border">
            {identity.creature}
          </span>
        )}
        <span className="px-2 py-0.5 rounded-full bg-muted/50 text-muted-foreground text-xs">
          {modelShort}
        </span>
        {skillCount > 0 && (
          <span className="px-2 py-0.5 rounded-full bg-primary/10 text-primary text-xs">
            {skillCount} skill{skillCount !== 1 ? "s" : ""}
          </span>
        )}
        {agent.onboarding_completed === false && agent.bootstrap_prompt_md && (
          <span className="px-2 py-0.5 rounded-full bg-warn-bg text-warn text-xs border border-border">
            Onboarding pending
          </span>
        )}
      </div>

      {/* Actions */}
      <div className="flex gap-2 mt-auto pt-2 border-t border-border/30">
        <button
          onClick={() => onChat(agent)}
          className="flex-1 px-3 py-1.5 text-xs rounded-lg bg-primary text-primary-foreground
                     hover:bg-primary/90 transition-colors font-medium shadow-sm shadow-primary/20"
        >
          Chat
        </button>
        <button
          onClick={() => onEdit(agent)}
          className="flex-1 px-3 py-1.5 text-xs rounded-lg border border-border
                     text-muted-foreground hover:border-primary/50 hover:text-foreground
                     transition-colors"
        >
          Edit
        </button>
      </div>
    </div>
  );
}
