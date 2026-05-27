"use client";

/**
 * InterAgentThread â€” Visual conversation thread for agent-to-agent communication.
 *
 * Groups consecutive inter-agent messages and sub-agent notifications into
 * a conversation-style thread with:
 * - Agent-specific avatar colors (deterministic hash)
 * - Directional arrows (inbound â† / outbound â†’)
 * - Timeline connector lines
 * - Collapsible sub-agent activity cards
 * - Reply chain visualization
 */

import { motion, AnimatePresence } from "framer-motion";
import {
  ArrowRight,
  ArrowLeft,
  MessageSquare,
  GitBranch,
  Check,
  CircleStop,
  ChevronDown,
  Clock,
  Zap,
  Users,
  Send,
  Inbox,
} from "lucide-react";
import { useState, useMemo } from "react";
import { Message } from "@/typings/agent";
import { MessageContent } from "@/components/message-content";

// â”€â”€ Agent Color System â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
// Deterministic color assignment based on agent name hash

const AGENT_COLORS = [
  { bg: "rgba(99, 102, 241, 0.12)", border: "rgba(99, 102, 241, 0.25)", text: "#818cf8", accent: "#6366f1" },   // Indigo
  { bg: "rgba(168, 85, 247, 0.12)", border: "rgba(168, 85, 247, 0.25)", text: "#c084fc", accent: "#a855f7" },   // Purple
  { bg: "rgba(236, 72, 153, 0.12)", border: "rgba(236, 72, 153, 0.25)", text: "#f472b6", accent: "#ec4899" },   // Pink
  { bg: "rgba(20, 184, 166, 0.12)", border: "rgba(20, 184, 166, 0.25)", text: "#5eead4", accent: "#14b8a6" },   // Teal
  { bg: "rgba(245, 158, 11, 0.12)", border: "rgba(245, 158, 11, 0.25)", text: "#fbbf24", accent: "#f59e0b" },   // Amber
  { bg: "rgba(59, 130, 246, 0.12)", border: "rgba(59, 130, 246, 0.25)", text: "#93c5fd", accent: "#3b82f6" },   // Blue
  { bg: "rgba(16, 185, 129, 0.12)", border: "rgba(16, 185, 129, 0.25)", text: "#6ee7b7", accent: "#10b981" },   // Emerald
  { bg: "rgba(239, 68, 68, 0.12)", border: "rgba(239, 68, 68, 0.25)", text: "#fca5a5", accent: "#ef4444" },     // Red
];

function hashString(str: string): number {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    const char = str.charCodeAt(i);
    hash = ((hash << 5) - hash) + char;
    hash |= 0;
  }
  return Math.abs(hash);
}

function getAgentColor(agentName: string) {
  return AGENT_COLORS[hashString(agentName) % AGENT_COLORS.length];
}

// â”€â”€ Agent Avatar â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

function AgentAvatar({ name, size = "sm" }: { name: string; size?: "sm" | "md" }) {
  const color = getAgentColor(name);
  const initial = name.charAt(0).toUpperCase();
  const dim = size === "sm" ? "w-6 h-6 text-[10px]" : "w-8 h-8 text-xs";

  return (
    <div
      className={`${dim} rounded-full flex items-center justify-center font-bold flex-shrink-0`}
      style={{ background: color.accent, color: "#fff" }}
      title={name}
    >
      {initial}
    </div>
  );
}

// â”€â”€ Thread Types â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export interface ThreadMessage {
  message: Message;
  direction: "inbound" | "outbound" | "system";
  agentName: string;
  agentColor: ReturnType<typeof getAgentColor>;
}

// â”€â”€ Individual Message Bubble â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

function InterAgentBubble({ item, isFirst, isLast }: {
  item: ThreadMessage;
  isFirst: boolean;
  isLast: boolean;
}) {
  const { message, direction, agentName, agentColor } = item;
  const isOutbound = direction === "outbound";
  const timestamp = new Date(message.timestamp).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });

  return (
    <motion.div
      className={`flex items-start gap-2 ${isOutbound ? "flex-row-reverse" : "flex-row"}`}
      initial={{ opacity: 0, x: isOutbound ? 12 : -12 }}
      animate={{ opacity: 1, x: 0 }}
      transition={{ type: "spring", stiffness: 400, damping: 30 }}
    >
      {/* Avatar */}
      {isFirst && <AgentAvatar name={agentName} />}
      {!isFirst && <div className="w-6 flex-shrink-0" />}

      {/* Bubble */}
      <div
        className={`max-w-[80%] rounded-lg overflow-hidden ${
          isOutbound ? "rounded-tr-sm" : "rounded-tl-sm"
        }`}
        style={{
          background: agentColor.bg,
          border: `1px solid ${agentColor.border}`,
          backdropFilter: "blur(12px)",
        }}
      >
        {/* Header */}
        {isFirst && (
          <div
            className="flex items-center gap-1.5 px-3 py-1"
            style={{ borderBottom: `1px solid ${agentColor.border}` }}
          >
            {isOutbound ? (
              <>
                <Send className="w-3 h-3" style={{ color: agentColor.text }} />
                <span className="text-[10px] font-semibold tracking-wide uppercase" style={{ color: agentColor.text }}>
                  You
                </span>
                <ArrowRight className="w-3 h-3 opacity-40" style={{ color: agentColor.text }} />
                <span className="text-[10px] font-medium opacity-60" style={{ color: agentColor.text }}>
                  {agentName}
                </span>
              </>
            ) : (
              <>
                <Inbox className="w-3 h-3" style={{ color: agentColor.text }} />
                <span className="text-[10px] font-semibold tracking-wide uppercase" style={{ color: agentColor.text }}>
                  {agentName}
                </span>
                <ArrowLeft className="w-3 h-3 opacity-40" style={{ color: agentColor.text }} />
                <span className="text-[10px] font-medium opacity-60" style={{ color: agentColor.text }}>
                  This Agent
                </span>
              </>
            )}
            <span className="ml-auto text-[9px] opacity-40 flex items-center gap-1" style={{ color: agentColor.text }}>
              <Clock className="w-2.5 h-2.5" />
              {timestamp}
            </span>
          </div>
        )}

        {/* Body */}
        <div className="px-3 py-2 text-[13px] text-secondary-foreground/90 leading-relaxed">
          <MessageContent isCopilot={false}>{message.content || ""}</MessageContent>
        </div>
      </div>
    </motion.div>
  );
}

// â”€â”€ Sub-Agent Activity Card â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

function SubAgentActivityCard({ message }: { message: Message }) {
  const [expanded, setExpanded] = useState(false);
  const isSpawn = message.metadata?.provenance === "subagent_spawned";
  const isCompleted = message.metadata?.subagent_status === "completed";
  const isFailed = message.metadata?.subagent_status === "failed";

  const statusColor = isFailed
    ? { bg: "rgba(239, 68, 68, 0.06)", border: "rgba(239, 68, 68, 0.12)", icon: "text-danger" }
    : { bg: "rgba(34, 197, 94, 0.06)", border: "rgba(34, 197, 94, 0.12)", icon: "text-success" };

  return (
    <motion.div
      className="mx-8"
      initial={{ opacity: 0, y: -4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2 }}
    >
      <div
        className="rounded-lg overflow-hidden cursor-pointer transition-all hover:brightness-110"
        style={{
          background: statusColor.bg,
          border: `1px solid ${statusColor.border}`,
        }}
        onClick={() => setExpanded(!expanded)}
      >
        <div className="flex items-center gap-2 px-3 py-1.5">
          {isSpawn ? (
            <GitBranch className={`w-3.5 h-3.5 ${statusColor.icon}`} />
          ) : isCompleted ? (
            <Check className={`w-3.5 h-3.5 ${statusColor.icon}`} />
          ) : (
            <CircleStop className={`w-3.5 h-3.5 ${statusColor.icon}`} />
          )}

          <span className={`text-[11px] font-medium ${isFailed ? "text-danger/80" : "text-success/80"}`}>
            {message.content}
          </span>

          {message.metadata?.subagent_id && (
            <span className="text-[10px] text-muted-foreground/40 font-mono ml-auto">
              #{message.metadata.subagent_id}
            </span>
          )}

          {message.metadata?.subagent_task && (
            <ChevronDown
              className={`w-3 h-3 text-muted-foreground/40 transition-transform ${expanded ? "rotate-180" : ""}`}
            />
          )}
        </div>

        <AnimatePresence>
          {expanded && message.metadata?.subagent_task && (
            <motion.div
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: "auto", opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              className="overflow-hidden"
            >
              <div className="px-3 pb-2 text-[11px] text-muted-foreground/60 border-t border-white/5 pt-1.5">
                <span className="font-medium text-muted-foreground/40">Task:</span>{" "}
                {message.metadata.subagent_task}
                {message.metadata.subagent_depth !== undefined && (
                  <span className="ml-2 text-[10px] opacity-50">
                    (depth: {message.metadata.subagent_depth})
                  </span>
                )}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </motion.div>
  );
}

// â”€â”€ Main Thread Component â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

interface InterAgentThreadProps {
  messages: Message[];
  /** Name of the current agent (this session) */
  currentAgentName?: string;
}

/**
 * Groups consecutive inter-agent messages and system_notifications
 * into a visual conversation thread.
 */
export function InterAgentThread({ messages, currentAgentName = "This Agent" }: InterAgentThreadProps) {
  // Build thread items with direction detection
  const threadItems = useMemo(() => {
    return messages.map((msg): ThreadMessage | null => {
      if (msg.role === "system_notification") {
        return {
          message: msg,
          direction: "system",
          agentName: msg.metadata?.subagent_id || "Sub-Agent",
          agentColor: getAgentColor("Sub-Agent"),
        };
      }

      if (msg.role === "inter_agent") {
        const direction = msg.metadata?.direction === "outbound" ? "outbound" : "inbound";
        const agentName =
          direction === "outbound"
            ? msg.metadata?.target_label || msg.metadata?.target_session_id || "Agent"
            : msg.metadata?.sender_label || msg.metadata?.sender_session_id || "Agent";

        return {
          message: msg,
          direction,
          agentName,
          agentColor: getAgentColor(agentName),
        };
      }

      return null;
    }).filter(Boolean) as ThreadMessage[];
  }, [messages]);

  if (threadItems.length === 0) return null;

  // Group consecutive messages from the same agent + direction
  const grouped: { items: ThreadMessage[]; key: string }[] = [];
  let currentGroup: ThreadMessage[] = [];
  let currentKey = "";

  threadItems.forEach((item, i) => {
    const key = `${item.direction}-${item.agentName}`;
    if (key !== currentKey && currentGroup.length > 0) {
      grouped.push({ items: [...currentGroup], key: `group-${i}-${currentKey}` });
      currentGroup = [];
    }
    currentKey = key;
    currentGroup.push(item);
  });
  if (currentGroup.length > 0) {
    grouped.push({ items: [...currentGroup], key: `group-end-${currentKey}` });
  }

  return (
    <div className="relative">
      {/* Thread container with left timeline */}
      <div className="relative pl-3">
        {/* Vertical timeline line */}
        <div
          className="absolute left-[11px] top-4 bottom-4 w-px"
          style={{
            background: "linear-gradient(180deg, rgba(139, 92, 246, 0.3) 0%, rgba(99, 102, 241, 0.1) 100%)",
          }}
        />

        {/* Thread header */}
        <div className="flex items-center gap-2 mb-3 ml-4">
          <div
            className="flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-medium"
            style={{
              background: "rgba(139, 92, 246, 0.08)",
              border: "1px solid rgba(139, 92, 246, 0.15)",
              color: "rgba(167, 139, 250, 0.8)",
            }}
          >
            <Users className="w-3 h-3" />
            <span>Agent Conversation</span>
            <span className="opacity-50">
              ({threadItems.filter((t) => t.direction !== "system").length} messages)
            </span>
          </div>
        </div>

        {/* Messages */}
        <div className="space-y-2">
          {grouped.map((group) =>
            group.items.map((item, idx) => {
              // Timeline dot
              const dotColor =
                item.direction === "system"
                  ? item.message.metadata?.subagent_status === "failed"
                    ? "#ef4444"
                    : "#22c55e"
                  : item.agentColor.accent;

              return (
                <div key={`${group.key}-${idx}`} className="relative">
                  {/* Timeline dot */}
                  <div
                    className="absolute left-0 top-3 w-[7px] h-[7px] rounded-full z-10"
                    style={{
                      background: dotColor,
                      boxShadow: `0 0 6px ${dotColor}40`,
                    }}
                  />

                  {/* Content */}
                  <div className="ml-6">
                    {item.direction === "system" ? (
                      <SubAgentActivityCard message={item.message} />
                    ) : (
                      <InterAgentBubble
                        item={item}
                        isFirst={idx === 0}
                        isLast={idx === group.items.length - 1}
                      />
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}

// â”€â”€ Helper: Check if a sequence of messages forms a thread â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

/**
 * Given a flat message array and a start index, determines how many
 * consecutive messages belong to an inter-agent thread.
 * Returns the count (0 if the message at startIdx isn't inter-agent).
 */
export function getThreadLength(messages: Message[], startIdx: number): number {
  let count = 0;
  for (let i = startIdx; i < messages.length; i++) {
    const role = messages[i].role;
    if (role === "inter_agent" || role === "system_notification") {
      count++;
    } else {
      break;
    }
  }
  return count;
}

export { getAgentColor, AgentAvatar };
