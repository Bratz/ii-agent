"use client";

import React, { useEffect, useState, useCallback } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { ShieldAlert, ShieldCheck, ShieldX, Clock } from "lucide-react";

interface ApprovalRequest {
  approval_id: string;
  action_description: string;
  command?: string;
  risk_level: "low" | "medium" | "high";
}

interface ApprovalDialogProps {
  /** Function to send WebSocket messages */
  sendMessage: (payload: { type: string; content: Record<string, unknown> }) => boolean;
}

const RISK_COLORS = {
  low: { bg: "bg-green-500/10", border: "border-green-500/30", text: "text-green-400", badge: "bg-green-500/20" },
  medium: { bg: "bg-yellow-500/10", border: "border-yellow-500/30", text: "text-yellow-400", badge: "bg-yellow-500/20" },
  high: { bg: "bg-red-500/10", border: "border-red-500/30", text: "text-red-400", badge: "bg-red-500/20" },
};

export default function ApprovalDialog({ sendMessage }: ApprovalDialogProps) {
  const [requests, setRequests] = useState<ApprovalRequest[]>([]);

  // Listen for approval_required events from the WebSocket event stream
  useEffect(() => {
    const handler = (event: CustomEvent<ApprovalRequest>) => {
      setRequests((prev) => [...prev, event.detail]);
    };

    window.addEventListener("approval_required", handler as EventListener);
    return () => window.removeEventListener("approval_required", handler as EventListener);
  }, []);

  const handleResponse = useCallback(
    (approvalId: string, approved: boolean) => {
      sendMessage({
        type: "approval_response",
        content: { approval_id: approvalId, approved },
      });
      setRequests((prev) => prev.filter((r) => r.approval_id !== approvalId));
    },
    [sendMessage]
  );

  if (requests.length === 0) return null;

  return (
    <AnimatePresence>
      {requests.map((req) => {
        const colors = RISK_COLORS[req.risk_level] || RISK_COLORS.medium;
        return (
          <motion.div
            key={req.approval_id}
            initial={{ opacity: 0, y: 20, scale: 0.95 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -20, scale: 0.95 }}
            className={`fixed bottom-24 left-1/2 -translate-x-1/2 z-50 w-full max-w-lg
                        ${colors.bg} ${colors.border} border rounded-xl p-5 shadow-2xl backdrop-blur-sm`}
          >
            {/* Header */}
            <div className="flex items-center gap-3 mb-3">
              <ShieldAlert className={`size-5 ${colors.text}`} />
              <h3 className="text-sm font-semibold text-zinc-100">Approval Required</h3>
              <span className={`ml-auto text-xs px-2 py-0.5 rounded-full ${colors.badge} ${colors.text} font-medium`}>
                {req.risk_level.toUpperCase()} RISK
              </span>
            </div>

            {/* Description */}
            <p className="text-sm text-zinc-300 mb-2">{req.action_description}</p>

            {/* Command (if provided) */}
            {req.command && (
              <pre className="text-xs bg-zinc-900/50 rounded-lg p-3 mb-4 text-zinc-400 overflow-x-auto font-mono">
                {req.command}
              </pre>
            )}

            {/* Actions */}
            <div className="flex gap-3 mt-4">
              <button
                onClick={() => handleResponse(req.approval_id, true)}
                className="flex-1 flex items-center justify-center gap-2 px-4 py-2 rounded-lg
                           bg-green-600 hover:bg-green-500 text-white text-sm font-medium
                           transition-colors"
              >
                <ShieldCheck className="size-4" />
                Approve
              </button>
              <button
                onClick={() => handleResponse(req.approval_id, false)}
                className="flex-1 flex items-center justify-center gap-2 px-4 py-2 rounded-lg
                           bg-zinc-700 hover:bg-zinc-600 text-zinc-200 text-sm font-medium
                           transition-colors"
              >
                <ShieldX className="size-4" />
                Deny
              </button>
            </div>

            {/* Timeout indicator */}
            <div className="flex items-center gap-1 mt-3 text-xs text-zinc-500">
              <Clock className="size-3" />
              Auto-denies after 2 minutes
            </div>
          </motion.div>
        );
      })}
    </AnimatePresence>
  );
}
