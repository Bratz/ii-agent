"use client";

/**
 * AgentActivityBar â€” Floating indicator showing active agent sessions.
 *
 * Appears at the top of the chat when inter-agent events are present,
 * showing all agents involved in the current multi-agent workflow.
 * Pills are clickable to expand a timeline of inbound/outbound messages.
 */

import { motion, AnimatePresence } from "framer-motion";
import { Users } from "lucide-react";
import { useMemo, useState } from "react";
import { Message } from "@/typings/agent";
import { AgentPill } from "@/components/agent-pill";

interface AgentInfo {
  name: string;
  lastSeen: number;
  messageCount: number;
  isSubagent: boolean;
}

interface AgentActivityBarProps {
  messages: Message[];
}

// â”€â”€ Helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

function getRelativeTime(timestamp: number): string {
  const seconds = Math.floor((Date.now() - timestamp) / 1000);
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  return `${Math.floor(minutes / 60)}h ago`;
}

// â”€â”€ Timeline Entry â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

function TimelineEntry({ message }: { message: Message }) {
  const isInbound = message.metadata?.direction !== "outbound";
  const agentName = isInbound
    ? (message.metadata?.sender_label || "Agent")
    : (message.metadata?.target_label || "Agent");
  const content = message.content || "";
  const preview = content.length > 150 ? content.slice(0, 150) + "\u2026" : content;
  const timeAgo = getRelativeTime(message.timestamp);

  return (
    <div className="flex gap-2 text-xs group border-l-2 border-border">
      <div className="pl-2 py-1.5 flex-1 min-w-0">
        <div className="flex items-center gap-1.5 mb-0.5">
          <span className="font-mono text-xs text-muted-foreground">
            {isInbound ? '\u2190' : '\u2192'}
          </span>
          <span className="font-medium text-foreground truncate">{agentName}</span>
          <span className="text-muted-foreground flex-shrink-0">{timeAgo}</span>
        </div>
        <div className="text-muted-foreground line-clamp-2 whitespace-pre-wrap">
          {preview}
        </div>
      </div>
    </div>
  );
}

// â”€â”€ Main Component â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export function AgentActivityBar({ messages }: AgentActivityBarProps) {
  const [selectedAgent, setSelectedAgent] = useState<string | null>(null);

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

  const agentMessages = useMemo(() => {
    if (!selectedAgent) return [];
    return messages.filter(m => {
      if (m.role !== "inter_agent") return false;
      const sender = m.metadata?.sender_label || m.metadata?.sender_session_id;
      const target = m.metadata?.target_label || m.metadata?.target_session_id;
      return sender === selectedAgent || target === selectedAgent;
    }).sort((a, b) => a.timestamp - b.timestamp);
  }, [messages, selectedAgent]);

  // Hide the bar entirely in solo (1:1) chats. The bar exists to surface
  // multi-agent activity (mentions, sub-agent spawns, inter-agent messages).
  // When there are no agents detected, the only thing it shows is "â€” none",
  // which is meaningless to a user in a 1:1 chat.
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
          className="flex items-center gap-2 px-3 py-2 overflow-x-auto scrollbar-none surface-2 shadow-sm"
        >
          {/* Label â€” always visible */}
          <div className="flex items-center gap-1.5 flex-shrink-0">
            <div className="relative">
              <Users className="size-3.5 text-muted-foreground/60" />
              {agents.length > 0 && (
                <motion.div
                  className="absolute -top-0.5 -right-0.5 w-1.5 h-1.5 bg-success rounded-full"
                  animate={{ scale: [1, 1.3, 1], opacity: [1, 0.6, 1] }}
                  transition={{ duration: 2, repeat: Infinity }}
                />
              )}
            </div>
            <span className="text-xs font-medium text-muted-foreground/50 uppercase tracking-wider">
              Active Agents
            </span>
            {agents.length === 0 && (
              <span className="text-xs text-muted-foreground/40">â€” none</span>
            )}
          </div>

          {agents.length > 0 && (
            <div className="w-px h-4 bg-border flex-shrink-0" />
          )}

          {/* Agent Pills */}
          <div className="flex items-center gap-1.5 overflow-x-auto scrollbar-none">
            {agents.map((agent) => {
              const isSelected = selectedAgent === agent.name;
              return (
                <motion.div
                  key={agent.name}
                  initial={{ opacity: 0, scale: 0.8 }}
                  animate={{ opacity: 1, scale: 1 }}
                >
                  <AgentPill
                    name={agent.name}
                    size="md"
                    showAvatar
                    count={agent.messageCount > 0 ? agent.messageCount : undefined}
                    isSubagent={agent.isSubagent}
                    interactive
                    selected={isSelected}
                    onClick={() => setSelectedAgent(isSelected ? null : agent.name)}
                  />
                </motion.div>
              );
            })}
          </div>
        </div>

        {/* Expanding Timeline Panel */}
        <AnimatePresence>
          {selectedAgent && (
            <motion.div
              key="timeline-panel"
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.25, ease: "easeInOut" }}
              className="mt-2 surface-1 overflow-hidden"
            >
              <div className="p-3">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-xs font-medium text-muted-foreground">
                    Messages with {selectedAgent}
                  </span>
                  <button
                    onClick={() => setSelectedAgent(null)}
                    className="text-xs text-muted-foreground/50 hover:text-foreground transition-colors"
                  >
                    âœ•
                  </button>
                </div>
                <div className="space-y-2 max-h-[300px] overflow-y-auto">
                  {agentMessages.length > 0 ? (
                    agentMessages.map((msg, i) => (
                      <TimelineEntry key={i} message={msg} />
                    ))
                  ) : (
                    <div className="text-xs text-muted-foreground/40 py-2 text-center">
                      No messages yet
                    </div>
                  )}
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </motion.div>
    </AnimatePresence>
  );
}
