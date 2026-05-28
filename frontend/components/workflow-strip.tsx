"use client";

/**
 * WorkflowStrip â€” n8n-flavoured visualisation of an in-progress / most-recent
 * agent chain. Replaces the static pill row in office chat.
 *
 * Visual model:
 *   â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”    â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”    â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”
 *   â”‚ ðŸ“‹     â”‚ â”€â–¶ â”‚ ðŸ”§     â”‚ â”€â–¶ â”‚ ðŸ”     â”‚
 *   â”‚ Intake â”‚    â”‚ Repair â”‚    â”‚ Status â”‚
 *   â”‚   âœ“    â”‚    â”‚ active â”‚    â”‚ pendingâ”‚
 *   â””â”€â”€â”€â”€â”€â”€â”€â”€â”˜    â””â”€â”€â”€â”€â”€â”€â”€â”€â”˜    â””â”€â”€â”€â”€â”€â”€â”€â”€â”˜
 *                                     Â· Â· Â·  All members â–¾  (7)
 *
 * Status semantics:
 *   - completed: agent already replied this chain (muted + âœ“)
 *   - active:    agent currently processing (glow + pulse)
 *   - pending:   agent expected next (ghost outline) â€” not used yet
 *
 * Idle state: when there's no chain, render a quiet "All members â–¾"
 * roster button only.
 */

import { useState, useRef, useEffect } from "react";
import { ChevronDown, ChevronRight, Check, Loader2, Users, MessageCircle } from "lucide-react";
import { AgentAvatar } from "@/components/inter-agent-thread";
import { cn } from "@/lib/utils";

export type WorkflowNodeStatus = "completed" | "active" | "pending";

export interface WorkflowNode {
  agentId: string;
  name: string;
  emoji?: string;
  status: WorkflowNodeStatus;
}

interface RosterAgent {
  id: string;
  name: string;
  emoji?: string;
}

interface WorkflowStripProps {
  /** The chain in execution order â€” empty when idle. */
  chain: WorkflowNode[];
  /** Full office roster for the "All members" dropdown. */
  roster: RosterAgent[];
  /** When user clicks an agent (in chain or in roster) â€” insert @mention. */
  onMention: (agentId: string) => void;
}

export default function WorkflowStrip({
  chain,
  roster,
  onMention,
}: WorkflowStripProps) {
  const [rosterOpen, setRosterOpen] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);

  // Click-outside to dismiss the roster dropdown
  useEffect(() => {
    if (!rosterOpen) return;
    const handler = (e: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setRosterOpen(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [rosterOpen]);

  // Idle state collapses entirely â€” no chain, no chrome. The strip only
  // appears while a chain is actively running, freeing vertical space for
  // the chat itself. The members @-mention dropdown that lived in this
  // strip's right side is reachable while the strip is visible; from idle
  // state, the composer accepts `@name` directly.
  if (chain.length === 0) return null;

  return (
    // Outer row: NO overflow here so the roster popover (absolute-positioned)
    // isn't clipped. The chain area on the left has its OWN scroll container
    // â€” popover lives in the right column as a sibling, free of any
    // overflow ancestor.
    <div className="py-2 border-b border-border/40 px-4 md:px-8 lg:px-8 flex items-center gap-3 flex-shrink-0">
      {/* LEFT â€” chain (this is the only thing that scrolls horizontally).
          Idle state is handled by the early return at the top of the
          component â€” by the time we get here, the chain has at least one
          node. */}
      <div className="flex items-center gap-3 overflow-x-auto scrollbar-none flex-1 min-w-0">
        {/* Progress label: "M/N agents Â· current agent name" while live,
            "N agents responded âœ“" once frozen */}
        {(() => {
          const completed = chain.filter((n) => n.status === "completed").length;
          const active = chain.find((n) => n.status === "active");
          const isLive = !!active;
          return (
            <span
              className={cn(
                "text-[10px] font-mono uppercase tracking-wider px-2 py-1 rounded-full flex-shrink-0 border",
                isLive
                  ? "bg-accent text-accent-foreground border-accent"
                  : "bg-success-bg text-success border-success",
              )}
              title={isLive ? `${active.name} is currently working` : "Chain complete"}
            >
              {isLive
                ? `${completed}/${chain.length} Â· ${active.name}`
                : `${chain.length} agent${chain.length === 1 ? "" : "s"} âœ“`}
            </span>
          );
        })()}

        {chain.map((node, i) => (
          <div key={`${node.agentId}-${i}`} className="flex items-center gap-2 flex-shrink-0">
            <WorkflowNodeCard node={node} onClick={() => onMention(node.agentId)} />
            {/* Edge to next node */}
            {i < chain.length - 1 && (
              <ChevronRight
                className={cn(
                  "size-4 flex-shrink-0",
                  chain[i + 1].status === "active"
                    ? "text-accent animate-pulse"
                    : "text-muted-foreground",
                )}
                aria-hidden="true"
              />
            )}
          </div>
        ))}
      </div>
      {/* /LEFT chain column */}

      {/* RIGHT â€” All-members dropdown. Sits OUTSIDE the overflow container
          so its absolute-positioned popover doesn't get clipped. */}
      <div className="relative flex-shrink-0" ref={dropdownRef}>
        <button
          onClick={() => setRosterOpen((o) => !o)}
          className={cn(
            "flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-full",
            "bg-muted/60 hover:bg-muted text-muted-foreground hover:text-foreground",
            "border border-border transition-colors",
          )}
          title="View all team members"
        >
          <Users className="size-3.5" />
          <span>{roster.length} member{roster.length === 1 ? "" : "s"}</span>
          <ChevronDown
            className={cn("size-3.5 transition-transform", rosterOpen && "rotate-180")}
          />
        </button>

        {rosterOpen && (
          <div
            className={cn(
              "absolute right-0 top-full mt-1.5 w-64 rounded-lg shadow-lg z-50",
              "bg-popover border border-border",
              "animate-in fade-in-0 zoom-in-95 duration-100",
            )}
          >
            <div className="px-3 py-2 border-b border-border/50">
              <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
                Team members
              </p>
            </div>
            <div className="max-h-80 overflow-y-auto py-1">
              {roster.map((a) => {
                // Show a tiny status dot if this agent appears in the chain
                const inChain = chain.find((n) => n.agentId === a.id);
                return (
                  <button
                    key={a.id}
                    onClick={() => {
                      onMention(a.id);
                      setRosterOpen(false);
                    }}
                    className="w-full flex items-center gap-2.5 px-3 py-2 text-left hover:bg-muted/60 transition-colors"
                  >
                    <AgentAvatar name={a.name} emoji={a.emoji} size="sm" />
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-medium text-foreground truncate">
                        {a.name}
                      </div>
                      {inChain && (
                        <div className="text-[10px] text-muted-foreground">
                          {inChain.status === "active"
                            ? "â— currently working"
                            : inChain.status === "completed"
                              ? "âœ“ replied"
                              : "pending"}
                        </div>
                      )}
                    </div>
                    <MessageCircle
                      className="size-3.5 text-muted-foreground/40 group-hover:text-primary"
                      aria-hidden="true"
                    />
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

/* â”€â”€ Single node card â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */

function WorkflowNodeCard({
  node,
  onClick,
}: {
  node: WorkflowNode;
  onClick: () => void;
}) {
  const isActive = node.status === "active";
  const isCompleted = node.status === "completed";
  const isPending = node.status === "pending";

  return (
    <button
      onClick={onClick}
      className={cn(
        "flex flex-col items-center gap-1 px-3 py-2 rounded-lg border transition-all min-w-[72px]",
        "hover:scale-[1.02] active:scale-[0.98]",
        isActive && "bg-primary/10 border-primary text-primary shadow-md ring-2 ring-primary/30",
        isCompleted && "bg-card border-border text-muted-foreground hover:text-foreground",
        isPending && "bg-muted border-border border-dashed text-muted-foreground",
      )}
      title={`${node.name} â€” ${node.status === "active" ? "currently working" : node.status === "completed" ? "replied" : "pending"} (click to @mention)`}
    >
      <div className="relative">
        <AgentAvatar name={node.name} emoji={node.emoji} size="sm" />
        {/* Status badge over avatar */}
        {isActive && (
          <span
            className="absolute -top-0.5 -right-0.5 w-3 h-3 rounded-full bg-primary ring-2 ring-background flex items-center justify-center"
            aria-hidden="true"
          >
            <Loader2 className="size-2 text-primary-foreground animate-spin" />
          </span>
        )}
        {isCompleted && (
          <span
            className="absolute -top-0.5 -right-0.5 w-3 h-3 rounded-full bg-success ring-2 ring-background flex items-center justify-center"
            aria-hidden="true"
          >
            <Check className="size-2 text-white" strokeWidth={3} />
          </span>
        )}
      </div>
      <span className="text-[10px] font-medium leading-tight max-w-[72px] truncate">
        {node.name}
      </span>
    </button>
  );
}
