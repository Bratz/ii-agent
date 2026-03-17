"use client";

import { useState, useCallback } from "react";
import {
  AgentDefinition,
  CreateAgentRequest,
  SkillDefinition,
  CreateSkillRequest,
  ScheduledTaskDefinition,
  CreateScheduledTaskRequest,
} from "@/typings/agent";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

/**
 * React hook for agent and skill CRUD operations.
 *
 * Talks to the FastAPI REST endpoints:
 *   POST/GET/PUT/DELETE /api/agents
 *   POST/GET/PUT/DELETE /api/agents/:id/skills
 */
export function useAgentApi() {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // ── Helpers ───────────────────────────────────────────────────────

  const request = useCallback(
    async <T>(url: string, options?: RequestInit): Promise<T> => {
      setLoading(true);
      setError(null);
      try {
        const res = await fetch(`${API_URL}${url}`, {
          headers: { "Content-Type": "application/json" },
          ...options,
        });
        if (!res.ok) {
          const detail = await res.json().catch(() => ({}));
          throw new Error(detail.detail || `HTTP ${res.status}`);
        }
        return (await res.json()) as T;
      } catch (err: any) {
        setError(err.message);
        throw err;
      } finally {
        setLoading(false);
      }
    },
    []
  );

  // ── Agent CRUD ────────────────────────────────────────────────────

  const createAgent = useCallback(
    (data: CreateAgentRequest) =>
      request<AgentDefinition>("/api/agents", {
        method: "POST",
        body: JSON.stringify(data),
      }),
    [request]
  );

  const listAgents = useCallback(
    (ownerId: string) =>
      request<{ agents: AgentDefinition[] }>(`/api/agents?owner_id=${encodeURIComponent(ownerId)}`),
    [request]
  );

  const getAgent = useCallback(
    (agentId: string) =>
      request<AgentDefinition>(`/api/agents/${agentId}`),
    [request]
  );

  const updateAgent = useCallback(
    (agentId: string, data: Partial<AgentDefinition>) =>
      request<AgentDefinition>(`/api/agents/${agentId}`, {
        method: "PUT",
        body: JSON.stringify(data),
      }),
    [request]
  );

  const deleteAgent = useCallback(
    (agentId: string) =>
      request<{ message: string }>(`/api/agents/${agentId}`, {
        method: "DELETE",
      }),
    [request]
  );

  // ── Skill CRUD ────────────────────────────────────────────────────

  const createSkill = useCallback(
    (agentId: string, data: CreateSkillRequest) =>
      request<SkillDefinition>(`/api/agents/${agentId}/skills`, {
        method: "POST",
        body: JSON.stringify(data),
      }),
    [request]
  );

  const listSkills = useCallback(
    (agentId: string, enabledOnly = false) =>
      request<{ skills: SkillDefinition[] }>(
        `/api/agents/${agentId}/skills?enabled_only=${enabledOnly}`
      ),
    [request]
  );

  const getSkill = useCallback(
    (agentId: string, skillId: string) =>
      request<SkillDefinition>(`/api/agents/${agentId}/skills/${skillId}`),
    [request]
  );

  const updateSkill = useCallback(
    (agentId: string, skillId: string, data: Partial<SkillDefinition>) =>
      request<SkillDefinition>(`/api/agents/${agentId}/skills/${skillId}`, {
        method: "PUT",
        body: JSON.stringify(data),
      }),
    [request]
  );

  const deleteSkill = useCallback(
    (agentId: string, skillId: string) =>
      request<{ message: string }>(`/api/agents/${agentId}/skills/${skillId}`, {
        method: "DELETE",
      }),
    [request]
  );

  // ── Scheduled Task CRUD ──────────────────────────────────────────

  const createScheduledTask = useCallback(
    (agentId: string, data: CreateScheduledTaskRequest) =>
      request<ScheduledTaskDefinition>(
        `/api/agents/${agentId}/scheduled-tasks`,
        { method: "POST", body: JSON.stringify(data) }
      ),
    [request]
  );

  const listScheduledTasks = useCallback(
    (agentId: string, enabledOnly = false) =>
      request<{ scheduled_tasks: ScheduledTaskDefinition[] }>(
        `/api/agents/${agentId}/scheduled-tasks?enabled_only=${enabledOnly}`
      ),
    [request]
  );

  const updateScheduledTask = useCallback(
    (agentId: string, taskId: string, data: Partial<ScheduledTaskDefinition>) =>
      request<ScheduledTaskDefinition>(
        `/api/agents/${agentId}/scheduled-tasks/${taskId}`,
        { method: "PUT", body: JSON.stringify(data) }
      ),
    [request]
  );

  const deleteScheduledTask = useCallback(
    (agentId: string, taskId: string) =>
      request<{ message: string }>(
        `/api/agents/${agentId}/scheduled-tasks/${taskId}`,
        { method: "DELETE" }
      ),
    [request]
  );

  return {
    loading,
    error,
    // Agent CRUD
    createAgent,
    listAgents,
    getAgent,
    updateAgent,
    deleteAgent,
    // Skill CRUD
    createSkill,
    listSkills,
    getSkill,
    updateSkill,
    deleteSkill,
    // Scheduled Task CRUD
    createScheduledTask,
    listScheduledTasks,
    updateScheduledTask,
    deleteScheduledTask,
  };
}
