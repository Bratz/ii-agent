"use client";

/**
 * P10 — Per-Agent Timeline View
 *
 * Operator-only chronological feed of everything ONE agent is doing,
 * across ALL customers currently active in the office. Bubbles are
 * coloured by customer_device_id (stable hash â†’ palette) so the operator
 * can visually correlate which customer each bubble belongs to without
 * splitting the timeline into lanes.
 *
 * Subscribes to: /api/offices/{slug}/agents/{agentName}/live
 *
 * Auth: the backend requires `principal.is_operator` (P10.c). In dev
 * with AUTH_LEGACY_FALLBACK on, any session counts as operator.
 *
 * NOT here: voice input, orb, panels, workflow strip. This is a focused
 * monitoring view — the existing office page keeps the kitchen-sink UI.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { ArrowLeft, Bot, CircleDot, Users } from "lucide-react";
import Markdown from "@/components/markdown";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

// â”€â”€ Local types â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

interface AgentBubble {
  id: string;
  customerDeviceId: string;   // for colour + label
  turn?: number;
  text: string;
  isSubAgent?: boolean;       // synthetic frames from sessions_send replies
  timestamp: number;
}

// Customer identity helpers — first 8 chars of device_id as short label,
// agent-color palette (same hash function) for stable per-customer colour.
function customerLabel(deviceId: string): string {
  if (!deviceId) return "?";
  return deviceId.slice(0, 8);
}

// â”€â”€ Page â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export default function AgentTimelinePage() {
  const params = useParams();
  const slug = params?.slug as string;
  const agentNameRaw = params?.agentName as string;
  const agentName = useMemo(() => decodeURIComponent(agentNameRaw || ""), [agentNameRaw]);

  const [bubbles, setBubbles] = useState<AgentBubble[]>([]);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState<string>("");
  const seenEventIdsRef = useRef<Set<number>>(new Set());
  const scrollRef = useRef<HTMLDivElement>(null);

  // Stable bubble id per (customer, turn). Same pattern as the main office
  // page (P6.c) — agent_response_start creates, text_delta appends, end
  // finalises. Within a per-agent view, the customer namespace prevents
  // turns from different customers colliding on a shared id.
  const bubbleId = (customerDeviceId: string, turn: number | undefined) =>
    `${customerDeviceId}-${turn ?? 0}`;

  useEffect(() => {
    if (!slug || !agentName) return;

    const url = `${API_URL}/api/offices/${slug}/agents/${encodeURIComponent(
      agentName,
    )}/live`;
    const es = new EventSource(url);

    es.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);

        // De-dup ledger
        const eid = data._event_id;
        if (typeof eid === "number") {
          if (seenEventIdsRef.current.has(eid)) return;
          seenEventIdsRef.current.add(eid);
        }

        if (data.event === "live_subscribed") {
          setConnected(true);
          return;
        }

        // Per-agent feed: _customer is always populated by the bus.
        const customerDeviceId: string = data._customer || "unknown";
        const id = bubbleId(customerDeviceId, data.turn);

        if (data.event === "agent_response_start") {
          setBubbles((prev) => {
            if (prev.some((b) => b.id === id)) return prev;
            return [
              ...prev,
              {
                id,
                customerDeviceId,
                turn: data.turn,
                text: "",
                isSubAgent: data._sub_agent === true,
                timestamp: Date.now(),
              },
            ];
          });
        } else if (data.event === "text_delta") {
          setBubbles((prev) => {
            const existing = prev.find((b) => b.id === id);
            if (existing) {
              return prev.map((b) =>
                b.id === id ? { ...b, text: b.text + (data.delta || "") } : b,
              );
            }
            // Race: text_delta arrived before agent_response_start. Create
            // a placeholder so deltas aren't lost.
            return [
              ...prev,
              {
                id,
                customerDeviceId,
                turn: data.turn,
                text: data.delta || "",
                isSubAgent: false,
                timestamp: Date.now(),
              },
            ];
          });
        } else if (data.event === "agent_response_end") {
          setBubbles((prev) => {
            const existing = prev.find((b) => b.id === id);
            if (existing) {
              return prev.map((b) =>
                b.id === id ? { ...b, text: data.text || b.text } : b,
              );
            }
            return [
              ...prev,
              {
                id,
                customerDeviceId,
                turn: data.turn,
                text: data.text || "",
                isSubAgent: data._sub_agent === true,
                timestamp: Date.now(),
              },
            ];
          });
        }
        // tool_call, tool_result, thought — intentionally NOT rendered as
        // bubbles in this view to keep it focused on what the agent says.
        // A future enhancement can add a collapsible "activity" sub-row.
      } catch (err) {
        console.warn("[per-agent /live] parse error:", err);
      }
    };

    es.onerror = () => {
      // EventSource auto-reconnects; only show a banner if we never
      // connected.
      if (!connected) setError("Connection failed — is ws_server running?");
    };

    return () => {
      es.close();
      seenEventIdsRef.current.clear();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug, agentName]);

  // Auto-scroll to bottom on new bubble
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [bubbles.length]);

  // Group consecutive bubbles by customer for compact rendering.
  // (Visual grouping only — bubbles stay in chronological order.)
  const distinctCustomers = useMemo(() => {
    const seen = new Set<string>();
    bubbles.forEach((b) => seen.add(b.customerDeviceId));
    return Array.from(seen);
  }, [bubbles]);

  return (
    <div className="min-h-screen bg-background text-foreground flex flex-col">
      {/* Header */}
      <header className="surface-1 border-b border-border sticky top-0 z-10">
        <div className="max-w-5xl mx-auto px-4 py-2 flex items-center gap-3">
          <Link
            href={`/office/${slug}`}
            className="p-2 rounded hover:bg-muted transition-colors"
            aria-label="Back to office"
          >
            <ArrowLeft className="size-4" />
          </Link>
          <div className="size-9 rounded-full flex items-center justify-center shrink-0 bg-muted border border-border text-foreground">
            <Bot className="size-4 text-muted-foreground" />
          </div>
          <div className="min-w-0 flex-1">
            {/* Breadcrumb — same pattern as the main office page so deep-linked
                operators get the spatial orientation they expect. */}
            <nav className="flex items-center gap-1 text-xs text-muted-foreground mb-0.5 whitespace-nowrap">
              <Link href="/" className="hover:text-foreground transition-colors flex-shrink-0">chatGBP</Link>
              <span aria-hidden="true" className="flex-shrink-0">{"›"}</span>
              <Link href="/?view=offices" className="hover:text-foreground transition-colors flex-shrink-0">Offices</Link>
              <span aria-hidden="true" className="flex-shrink-0">{"›"}</span>
              <Link href={`/office/${slug}`} className="hover:text-foreground transition-colors flex-shrink-0">{slug}</Link>
              <span aria-hidden="true" className="flex-shrink-0">{"›"}</span>
              <span className="text-foreground font-medium truncate min-w-0">{agentName}</span>
            </nav>
            <h1 className="text-base font-semibold truncate text-foreground">
              {agentName}
            </h1>
            <p className="text-xs text-muted-foreground truncate">
              Per-agent timeline
            </p>
          </div>
          <div className="flex items-center gap-3 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1.5">
              <Users className="size-3.5" />
              {distinctCustomers.length} customer{distinctCustomers.length === 1 ? "" : "s"}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <CircleDot
                className={`size-3 ${connected ? "text-success" : "text-muted-foreground"}`}
              />
              {connected ? "live" : "connecting…"}
            </span>
          </div>
        </div>
      </header>

      {/* Error banner */}
      {error && (
        <div className="max-w-5xl mx-auto w-full px-4 py-2">
          <div className="text-sm text-danger bg-danger/10 border border-danger/20 rounded-md px-3 py-2">
            {error}
          </div>
        </div>
      )}

      {/* Timeline */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto">
        <div className="max-w-5xl mx-auto px-4 py-6 space-y-3">
          {bubbles.length === 0 ? (
            <div className="text-center text-sm text-muted-foreground py-16">
              {connected
                ? `${agentName} is idle. Bubbles will appear here as the agent works for any customer in the office.`
                : "Waiting for connection…"}
            </div>
          ) : (
            bubbles.map((b) => {
              return (
                <div
                  key={b.id}
                  className="rounded border bg-muted border-border px-3 py-2.5 transition-colors"
                >
                  <div className="flex items-center gap-2 mb-1.5">
                    <span
                      className="text-xs font-mono px-1.5 py-0.5 rounded bg-background border border-border text-foreground"
                      title={`Customer device_id: ${b.customerDeviceId}`}
                    >
                      {customerLabel(b.customerDeviceId)}
                    </span>
                    {b.isSubAgent && (
                      <span className="text-[10px] uppercase tracking-wide text-muted-foreground">
                        via sessions_send
                      </span>
                    )}
                    {typeof b.turn === "number" && (
                      <span className="text-[10px] text-muted-foreground ml-auto">
                        turn {b.turn}
                      </span>
                    )}
                  </div>
                  <div className="prose prose-sm dark:prose-invert max-w-none">
                    <Markdown>{b.text || "…"}</Markdown>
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
