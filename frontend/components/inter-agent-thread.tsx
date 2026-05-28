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
  Bot,
  Landmark,
  ShieldCheck,
  BarChart3,
  Search,
  Headphones,
  Wallet,
  AlertTriangle,
  Settings,
  Eye,
  Brain,
  Globe,
  FileText,
  Target,
  Wrench,
  GraduationCap,
  Briefcase,
  Network,
  type LucideIcon,
} from "lucide-react";
import { useState, useMemo } from "react";
import { Message } from "@/typings/agent";
import { MessageContent } from "@/components/message-content";
import { AgentPill } from "@/components/agent-pill";

// â”€â”€ Agent Color System â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
// AGENT_COLORS / getAgentColor were retired in the rainbow-palette phase.
// Agent identity is conveyed by emoji + name; colour is reserved for status
// (success / warn / danger). All bubbles and avatars share the same
// monochrome treatment driven by design tokens.

// â”€â”€ Icon Registry â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
// Maps icon key to Lucide component
const AGENT_ICON_MAP: Record<string, LucideIcon> = {
  bot: Bot,
  bank: Landmark,
  shield: ShieldCheck,
  chart: BarChart3,
  search: Search,
  headphones: Headphones,
  wallet: Wallet,
  risk: AlertTriangle,
  settings: Settings,
  eye: Eye,
  brain: Brain,
  zap: Zap,
  globe: Globe,
  file: FileText,
  target: Target,
  wrench: Wrench,
  graduate: GraduationCap,
  briefcase: Briefcase,
  network: Network,
};

// Infer a default icon from agent name
function inferIcon(name: string): LucideIcon {
  const lower = name.toLowerCase();
  if (lower.includes("sentinel") || lower.includes("monitor") || lower.includes("watch")) return Eye;
  if (lower.includes("compliance") || lower.includes("security") || lower.includes("guard")) return ShieldCheck;
  if (lower.includes("analy") || lower.includes("report") || lower.includes("data")) return BarChart3;
  if (lower.includes("research") || lower.includes("search") || lower.includes("find")) return Search;
  if (lower.includes("risk") || lower.includes("alert")) return AlertTriangle;
  if (lower.includes("treasury") || lower.includes("payment") || lower.includes("wallet")) return Wallet;
  if (lower.includes("bank") || lower.includes("finance") || lower.includes("lending")) return Landmark;
  if (lower.includes("ops") || lower.includes("devops") || lower.includes("infra")) return Settings;
  if (lower.includes("support") || lower.includes("service") || lower.includes("help")) return Headphones;
  if (lower.includes("brain") || lower.includes("think") || lower.includes("reason")) return Brain;
  return Bot;
}

// â”€â”€ Agent Avatar â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

function AgentAvatar({ name, emoji, icon, size = "sm", monogram = false }: { name: string; emoji?: string; icon?: string; size?: "sm" | "md" | "lg"; monogram?: boolean }) {
  const dims: Record<string, { container: string; icon: string }> = {
    sm: { container: "size-6", icon: "size-3" },
    md: { container: "size-8", icon: "size-4" },
    lg: { container: "size-10", icon: "size-5" },
  };
  const d = dims[size];

  // monogram=true forces a first-letter avatar with NO emoji/icon â€” used when
  // consumers want a fully uniform deterministic avatar set. Otherwise:
  // explicit icon key -> emoji -> inferred icon from name.
  const IconComponent = !monogram && icon ? AGENT_ICON_MAP[icon] : undefined;
  const InferredIcon = !monogram && !IconComponent && !emoji ? inferIcon(name) : undefined;
  const ResolvedIcon = IconComponent || InferredIcon;
  const effectiveEmoji = monogram ? undefined : emoji;

  return (
    <div
      className={`${d.container} rounded-full flex items-center justify-center font-semibold flex-shrink-0 bg-muted border border-border text-foreground`}
      title={name}
    >
      {effectiveEmoji ? (
        <span>{effectiveEmoji}</span>
      ) : ResolvedIcon ? (
        <ResolvedIcon className={`${d.icon} text-muted-foreground`} />
      ) : (
        <span>{name.charAt(0).toUpperCase()}</span>
      )}
    </div>
  );
}

// â”€â”€ Thread Types â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export interface ThreadMessage {
  message: Message;
  direction: "inbound" | "outbound" | "system";
  agentName: string;
}

// â”€â”€ Individual Message Bubble â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

function InterAgentBubble({ item, isFirst, isLast }: {
  item: ThreadMessage;
  isFirst: boolean;
  isLast: boolean;
}) {
  const { message, direction, agentName } = item;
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

      {/* Bubble â€” monochrome surface; identity comes from header (You â†’ Name)
          and the avatar above, not from a per-agent tint. */}
      <div
        className={`max-w-[80%] rounded overflow-hidden bg-muted border border-border text-foreground ${
          isOutbound ? "rounded-tr-sm" : "rounded-tl-sm"
        }`}
      >
        {/* Header */}
        {isFirst && (
          <div className="flex items-center gap-1.5 px-3 py-1 border-b border-border text-muted-foreground">
            {isOutbound ? (
              <>
                <Send className="size-3" />
                <span className="text-xs font-semibold tracking-wide uppercase text-foreground">
                  You
                </span>
                <ArrowRight className="size-3 opacity-60" />
                <span className="text-xs font-medium">
                  {agentName}
                </span>
              </>
            ) : (
              <>
                <Inbox className="size-3" />
                <span className="text-xs font-semibold tracking-wide uppercase text-foreground">
                  {agentName}
                </span>
                <ArrowRight className="size-3 opacity-60" />
                <span className="text-xs font-medium">
                  You
                </span>
              </>
            )}
            <span className="ml-auto text-xs flex items-center gap-1">
              <Clock className="size-2.5" />
              {timestamp}
            </span>
          </div>
        )}

        {/* Body */}
        <div className="px-3 py-2 text-sm text-secondary-foreground/90 leading-relaxed">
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
    ? { bg: "var(--color-danger-bg)", border: "var(--color-danger)", icon: "text-destructive" }
    : { bg: "var(--color-success-bg)", border: "var(--color-success)", icon: "text-success dark:text-success" };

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
            <GitBranch className={`size-3.5 ${statusColor.icon}`} />
          ) : isCompleted ? (
            <Check className={`size-3.5 ${statusColor.icon}`} />
          ) : (
            <CircleStop className={`size-3.5 ${statusColor.icon}`} />
          )}

          <span className={`text-xs font-medium ${isFailed ? "text-destructive/80" : "text-success/80 dark:text-success/80"}`}>
            {message.content}
          </span>

          {message.metadata?.subagent_id && (
            <span className="text-xs text-muted-foreground/40 font-mono ml-auto">
              #{message.metadata.subagent_id}
            </span>
          )}

          {message.metadata?.subagent_task && (
            <ChevronDown
              className={`size-3 text-muted-foreground/40 transition-transform ${expanded ? "rotate-180" : ""}`}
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
              <div className="px-3 pb-2 text-xs text-muted-foreground/60 border-t border-border/30 pt-1.5">
                <span className="font-medium text-muted-foreground/40">Task:</span>{" "}
                {message.metadata.subagent_task}
                {message.metadata.subagent_depth !== undefined && (
                  <span className="ml-2 text-xs opacity-50">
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
  const threadItems = useMemo<ThreadMessage[]>(() => {
    return messages.map((msg): ThreadMessage | null => {
      if (msg.role === "system_notification") {
        return {
          message: msg,
          direction: "system",
          agentName: msg.metadata?.subagent_id || "Sub-Agent",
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
        };
      }

      return null;
    }).filter(Boolean) as ThreadMessage[];
  }, [messages]);

  // Determine unique agent names for the summary
  const agentNames = useMemo(() => {
    const names = new Set<string>();
    threadItems.forEach((item) => {
      if (item.direction !== "system") names.add(item.agentName);
    });
    return Array.from(names);
  }, [threadItems]);

  // Default: expanded if <= 5 messages, collapsed otherwise
  const [isCollapsed, setIsCollapsed] = useState(threadItems.length > 5);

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

  const messageCount = threadItems.filter((t) => t.direction !== "system").length;

  return (
    <div className="relative">
      {/* Thread container with left timeline */}
      <div className="relative pl-3">
        {/* Vertical timeline line */}
        <div
          className="absolute left-[11px] top-4 bottom-4 w-px bg-primary/20"
        />

        {/* Thread header â€” always visible, acts as collapse toggle */}
        <div className="flex items-center gap-2 mb-3 ml-4">
          <button
            onClick={() => setIsCollapsed(!isCollapsed)}
            className="flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-primary/10 border border-primary/20 text-primary/80 hover:bg-primary/15 transition-colors"
          >
            <Users className="size-3" />
            <span>Agent Conversation</span>
            <span className="opacity-50">
              ({messageCount} messages)
            </span>
            <ChevronDown
              className={`size-3 ml-1 transition-transform ${isCollapsed ? "" : "rotate-180"}`}
            />
          </button>

          {/* Compact summary when collapsed â€” show agent names */}
          {isCollapsed && agentNames.length > 0 && (
            <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <span className="opacity-60">with</span>
              {agentNames.slice(0, 3).map((name) => (
                <AgentPill key={name} name={name} size="sm" />
              ))}
              {agentNames.length > 3 && (
                <span className="opacity-50">+{agentNames.length - 3} more</span>
              )}
            </div>
          )}
        </div>

        {/* Messages â€” shown when expanded */}
        <AnimatePresence>
          {!isCollapsed && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.25, ease: "easeInOut" }}
              className="space-y-2 overflow-hidden"
            >
              {grouped.map((group) =>
                group.items.map((item, idx) => {
                  // Timeline dot â€” status-driven only: red for failed system
                  // events, green for completed, navy accent for normal flow.
                  const dotColor =
                    item.direction === "system"
                      ? item.message.metadata?.subagent_status === "failed"
                        ? "var(--destructive)"
                        : "var(--color-success)"
                      : "var(--color-navy)";

                  return (
                    <div key={`${group.key}-${idx}`} className="relative">
                      {/* Timeline dot */}
                      <div
                        className="absolute left-0 top-3 w-[7px] h-[7px] rounded-full z-10"
                        style={{ background: dotColor }}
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
            </motion.div>
          )}
        </AnimatePresence>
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

export { AgentAvatar, AGENT_ICON_MAP };
