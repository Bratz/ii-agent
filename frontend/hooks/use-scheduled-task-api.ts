"use client";

import { useState, useCallback } from "react";
import {
  ScheduledTaskDefinition,
  CreateScheduledTaskRequest,
  ScheduledTaskRun,
} from "@/typings/agent";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

/**
 * React hook for scheduled task CRUD operations.
 *
 * Talks to the FastAPI REST endpoints:
 *   POST/GET/PUT/DELETE /api/agents/:id/scheduled-tasks
 *   GET  /api/agents/:id/scheduled-tasks/:id/runs
 *   POST /api/agents/:id/scheduled-tasks/:id/run-now
 */
export function useScheduledTaskApi() {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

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

  const createTask = useCallback(
    (agentId: string, data: CreateScheduledTaskRequest) =>
      request<ScheduledTaskDefinition>(
        `/api/agents/${agentId}/scheduled-tasks`,
        { method: "POST", body: JSON.stringify(data) }
      ),
    [request]
  );

  const listTasks = useCallback(
    (agentId: string, enabledOnly = false) =>
      request<{ scheduled_tasks: ScheduledTaskDefinition[] }>(
        `/api/agents/${agentId}/scheduled-tasks?enabled_only=${enabledOnly}`
      ),
    [request]
  );

  const getTask = useCallback(
    (agentId: string, taskId: string) =>
      request<ScheduledTaskDefinition>(
        `/api/agents/${agentId}/scheduled-tasks/${taskId}`
      ),
    [request]
  );

  const updateTask = useCallback(
    (agentId: string, taskId: string, data: Partial<ScheduledTaskDefinition>) =>
      request<ScheduledTaskDefinition>(
        `/api/agents/${agentId}/scheduled-tasks/${taskId}`,
        { method: "PUT", body: JSON.stringify(data) }
      ),
    [request]
  );

  const deleteTask = useCallback(
    (agentId: string, taskId: string) =>
      request<{ message: string }>(
        `/api/agents/${agentId}/scheduled-tasks/${taskId}`,
        { method: "DELETE" }
      ),
    [request]
  );

  const getRunHistory = useCallback(
    (agentId: string, taskId: string, limit = 20) =>
      request<{ runs: ScheduledTaskRun[] }>(
        `/api/agents/${agentId}/scheduled-tasks/${taskId}/runs?limit=${limit}`
      ),
    [request]
  );

  const triggerNow = useCallback(
    (agentId: string, taskId: string) =>
      request<{ message: string }>(
        `/api/agents/${agentId}/scheduled-tasks/${taskId}/run-now`,
        { method: "POST" }
      ),
    [request]
  );

  return {
    loading,
    error,
    createTask,
    listTasks,
    getTask,
    updateTask,
    deleteTask,
    getRunHistory,
    triggerNow,
  };
}
