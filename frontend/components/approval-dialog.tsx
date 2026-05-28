"use client";

import React, { useEffect, useState, useCallback, useRef } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { ShieldAlert, ShieldCheck, ShieldX, Clock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export interface ApprovalRequest {
  approval_id: string;
  action_description: string;
  command?: string;
  risk_level: "low" | "medium" | "high";
}

export type Decision = "allow-once" | "always" | "deny";

/* ── Risk theme mapping ──────────────────────────────────────────────
   Maps the request's risk_level onto the design-token semantic tones.
   No primitive colours, no alpha-suffixed panel surfaces. */
const RISK_THEME: Record<
  ApprovalRequest["risk_level"],
  { bg: string; text: string; ring: string }
> = {
  low:    { bg: "bg-success-bg", text: "text-success",     ring: "border-success"     },
  medium: { bg: "bg-warn-bg",    text: "text-warn",        ring: "border-warn"        },
  high:   { bg: "bg-danger-bg",  text: "text-danger",      ring: "border-danger"      },
};

const DEFAULT_AUTO_DENY_MS = 120_000; // 2 minutes

/* ── Shared card ─────────────────────────────────────────────────────
   Render contract for a single approval request. Common to both
   transport wrappers (event-driven for the WebSocket flow, controlled
   for the office HTTP flow). */
interface ApprovalCardOptions {
  /** Show a third "Always Allow" button between Deny and Approve.
      Maps to the office's allow-always policy. Default: false. */
  allowAlways?: boolean;
  /** Scope label rendered under the title (e.g. office name). */
  scopeLabel?: string;
  /** When true, high-risk requests require typing APPROVE.
      Default: true (canonical WebSocket flow). */
  confirmHighRisk?: boolean;
  /** Auto-deny timer in ms; pass 0 to disable.
      Default: 120_000 (canonical flow). */
  autoDenyMs?: number;
}

interface ApprovalCardProps extends ApprovalCardOptions {
  req: ApprovalRequest;
  onRespond: (decision: Decision) => void;
}

function ApprovalCard({
  req,
  onRespond,
  allowAlways = false,
  scopeLabel,
  confirmHighRisk = true,
  autoDenyMs = DEFAULT_AUTO_DENY_MS,
}: ApprovalCardProps) {
  const theme = RISK_THEME[req.risk_level] ?? RISK_THEME.medium;
  const isHigh = req.risk_level === "high";
  const enforceTyped = confirmHighRisk && isHigh;

  const [confirmText, setConfirmText] = useState("");
  const [barStarted, setBarStarted] = useState(false);
  const barRef = useRef<HTMLDivElement>(null);

  // Kick off the progress-bar CSS transition after mount
  useEffect(() => {
    if (autoDenyMs <= 0) return;
    const frame = requestAnimationFrame(() => setBarStarted(true));
    return () => cancelAnimationFrame(frame);
  }, [autoDenyMs]);

  // Auto-deny after configured timeout
  useEffect(() => {
    if (autoDenyMs <= 0) return;
    const timer = setTimeout(() => onRespond("deny"), autoDenyMs);
    return () => clearTimeout(timer);
  }, [req.approval_id, onRespond, autoDenyMs]);

  const approveDisabled = enforceTyped && confirmText !== "APPROVE";

  return (
    <motion.div
      key={req.approval_id}
      initial={{ opacity: 0, y: 20, scale: 0.95 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: -20, scale: 0.95 }}
      className="fixed bottom-24 left-1/2 -translate-x-1/2 z-50 w-full max-w-lg surface-floating overflow-hidden"
    >
      {/* Header */}
      <div className={cn("flex items-center gap-3 px-5 py-3 border-b", theme.bg, theme.ring)}>
        <ShieldAlert className={cn("size-5", theme.text)} />
        <div className="flex-1 min-w-0">
          <h3 className="text-sm font-semibold text-foreground">Approval Required</h3>
          {scopeLabel && (
            <p className="text-xs text-muted-foreground truncate" title={scopeLabel}>
              {scopeLabel}
            </p>
          )}
        </div>
        <span className={cn(
          "text-xs px-2 py-0.5 rounded font-mono uppercase tracking-wider border",
          theme.bg, theme.text, theme.ring,
        )}>
          {req.risk_level} risk
        </span>
      </div>

      {/* Body */}
      <div className="px-5 py-4 space-y-3">
        <p className="text-sm text-foreground">{req.action_description}</p>
        {req.command && (
          <pre className="text-xs surface-2 px-3 py-2 overflow-x-auto text-muted-foreground font-mono">
            {req.command}
          </pre>
        )}

        {/* Typed confirmation for high-risk (when enforceTyped) */}
        {enforceTyped && (
          <div>
            <label className="block text-xs text-muted-foreground mb-1">
              Type <span className="font-bold text-danger">APPROVE</span> to confirm this high-risk action
            </label>
            <input
              type="text"
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
              placeholder="APPROVE"
              className="w-full px-3 py-1.5 rounded bg-muted text-foreground text-sm border border-danger focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none"
            />
          </div>
        )}
      </div>

      {/* Actions */}
      <div className="px-5 py-3 border-t border-border flex gap-3 justify-end">
        <Button variant="outline" size="sm" onClick={() => onRespond("deny")}>
          <ShieldX className="size-4 mr-1.5" />
          Deny
        </Button>
        {allowAlways && (
          <Button
            variant="secondary"
            size="sm"
            onClick={() => onRespond("always")}
            title="Approve and remember for future similar commands"
          >
            Always Allow
          </Button>
        )}
        <Button
          variant={isHigh ? "destructive" : "default"}
          size="sm"
          disabled={approveDisabled}
          onClick={() => onRespond("allow-once")}
        >
          <ShieldCheck className="size-4 mr-1.5" />
          Approve
        </Button>
      </div>

      {/* Timeout progress bar */}
      {autoDenyMs > 0 && (
        <div className="px-5 pb-3">
          <div className="flex items-center gap-1 text-xs text-muted-foreground mb-1">
            <Clock className="size-3" />
            Auto-denies after {Math.round(autoDenyMs / 1000)}s
          </div>
          <div className="h-1 w-full rounded bg-muted overflow-hidden">
            <div
              ref={barRef}
              className={cn("h-full", isHigh ? "bg-danger" : "bg-warn")}
              style={{
                width: barStarted ? "0%" : "100%",
                transition: `width ${autoDenyMs}ms linear`,
              }}
            />
          </div>
        </div>
      )}
    </motion.div>
  );
}

/* ── Event-driven wrapper (canonical agent flow) ─────────────────────
   Listens for `approval_required` window events; relays the user's
   decision via the supplied sendMessage callback. */
interface ApprovalDialogProps extends ApprovalCardOptions {
  /** WebSocket sender used to ship the response payload back. */
  sendMessage: (payload: { type: string; content: Record<string, unknown> }) => boolean;
}

export default function ApprovalDialog({ sendMessage, ...options }: ApprovalDialogProps) {
  const [requests, setRequests] = useState<ApprovalRequest[]>([]);

  useEffect(() => {
    const handler = (event: CustomEvent<ApprovalRequest>) => {
      setRequests((prev) => [...prev, event.detail]);
    };
    window.addEventListener("approval_required", handler as EventListener);
    return () => window.removeEventListener("approval_required", handler as EventListener);
  }, []);

  const respondTo = useCallback(
    (approvalId: string, decision: Decision) => {
      // For backward compatibility the WebSocket protocol still accepts
      // a boolean `approved` — collapse Decision down. We additionally
      // send the raw decision string so newer back-ends can opt into
      // the 3-tier flow.
      const approved = decision !== "deny";
      sendMessage({
        type: "approval_response",
        content: { approval_id: approvalId, approved, decision },
      });
      setRequests((prev) => prev.filter((r) => r.approval_id !== approvalId));
    },
    [sendMessage],
  );

  if (requests.length === 0) return null;

  return (
    <AnimatePresence>
      {requests.map((req) => (
        <ApprovalCard
          key={req.approval_id}
          req={req}
          onRespond={(decision) => respondTo(req.approval_id, decision)}
          {...options}
        />
      ))}
    </AnimatePresence>
  );
}

/* ── Controlled wrapper (office HTTP flow) ───────────────────────────
   Parent owns the pendingApproval state and posts the response
   itself; this wrapper only renders the card. Used by the office
   chat where decisions go through /api/office-approval-response with
   a 3-tier (allow-once / always / deny) shape and an office_slug.

   Per the Phase-5 handoff guidance, this is the single allowed prop
   addition because the safety story requires explicitly naming the
   office for high-risk multi-agent approvals. */
interface ControlledApprovalDialogProps extends ApprovalCardOptions {
  request: ApprovalRequest | null;
  onRespond: (decision: Decision) => void;
}

export function ControlledApprovalDialog({
  request,
  onRespond,
  ...options
}: ControlledApprovalDialogProps) {
  return (
    <AnimatePresence>
      {request && (
        <ApprovalCard req={request} onRespond={onRespond} {...options} />
      )}
    </AnimatePresence>
  );
}
