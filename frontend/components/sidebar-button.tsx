"use client";

import { useCallback, useEffect, useState } from "react";
import { PanelLeft, Clock, Loader2, Bot, MessageSquare, ChevronDown, ChevronRight } from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";
import Image from "next/image";
import { ISession, AgentDefinition } from "@/typings/agent";
import Cookies from "js-cookie";
import dayjs from "dayjs";
import { useSearchParams } from "next/navigation";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { Orbitron } from "next/font/google";
import { brandingConfig, getLogoAlt } from "@/config/branding";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";
const MAX_RECENT_SESSIONS = 5;

const orbitron = Orbitron({
  subsets: ["latin"],
});

interface SidebarButtonProps {
  className?: string;
  workspaceInfo?: string;
}

const SidebarButton = ({ className, workspaceInfo }: SidebarButtonProps) => {
  const [isOpen, setIsOpen] = useState(false);
  const [sessions, setSessions] = useState<ISession[]>([]);
  const [agents, setAgents] = useState<AgentDefinition[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [isLoadingAgents, setIsLoadingAgents] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [sessionsExpanded, setSessionsExpanded] = useState(true);
  const [agentsExpanded, setAgentsExpanded] = useState(true);

  const searchParams = useSearchParams();
  const deviceId = Cookies.get("device_id") || "";

  // Get the current session ID from URL parameters
  useEffect(() => {
    const id = searchParams.get("id");
    if (id) {
      setActiveSessionId(id);
    }
  }, [searchParams]);

  const toggleSidebar = () => {
    setIsOpen(!isOpen);
  };

  const fetchSessions = useCallback(async () => {
    if (!deviceId) {
      console.log("No device ID found");
      return;
    }

    setIsLoading(true);
    setError(null);

    try {
      const response = await fetch(
        `${process.env.NEXT_PUBLIC_API_URL}/api/sessions/${deviceId}`
      );

      if (!response.ok) {
        throw new Error(`Error fetching sessions: ${response.statusText}`);
      }

      const data = await response.json();
      setSessions(data.sessions || []);
    } catch (err) {
      console.error("Failed to fetch sessions:", err);
      setError("Failed to load sessions.");
    } finally {
      setIsLoading(false);
    }
  }, [deviceId]);

  const fetchAgents = useCallback(async () => {
    if (!deviceId) return;

    setIsLoadingAgents(true);

    try {
      const response = await fetch(
        `${API_URL}/api/agents?owner_id=${encodeURIComponent(deviceId)}`
      );

      if (!response.ok) {
        throw new Error(`Error fetching agents: ${response.statusText}`);
      }

      const data = await response.json();
      setAgents(data.agents || []);
    } catch (err) {
      console.error("Failed to fetch agents:", err);
    } finally {
      setIsLoadingAgents(false);
    }
  }, [deviceId]);

  const handleSessionClick = (sessionId: string) => {
    window.location.href = `/?id=${sessionId}`;
  };

  const handleAgentChat = (agent: AgentDefinition) => {
    window.location.href = `/?agent_id=${agent.id}`;
  };

  const formatDate = (dateString: string) => {
    try {
      return dayjs(dateString).format("MMM D, YYYY h:mm A");
    } catch {
      return dateString;
    }
  };

  useEffect(() => {
    if (isOpen) {
      fetchSessions();
      fetchAgents();
    }
  }, [isOpen, fetchSessions, fetchAgents]);

  const recentSessions = sessions.slice(0, MAX_RECENT_SESSIONS);

  return (
    <>
      <Button
        variant="ghost"
        size="icon"
        onClick={toggleSidebar}
        className={cn(
          "fixed top-4 left-4 z-50 bg-card border border-border hover:bg-accent hover:text-accent-foreground transition-colors",
          className
        )}
      >
        <PanelLeft className="h-5 w-5" />
      </Button>

      <AnimatePresence>
        {isOpen && (
          <>
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 0.5 }}
              exit={{ opacity: 0 }}
              className="fixed inset-0 bg-black z-40 cursor-pointer"
              onClick={toggleSidebar}
            />

            <motion.div
              initial={{ x: "-100%" }}
              animate={{ x: 0 }}
              exit={{ x: "-100%" }}
              transition={{ type: "spring", damping: 25, stiffness: 300 }}
              className="fixed left-0 top-0 h-full w-[300px] bg-card border-r border-border z-50 overflow-hidden flex flex-col"
            >
              {/* Header */}
              <div className="p-4 border-b border-border flex items-center gap-3">
                <button
                  className="cursor-pointer flex items-center justify-center w-8 h-8 bg-accent hover:bg-accent/80 rounded-md transition-colors"
                  onClick={toggleSidebar}
                >
                  <PanelLeft className="h-5 w-5 text-accent-foreground" />
                </button>
                <div className="flex items-center gap-2">
                  <Image
                    src={brandingConfig.logos.icon}
                    alt={getLogoAlt()}
                    width={24}
                    height={24}
                    className="rounded-sm"
                    style={{ width: '24px', height: 'auto' }}
                  />
                  <span
                    className={`text-foreground text-lg font-serif ${orbitron.className}`}
                  >
                    {brandingConfig.agentName}
                  </span>
                </div>
              </div>

              <div className="flex-1 overflow-y-auto">
                {/* ─── Sessions Section ─── */}
                <div className="border-b border-border/50">
                  <button
                    onClick={() => setSessionsExpanded(!sessionsExpanded)}
                    className="w-full flex items-center gap-2 px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider hover:bg-accent/50 transition-colors"
                  >
                    {sessionsExpanded ? (
                      <ChevronDown className="h-3.5 w-3.5" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5" />
                    )}
                    <MessageSquare className="h-3.5 w-3.5" />
                    <span>Recent Sessions</span>
                    {sessions.length > 0 && (
                      <span className="ml-auto text-[10px] bg-muted/80 text-muted-foreground px-1.5 py-0.5 rounded-full">
                        {sessions.length}
                      </span>
                    )}
                  </button>

                  <AnimatePresence>
                    {sessionsExpanded && (
                      <motion.div
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: "auto", opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.2 }}
                        className="overflow-hidden"
                      >
                        <div className="px-2 pb-2">
                          {isLoading ? (
                            <div className="flex justify-center py-4">
                              <Loader2 className="h-5 w-5 text-muted-foreground animate-spin" />
                            </div>
                          ) : error ? (
                            <div className="text-destructive text-xs p-3 text-center">{error}</div>
                          ) : recentSessions.length === 0 ? (
                            <div className="text-muted-foreground text-xs p-3 text-center">
                              No sessions yet
                            </div>
                          ) : (
                            <div className="space-y-1">
                              {recentSessions.map((session) => (
                                <div
                                  key={session.id}
                                  onClick={() => handleSessionClick(session.id)}
                                  className={cn(
                                    "p-2.5 rounded-lg cursor-pointer hover:bg-accent transition-colors",
                                    activeSessionId === session.id ||
                                      workspaceInfo?.includes(session.id)
                                      ? "bg-accent border border-border"
                                      : ""
                                  )}
                                >
                                  <div className="text-foreground text-sm font-medium truncate">
                                    {session.first_message || "Untitled Session"}
                                  </div>
                                  <div className="text-muted-foreground text-xs flex items-center gap-1 mt-1">
                                    <Clock className="h-3 w-3" />
                                    {formatDate(session.created_at)}
                                  </div>
                                </div>
                              ))}
                              {sessions.length > MAX_RECENT_SESSIONS && (
                                <div className="text-center py-1">
                                  <span className="text-xs text-muted-foreground/70">
                                    +{sessions.length - MAX_RECENT_SESSIONS} more
                                  </span>
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </div>

                {/* ─── Agent Library Section ─── */}
                <div>
                  <button
                    onClick={() => setAgentsExpanded(!agentsExpanded)}
                    className="w-full flex items-center gap-2 px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider hover:bg-accent/50 transition-colors"
                  >
                    {agentsExpanded ? (
                      <ChevronDown className="h-3.5 w-3.5" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5" />
                    )}
                    <Bot className="h-3.5 w-3.5" />
                    <span>Agent Library</span>
                    {agents.length > 0 && (
                      <span className="ml-auto text-[10px] bg-primary/15 text-primary px-1.5 py-0.5 rounded-full">
                        {agents.length}
                      </span>
                    )}
                  </button>

                  <AnimatePresence>
                    {agentsExpanded && (
                      <motion.div
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: "auto", opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.2 }}
                        className="overflow-hidden"
                      >
                        <div className="px-2 pb-2">
                          {isLoadingAgents ? (
                            <div className="flex justify-center py-4">
                              <Loader2 className="h-5 w-5 text-muted-foreground animate-spin" />
                            </div>
                          ) : agents.length === 0 ? (
                            <div className="text-muted-foreground text-xs p-3 text-center">
                              <div className="mb-1">No agents yet</div>
                              <div className="text-[10px]">Create one from the settings panel</div>
                            </div>
                          ) : (
                            <div className="space-y-1">
                              {agents.map((agent) => {
                                const identity = agent.identity;
                                const displayName = identity?.name || agent.name;
                                const emoji = identity?.emoji || "🤖";
                                const skillCount = agent.skill_count ?? agent.skills?.length ?? 0;

                                return (
                                  <div
                                    key={agent.id}
                                    onClick={() => handleAgentChat(agent)}
                                    className="p-2.5 rounded-lg cursor-pointer hover:bg-accent transition-colors group"
                                  >
                                    <div className="flex items-center gap-2.5">
                                      {/* Avatar or emoji */}
                                      {identity?.avatar ? (
                                        <img
                                          src={identity.avatar}
                                          alt={displayName}
                                          className="w-7 h-7 rounded-full object-cover border border-border/50 flex-shrink-0"
                                        />
                                      ) : (
                                        <span className="text-lg flex-shrink-0 w-7 text-center" role="img">
                                          {emoji}
                                        </span>
                                      )}
                                      <div className="min-w-0 flex-1">
                                        <div className="text-foreground text-sm font-medium truncate">
                                          {displayName}
                                        </div>
                                        <div className="flex items-center gap-1.5 mt-0.5">
                                          {identity?.creature && (
                                            <span className="text-[10px] text-blue-400">
                                              {identity.creature}
                                            </span>
                                          )}
                                          {skillCount > 0 && (
                                            <span className="text-[10px] text-muted-foreground">
                                              {skillCount} skill{skillCount !== 1 ? "s" : ""}
                                            </span>
                                          )}
                                        </div>
                                      </div>
                                      {/* Chat arrow on hover */}
                                      <ChevronRight className="h-4 w-4 text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity flex-shrink-0" />
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </div>
              </div>
            </motion.div>
          </>
        )}
      </AnimatePresence>
    </>
  );
};

export default SidebarButton;
