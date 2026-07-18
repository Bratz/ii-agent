"use client";

/**
 * Sessions — full-width main-content view.
 *
 * Mirrors AgentLibraryView / OfficeListView for session-history browsing.
 * Mounted by <HomeContent> when `mainView === "sessions"`. Click a session
 * → navigate to /?id={sessionId} to resume it.
 */

import { useCallback, useEffect, useState } from "react";
import { MessageSquare, Clock, ArrowLeft, Loader2 } from "lucide-react";
import Cookies from "js-cookie";
import dayjs from "dayjs";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { ISession } from "@/typings/agent";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

interface SessionsListViewProps {
  onBack: () => void;
}

function truncateTitle(text: string, max = 80): string {
  const trimmed = text.trim();
  if (trimmed.length <= max) return trimmed;
  return trimmed.slice(0, max).trimEnd() + "…";
}

export default function SessionsListView({ onBack }: SessionsListViewProps) {
  const [sessions, setSessions] = useState<ISession[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const deviceId = Cookies.get("device_id") || "";

  const fetchSessions = useCallback(async () => {
    if (!deviceId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_URL}/api/sessions/${deviceId}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setSessions(data.sessions || []);
    } catch (err) {
      console.error("Failed to fetch sessions:", err);
      setError("Failed to load sessions.");
    } finally {
      setLoading(false);
    }
  }, [deviceId]);

  useEffect(() => {
    fetchSessions();
  }, [fetchSessions]);

  const handleClick = (sessionId: string) => {
    window.location.href = `/?id=${sessionId}`;
  };

  return (
    <div className="w-full max-w-5xl px-6 pt-20 pb-8 mx-auto">
      {/* Header */}
      <div className="flex items-center justify-between mb-6">
        <div className="flex items-center gap-3">
          <Button variant="ghost" size="icon" onClick={onBack} title="Back to chat">
            <ArrowLeft className="size-5" />
          </Button>
          <MessageSquare className="size-6 text-foreground" aria-hidden="true" />
          <h1 className="text-2xl font-semibold text-foreground tracking-tight">
            Sessions
          </h1>
          <span className="text-sm text-muted-foreground ml-2">
            {sessions.length} {sessions.length === 1 ? "session" : "sessions"}
          </span>
        </div>
      </div>

      {/* Body */}
      {loading ? (
        <div className="flex justify-center py-16">
          <Loader2 className="size-8 text-muted-foreground animate-spin" />
        </div>
      ) : error ? (
        <div className="text-center py-12 text-destructive text-sm">{error}</div>
      ) : sessions.length === 0 ? (
        <div className="text-center py-20 text-muted-foreground">
          <MessageSquare className="size-12 mx-auto mb-3 opacity-30" />
          <p className="text-lg font-medium mb-1">No sessions yet</p>
          <p className="text-sm">
            Start a chat from the home page to see sessions here.
          </p>
        </div>
      ) : (
        <div className="space-y-2">
          {sessions.map((session) => (
            <button
              key={session.id}
              onClick={() => handleClick(session.id)}
              className={cn(
                "w-full text-left p-4 rounded-lg transition-all group",
                "bg-card border border-border",
                "hover:border-foreground/60 hover:ring-2 hover:ring-foreground/15 hover:shadow-lg cursor-pointer",
              )}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <h3 className="text-base font-medium text-foreground truncate">
                    {session.first_message
                      ? truncateTitle(session.first_message, 100)
                      : "Untitled Session"}
                  </h3>
                  <div className="flex items-center gap-1.5 mt-1.5 text-xs text-muted-foreground">
                    <Clock className="size-3.5" />
                    <span>
                      {session.created_at
                        ? dayjs(session.created_at).format("MMM D, YYYY h:mm A")
                        : "Unknown date"}
                    </span>
                    <span className="ml-2 font-mono opacity-50">
                      {session.id.slice(0, 8)}
                    </span>
                  </div>
                </div>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
