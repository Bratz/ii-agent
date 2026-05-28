"use client";

/**
 * P10 — Per-Customer Session Thread
 *
 * Operator-only chronological feed of everything ONE customer experienced
 * across ALL agents that participated in their session. Bubbles are
 * coloured by agent_name (using the existing palette) so the operator
 * sees the full multi-agent collaboration as one thread.
 *
 * Subscribes to: /api/offices/{slug}/sessions/{customerDeviceId}/live
 *
 * Auth: backend requires `principal.is_operator` (P10.c).
 *
 * NOT here: input box. This is a read-only audit/monitoring view —
 * the customer's own session lives in the customer-channel app.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { ArrowLeft, CircleDot, User } from "lucide-react";
import Markdown from "@/components/markdown";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

// â”€â”€ Local types â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

interface SessionBubble {
  id: string;
  agentName: string;          // for colour + label (always populated by P10.b tee)
  turn?: number;
  text: string;
  isSubAgent?: boolean;
  timestamp: number;
}

// â”€â”€ Page â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export default function SessionThreadPage() {
  const params = useParams();
  const slug = params?.slug as string;
  const customerDeviceIdRaw = params?.customerDeviceId as string;
  const customerDeviceId = useMemo(
    () => decodeURIComponent(customerDeviceIdRaw || ""),
    [customerDeviceIdRaw],
  );

  const [bubbles, setBubbles] = useState<SessionBubble[]>([]);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState<string>("");
  const seenEventIdsRef = useRef<Set<number>>(new Set());
  const scrollRef = useRef<HTMLDivElement>(null);

  // Bubble id keyed on (agent, turn) within this customer's namespace.
  // The bus already filtered to one customer, so two agents replying in
  // the same turn (rare; happens if a sub-agent shares a turn number
  // with the parent) won't collide.
  const bubbleId = (agentName: string, turn: number | undefined) =>
    `${agentName}-${turn ?? 0}`;

  useEffect(() => {
    if (!slug || !customerDeviceId) return;

    const url = `${API_URL}/api/offices/${slug}/sessions/${encodeURIComponent(
      customerDeviceId,
    )}/live`;
    const es = new EventSource(url);

    es.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);

        const eid = data._event_id;
        if (typeof eid === "number") {
          if (seenEventIdsRef.current.has(eid)) return;
          seenEventIdsRef.current.add(eid);
        }

        if (data.event === "live_subscribed") {
          setConnected(true);
          return;
        }

        // The tee injects _agent on every frame for this customer
        // (P10.b). Prefer event-native agent_name when present so the
        // first frame of a turn carries the right label.
        const agentName: string = data.agent_name || data._agent || "Agent";
        const id = bubbleId(agentName, data.turn);

        if (data.event === "agent_response_start") {
          setBubbles((prev) => {
            if (prev.some((b) => b.id === id)) return prev;
            return [
              ...prev,
              {
                id,
                agentName,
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
            return [
              ...prev,
              {
                id,
                agentName,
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
                agentName,
                turn: data.turn,
                text: data.text || "",
                isSubAgent: data._sub_agent === true,
                timestamp: Date.now(),
              },
            ];
          });
        }
      } catch (err) {
        console.warn("[per-session /live] parse error:", err);
      }
    };

    es.onerror = () => {
      if (!connected) setError("Connection failed — is ws_server running?");
    };

    return () => {
      es.close();
      seenEventIdsRef.current.clear();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug, customerDeviceId]);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [bubbles.length]);

  const customerShort = useMemo(
    () => (customerDeviceId ? customerDeviceId.slice(0, 8) : "?"),
    [customerDeviceId],
  );

  const distinctAgents = useMemo(() => {
    const seen = new Set<string>();
    bubbles.forEach((b) => seen.add(b.agentName));
    return Array.from(seen);
  }, [bubbles]);

  return (
    <div className="min-h-screen bg-background text-foreground flex flex-col">
      <header className="surface-1 border-b border-border sticky top-0 z-10">
        <div className="max-w-5xl mx-auto px-4 py-2 flex items-center gap-3">
          <Link
            href={`/office/${slug}`}
            className="p-2 rounded hover:bg-muted transition-colors"
            aria-label="Back to office"
          >
            <ArrowLeft className="size-4" />
          </Link>
          <div className="size-9 rounded-full bg-muted flex items-center justify-center shrink-0">
            <User className="size-4 text-muted-foreground" />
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
              <span className="text-foreground font-medium truncate min-w-0">customer {customerShort}</span>
            </nav>
            <h1 className="text-base font-semibold truncate font-mono">
              customer {customerShort}
            </h1>
            <p
              className="text-xs text-muted-foreground truncate"
              title={customerDeviceId}
            >
              Per-customer session · {distinctAgents.length} agent
              {distinctAgents.length === 1 ? "" : "s"} involved
            </p>
          </div>
          <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
            <CircleDot
              className={`size-3 ${connected ? "text-success" : "text-muted-foreground"}`}
            />
            {connected ? "live" : "connecting…"}
          </span>
        </div>
      </header>

      {error && (
        <div className="max-w-5xl mx-auto w-full px-4 py-2">
          <div className="text-sm text-danger bg-danger/10 border border-danger/20 rounded-md px-3 py-2">
            {error}
          </div>
        </div>
      )}

      <div ref={scrollRef} className="flex-1 overflow-y-auto">
        <div className="max-w-5xl mx-auto px-4 py-6 space-y-3">
          {bubbles.length === 0 ? (
            <div className="text-center text-sm text-muted-foreground py-16">
              {connected
                ? "No activity yet. Bubbles appear here as agents work for this customer."
                : "Waiting for connection…"}
            </div>
          ) : (
            bubbles.map((b) => {
              return (
                <div
                  key={b.id}
                  className="rounded border bg-muted border-border px-3 py-2.5"
                >
                  <div className="flex items-center gap-2 mb-1.5">
                    <span className="text-xs font-semibold text-foreground">
                      {b.agentName}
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
