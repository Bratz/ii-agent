"use client";

/**
 * AgentPill — Shared component for rendering agent name pills with
 * optional avatar, count badge, and sub-agent indicator.
 *
 * Identity is conveyed by emoji + name + (optional) sub-agent icon.
 * Surface is the standard muted token; selection is the navy accent
 * ring. The retired AGENT_COLORS rainbow is gone — colour is reserved
 * for status, not identity.
 */

import { GitBranch } from "lucide-react";
import { AgentAvatar } from "@/components/inter-agent-thread";

interface AgentPillProps {
  name: string;
  emoji?: string;
  icon?: string;
  size?: "sm" | "md";
  showAvatar?: boolean;
  /** Force "muted circle + first letter" — ignores emoji/icon/inferred. */
  monogram?: boolean;
  count?: number;
  isSubagent?: boolean;
  interactive?: boolean;
  onClick?: () => void;
  selected?: boolean;
  className?: string;
}

export function AgentPill({
  name,
  emoji,
  icon,
  size = "sm",
  showAvatar = false,
  monogram = false,
  count,
  isSubagent = false,
  interactive = false,
  onClick,
  selected = false,
  className = "",
}: AgentPillProps) {
  const sizeClasses =
    size === "sm"
      ? "px-1.5 py-0.5 text-xs"
      : "px-2 py-1 text-sm";

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded font-medium flex-shrink-0 bg-muted border text-foreground ${sizeClasses} ${
        selected ? "border-accent" : "border-border"
      } ${interactive ? "cursor-pointer transition-colors hover:bg-secondary" : ""} ${className}`}
      onClick={interactive ? onClick : undefined}
      title={
        interactive
          ? `${name}${count ? ` (${count} messages)` : ""}${isSubagent ? " (sub-agent)" : ""}`
          : name
      }
    >
      {showAvatar ? (
        <AgentAvatar name={name} emoji={emoji} icon={icon} monogram={monogram} size={size === "sm" ? "sm" : "md"} />
      ) : emoji ? (
        <AgentAvatar name={name} emoji={emoji} icon={icon} monogram={monogram} size="sm" />
      ) : (
        <AgentAvatar name={name} icon={icon} monogram={monogram} size="sm" />
      )}
      {/*
        Let the pill grow to fit the agent name rather than truncating at
        ~12 chars. whitespace-nowrap keeps each pill on a single line; the
        parent flex-wrap container handles overflow by wrapping pills.
      */}
      <span className={`whitespace-nowrap ${size === "md" ? "font-medium" : ""}`}>
        {name}
      </span>
      {isSubagent && (
        <GitBranch className="size-2.5 flex-shrink-0 text-muted-foreground" />
      )}
      {count !== undefined && (
        <span className="text-xs font-mono px-1.5 rounded border border-border bg-background text-accent">
          {count}
        </span>
      )}
    </span>
  );
}
