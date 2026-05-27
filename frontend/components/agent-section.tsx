"use client";

import React, { useEffect, useState, useCallback } from "react";
import Cookies from "js-cookie";
import {
  AgentDefinition,
  CreateAgentRequest,
  SkillDefinition,
} from "@/typings/agent";
import { useAgentApi } from "@/hooks/use-agent-api";
import { useAppContext } from "@/context/app-context";
import { AgentCard } from "./agent-card";
import { AgentForm } from "./agent-form";

interface AgentSectionProps {
  /** Called when user selects an agent (for edit, etc.) */
  onSelectAgent: (agentId: string) => void;
  /** Called when user clicks "Chat" on an agent card */
  onChatWithAgent: (agentId: string) => void;
  /** Available models from backend */
  availableModels?: string[];
}

export default function AgentSection({ onSelectAgent, onChatWithAgent, availableModels }: AgentSectionProps) {
  const { state } = useAppContext();
  const {
    loading,
    createAgent,
    listAgents,
    getAgent,
    updateAgent,
    deleteAgent,
    createSkill,
  } = useAgentApi();

  const [agents, setAgents] = useState<AgentDefinition[]>([]);
  const [showForm, setShowForm] = useState(false);
  const [editingAgent, setEditingAgent] = useState<AgentDefinition | undefined>();

  const ownerId = Cookies.get("device_id") || "default-user";

  // Load agents on mount
  const loadAgents = useCallback(async () => {
    try {
      const result = await listAgents(ownerId);
      setAgents(result.agents);
    } catch {
      // Silently fail â€” user just sees empty list
    }
  }, [listAgents, ownerId]);

  useEffect(() => {
    loadAgents();
  }, [loadAgents]);

  // â”€â”€ Handlers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  const handleCreate = async (
    data: CreateAgentRequest,
    skills: SkillDefinition[]
  ) => {
    const agent = await createAgent(data);
    // Create skills sequentially (they need the agent ID)
    for (const skill of skills) {
      await createSkill(agent.id, {
        name: skill.name,
        description: skill.description,
        skill_text: skill.skill_text,
      });
    }
    setShowForm(false);
    await loadAgents();
  };

  const handleEdit = async (
    data: CreateAgentRequest,
    _skills: SkillDefinition[]
  ) => {
    if (!editingAgent) return;
    await updateAgent(editingAgent.id, data);
    // Skills are managed inline by the SkillEditor (API calls happen directly)
    setEditingAgent(undefined);
    setShowForm(false);
    await loadAgents();
  };

  const handleDelete = async (agent: AgentDefinition) => {
    if (!confirm(`Delete agent "${agent.name}"? This cannot be undone.`)) return;
    await deleteAgent(agent.id);
    await loadAgents();
  };

  const handleEditClick = async (agent: AgentDefinition) => {
    // Load full agent details (with skills)
    const full = await getAgent(agent.id);
    setEditingAgent(full);
    setShowForm(true);
    onSelectAgent(agent.id);
  };

  const handleCancelForm = () => {
    setShowForm(false);
    setEditingAgent(undefined);
  };

  // â”€â”€ Render â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  return (
    <div className="w-full max-w-4xl mx-auto mt-8">
      {/* Section header */}
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-base font-semibold text-foreground">Your Agents</h2>
        {!showForm && (
          <button
            onClick={() => {
              setEditingAgent(undefined);
              setShowForm(true);
            }}
            className="px-4 py-1.5 text-sm rounded-lg border border-border
                       text-muted-foreground hover:border-primary/50 hover:text-foreground
                       hover:bg-primary/5 transition-colors"
          >
            + Create New Agent
          </button>
        )}
      </div>

      {/* Agent creation / edit form */}
      {showForm && (
        <div className="mb-6">
          <AgentForm
            agent={editingAgent}
            ownerId={ownerId}
            availableModels={availableModels}
            workspacePath={state.workspaceInfo || undefined}
            onSubmit={editingAgent ? handleEdit : handleCreate}
            onCancel={handleCancelForm}
          />
        </div>
      )}

      {/* Agent grid */}
      {agents.length === 0 && !loading && !showForm && (
        <div className="text-center py-12 text-muted-foreground text-sm glass-subtle rounded-lg">
          No agents yet. Create one to get started, or use the sidebar.
        </div>
      )}

      {agents.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {agents.map((agent) => (
            <AgentCard
              key={agent.id}
              agent={agent}
              onChat={() => onChatWithAgent(agent.id)}
              onEdit={() => handleEditClick(agent)}
              onDelete={() => handleDelete(agent)}
            />
          ))}
        </div>
      )}
    </div>
  );
}
