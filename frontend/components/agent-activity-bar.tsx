"use client";

/**
 * AgentActivityBar — Floating indicator showing active agent sessions.
 *
 * Appears at the top of the chat when inter-agent events are present,
 * showing all agents involved in the current multi-agent workflow.
 */

import { motion, AnimatePresence } from "framer-motion";
import { Users, MessageSquare, GitBranch, Radio } from "lucide-react";
import { useMemo } from "react";
import { Message } from "@/typings/agent";
import { getAgentColor, AgentAvatar } from "@/components/inter-agent-thread";

interface AgentInfo {
  name: string;
  lastSeen: number;
  messageCount: number;
  isSubagent: boolean;
}

interface AgentActivityBarProps {
  messages: Message[];
}

export function AgentActivityBar({ messages }: AgentActivityBarProps) {
  const agents = useMemo(() => {
    const agentMap = new Map<string, AgentInfo>();

    for (const msg of messages) {
      if (msg.role === "inter_agent") {
        // Inbound agent
        const senderName = msg.metadata?.sender_label || msg.metadata?.sender_session_id || "Agent";
        if (msg.metadata?.direction !== "outbound") {
          const existing = agentMap.get(senderName);
          agentMap.set(senderName, {
            name: senderName,
            lastSeen: Math.max(existing?.lastSeen || 0, msg.timestamp),
            messageCount: (existing?.messageCount || 0) + 1,
            isSubagent: false,
          });
        }

        // Outbound target
        if (msg.metadata?.direction === "outbound") {
          const targetName = msg.metadata?.target_label || msg.metadata?.target_session_id || "Agent";
          const existing = agentMap.get(targetName);
          agentMap.set(targetName, {
            name: targetName,
            lastSeen: Math.max(existing?.lastSeen || 0, msg.timestamp),
            messageCount: (existing?.messageCount || 0) + 1,
            isSubagent: false,
          });
        }
      }

      if (msg.role === "system_notification" && msg.metadata?.provenance === "subagent_spawned") {
        const subName = msg.content?.replace("Sub-agent spawned: ", "") || "Sub-Agent";
        const existing = agentMap.get(subName);
        agentMap.set(subName, {
          name: subName,
          lastSeen: Math.max(existing?.lastSeen || 0, msg.timestamp),
          messageCount: (existing?.messageCount || 0),
          isSubagent: true,
        });
      }
    }

    return Array.from(agentMap.values()).sort((a, b) => b.lastSeen - a.lastSeen);
  }, [messages]);

  if (agents.length === 0) return null;

  return (
    <AnimatePresence>
      <motion.div
        initial={{ opacity: 0, y: -8, height: 0 }}
        animate={{ opacity: 1, y: 0, height: "auto" }}
        exit={{ opacity: 0, y: -8, height: 0 }}
        className="mb-3"
      >
        <div
          className="flex items-center gap-2 px-3 py-2 rounded-xl overflow-x-auto scrollbar-none"
          style={{
            background: "rgba(139, 92, 246, 0.04)",
            border: "1px solid rgba(139, 92, 246, 0.08)",
            backdropFilter: "blur(8px)",
          }}
        >
          {/* Label */}
          <div className="flex items-center gap-1.5 flex-shrink-0">
            <div className="relative">
              <Users className="w-3.5 h-3.5 text-purple-400/60" />
              <motion.div
                className="absolute -top-0.5 -right-0.5 w-1.5 h-1.5 bg-green-400 rounded-full"
                animate={{ scale: [1, 1.3, 1], opacity: [1, 0.6, 1] }}
                transition={{ duration: 2, repeat: Infinity }}
              />
            </div>
            <span className="text-[10px] font-medium text-purple-400/50 uppercase tracking-wider">
              Active Agents
            </span>
          </div>

          <div className="w-px h-4 bg-purple-400/10 flex-shrink-0" />

          {/* Agent Pills */}
          <div className="flex items-center gap-1.5 overflow-x-auto scrollbar-none">
            {agents.map((agent) => {
              const color = getAgentColor(agent.name);
              return (
                <motion.div
                  key={agent.name}
                  initial={{ opacity: 0, scale: 0.8 }}
                  animate={{ opacity: 1, scale: 1 }}
                  className="flex items-center gap-1.5 px-2 py-1 rounded-full flex-shrink-0 cursor-default"
                  style={{
                    background: color.bg,
                    border: `1px solid ${color.border}`,
                  }}
                  title={`${agent.name}${agent.messageCount > 0 ? ` (${agent.messageCount} messages)` : ""}${agent.isSubagent ? " (sub-agent)" : ""}`}
                >
                  <AgentAvatar name={agent.name} size="sm" />
                  <span className="text-[11px] font-medium max-w-[100px] truncate" style={{ color: color.text }}>
                    {agent.name}
                  </span>
                  {agent.isSubagent && (
                    <GitBranch className="w-2.5 h-2.5 flex-shrink-0" style={{ color: color.text, opacity: 0.5 }} />
                  )}
                  {agent.messageCount > 0 && (
                    <span
                      className="text-[9px] px-1.5 rounded-full font-mono"
                      style={{ background: `${color.accent}30`, color: color.text }}
                    >
                      {agent.messageCount}
                    </span>
                  )}
                </motion.div>
              );
            })}
          </div>
        </div>
      </motion.div>
    </AnimatePresence>
  );
}
