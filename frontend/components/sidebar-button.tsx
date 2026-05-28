"use client";

import { useCallback, useEffect, useState } from "react";
import {
  PanelLeft,
  Clock,
  Loader2,
  Bot,
  MessageSquare,
  ChevronDown,
  ChevronRight,
  Pencil,
  Trash2,
  MessageCircle,
  Plus,
  UserCircle,
  Building2,
  ShieldCheck,
} from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";
import Image from "next/image";
import { ISession, AgentDefinition } from "@/typings/agent";
import Cookies from "js-cookie";
import dayjs from "dayjs";
import { useSearchParams, useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { AgentAvatar } from "@/components/inter-agent-thread";
import { brandingConfig, getLogoAlt } from "@/config/branding";
import { useAgentApi } from "@/hooks/use-agent-api";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";
const MAX_RECENT_SESSIONS = 5;

interface SidebarButtonProps {
  className?: string;
  workspaceInfo?: string;
  onChatWithAgent?: (agentId: string) => void;
  onEditAgent?: (agentId: string) => void;
  onCreateAgent?: () => void;
  onCreateOffice?: () => void;
  onOpenProfile?: () => void;
  selectedAgentId?: string | null;
  // Main-content router. When provided, the sidebar surfaces Sessions /
  // Agent Library / Offices as menu BUTTONS (not accordions); clicking
  // them invokes this callback and closes the sidebar. The host owns
  // rendering the grid/list view in the main area.
  onSelectMainView?: (view: "agents" | "offices" | "sessions" | "approvals" | "chat") => void;
  // Currently-active main view; used to highlight the matching menu item.
  activeMainView?: "agents" | "offices" | "sessions" | "approvals" | "chat";
}

// Office tiles render as typographic initials (e.g. "TO" for "Treasury
// Office"). The rainbow OFFICE_ACCENTS palette was retired in the banking
// redirection — banking surfaces don't carry decorative colour, they carry
// identity through type. AGENT_COLORS in inter-agent-thread.tsx was retired
// in the same sweep for the same reason.
function officeInitials(name: string): string {
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map(w => w[0]?.toUpperCase() || "")
    .join("");
}

function truncateSessionTitle(text: string, max = 40): string {
  const trimmed = text.trim();
  if (trimmed.length <= max) return trimmed;
  return trimmed.slice(0, max).trimEnd() + "…";
}

const SidebarButton = ({
  className,
  workspaceInfo,
  onChatWithAgent,
  onEditAgent,
  onCreateAgent,
  onCreateOffice,
  onOpenProfile,
  selectedAgentId,
  onSelectMainView,
  activeMainView,
}: SidebarButtonProps) => {
  const router = useRouter();
  const [isOpen, setIsOpen] = useState(false);
  const [officesExpanded, setOfficesExpanded] = useState(true);
  const [offices, setOffices] = useState<any[]>([]);
  const [sessions, setSessions] = useState<ISession[]>([]);
  const [agents, setAgents] = useState<AgentDefinition[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [isLoadingAgents, setIsLoadingAgents] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [sessionsExpanded, setSessionsExpanded] = useState(true);
  const [agentsExpanded, setAgentsExpanded] = useState(true);
  // Pending approvals count — surfaced as a badge on the Approvals menu
  // item so the operator knows when something needs attention. Lazy: only
  // polled while the sidebar is open. count_only=1 keeps the payload tiny.
  const [pendingApprovalsCount, setPendingApprovalsCount] = useState<number>(0);

  const searchParams = useSearchParams();
  const deviceId = Cookies.get("device_id") || "";
  const { deleteAgent } = useAgentApi();
  const [userInitial, setUserInitial] = useState<string>("");

  // Read user profile name from localStorage (cached by profile-modal.tsx).
  // Refresh on sidebar open so a freshly-saved name shows immediately.
  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      const stored = localStorage.getItem("user_profile");
      if (stored) {
        const parsed = JSON.parse(stored);
        const name: string | undefined = parsed?.name;
        if (name && name.trim().length > 0) {
          setUserInitial(name.trim().charAt(0).toUpperCase());
          return;
        }
      }
    } catch {
      /* ignore */
    }
    setUserInitial("");
  }, [isOpen]);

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

  // Fetch offices
  const fetchOffices = useCallback(async () => {
    if (!deviceId) return;
    try {
      const res = await fetch(`${API_URL}/api/offices?device_id=${encodeURIComponent(deviceId)}`);
      if (res.ok) {
        const data = await res.json();
        setOffices(data.offices || []);
      }
    } catch { /* ignore */ }
  }, [deviceId]);

  // Fetch pending approvals count — count_only=1 keeps the payload at one
  // integer regardless of how many pending rows exist. Best-effort: a 4xx
  // or 5xx leaves the badge at zero rather than spamming console errors.
  const fetchPendingApprovals = useCallback(async () => {
    if (!deviceId) return;
    try {
      const res = await fetch(
        `${API_URL}/api/approvals?device_id=${encodeURIComponent(deviceId)}&status=pending&count_only=1`,
      );
      if (res.ok) {
        const data = await res.json();
        setPendingApprovalsCount(typeof data.count === "number" ? data.count : 0);
      }
    } catch { /* ignore */ }
  }, [deviceId]);

  useEffect(() => {
    fetchOffices();
    fetchPendingApprovals();
  }, [fetchOffices, fetchPendingApprovals]);

  const handleSessionClick = (sessionId: string) => {
    window.location.href = `/?id=${sessionId}`;
  };

  const handleAgentChat = (agent: AgentDefinition) => {
    if (onChatWithAgent) {
      onChatWithAgent(agent.id);
      setIsOpen(false);
    } else {
      window.location.href = `/?agent_id=${agent.id}`;
    }
  };

  const handleAgentEdit = (agent: AgentDefinition) => {
    if (onEditAgent) {
      onEditAgent(agent.id);
      setIsOpen(false);
    }
  };

  const handleAgentDelete = async (agent: AgentDefinition) => {
    const confirmed = confirm(
      `Delete agent "${agent.identity?.name || agent.name}"? This cannot be undone.`
    );
    if (!confirmed) return;
    try {
      await deleteAgent(agent.id);
      await fetchAgents();
    } catch (err) {
      console.error("Failed to delete agent:", err);
    }
  };

  const handleCreateAgent = () => {
    if (onCreateAgent) {
      onCreateAgent();
      setIsOpen(false);
    }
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
      {/* Hamburger toggle */}
      <Button
        variant="ghost"
        size="icon"
        onClick={toggleSidebar}
        className={cn(
          "fixed top-4 left-4 z-50",
          "bg-card",
          "border border-border",
          "hover:bg-secondary",
          "shadow-sm transition-all",
          className
        )}
      >
        <PanelLeft className="size-5" />
      </Button>

      <AnimatePresence>
        {isOpen && (
          <>
            {/* ─── Sidebar panel ─── */}
            <motion.div
              initial={{ x: "-100%" }}
              animate={{ x: 0 }}
              exit={{ x: "-100%" }}
              transition={{ type: "spring", damping: 25, stiffness: 300 }}
              className={cn(
                "fixed left-0 top-0 h-full w-[300px] z-50 overflow-hidden flex flex-col",
                "surface-floating",
                "border-r border-border",
                "shadow-lg"
              )}
            >
              {/* ─── Header ─── */}
              <div
                className={cn(
                  "p-4 flex items-center gap-3",
                  "border-b border-border"
                )}
              >
                <button
                  className={cn(
                    "cursor-pointer flex items-center justify-center w-8 h-8 rounded transition-all",
                    "bg-muted hover:bg-muted border border-border"
                  )}
                  onClick={toggleSidebar}
                >
                  <PanelLeft className="size-5 text-foreground" />
                </button>
                <div className="flex items-center gap-2">
                  <span
                    className="text-foreground text-lg font-semibold tracking-tight"
                  >
                    {brandingConfig.appName}
                  </span>
                </div>
              </div>

              {/* ─── Scrollable content ─── */}
              <div className="flex-1 overflow-y-auto scrollbar-thin">
                {/* â”â”â” Sessions Section (legacy inline accordion) â”â”â”
                    Hidden when onSelectMainView is set — the menu button
                    above replaces it. */}
                {!onSelectMainView && (
                <div className="border-b border-border">
                  <button
                    onClick={() => setSessionsExpanded(!sessionsExpanded)}
                    className={cn(
                      "w-full flex items-center gap-2 px-4 py-3",
                      "text-xs font-semibold text-muted-foreground uppercase tracking-wider",
                      "hover:bg-muted transition-colors"
                    )}
                  >
                    {sessionsExpanded ? (
                      <ChevronDown className="size-3.5" />
                    ) : (
                      <ChevronRight className="size-3.5" />
                    )}
                    <MessageSquare className="size-3.5" />
                    <span>Recent Sessions</span>
                    {sessions.length > 0 && (
                      <span className="ml-auto text-xs font-mono bg-muted text-muted-foreground px-1.5 py-0.5 rounded border border-border">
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
                              <Loader2 className="size-5 text-muted-foreground animate-spin" />
                            </div>
                          ) : error ? (
                            <div className="text-destructive text-xs p-3 text-center">
                              {error}
                            </div>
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
                                    "p-2.5 rounded-lg cursor-pointer transition-all",
                                    "hover:bg-muted border border-transparent",
                                    activeSessionId === session.id ||
                                      workspaceInfo?.includes(session.id)
                                      ? "bg-muted border-border shadow-sm"
                                      : ""
                                  )}
                                >
                                  <div className="text-foreground text-sm font-medium truncate">
                                    {session.first_message
                                      ? truncateSessionTitle(session.first_message, 40)
                                      : "Untitled Session"}
                                  </div>
                                  <div className="text-muted-foreground text-xs flex items-center gap-1 mt-1">
                                    <Clock className="size-3" />
                                    {formatDate(session.created_at)}
                                  </div>
                                </div>
                              ))}
                              {sessions.length > MAX_RECENT_SESSIONS && (
                                <div className="text-center py-1">
                                  <span className="text-xs text-muted-foreground">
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
                )}

                {/* â”â”â” Menu items (when host opted in via onSelectMainView) â”â”â”
                    Sessions / Agent Library / Offices render as top-level
                    menu BUTTONS that switch the main-content view. The legacy
                    inline lists below are hidden in this mode to avoid
                    duplication. */}
                {onSelectMainView && (
                  <div className="border-b border-border py-2">
                    {[
                      { key: "sessions" as const, icon: <MessageSquare className="size-3.5" />, label: "Sessions", count: sessions.length },
                      { key: "agents" as const, icon: <Bot className="size-3.5" />, label: "Agent Library", count: agents.length },
                      { key: "offices" as const, icon: <Building2 className="size-3.5" />, label: "Offices", count: offices.length },
                      // Approvals — audit trail of every request_approval
                      // across every office, grouped by agent in the view.
                      // Badge shows PENDING count specifically — that's the
                      // actionable subset; decided rows are history.
                      { key: "approvals" as const, icon: <ShieldCheck className="size-3.5" />, label: "Approvals", count: pendingApprovalsCount },
                    ].map((item) => {
                      const isActive = activeMainView === item.key;
                      return (
                        <button
                          key={item.key}
                          onClick={() => {
                            onSelectMainView(item.key);
                            setIsOpen(false);
                          }}
                          className={cn(
                            "w-full flex items-center gap-2 px-4 py-2.5",
                            "text-sm font-medium transition-colors text-left",
                            isActive
                              ? "bg-accent text-accent-foreground border-l-2 border-accent-foreground"
                              : "text-foreground hover:bg-muted border-l-2 border-transparent"
                          )}
                        >
                          {item.icon}
                          <span className="flex-1">{item.label}</span>
                          {item.count > 0 && (
                            <span className={cn(
                              "text-xs font-mono px-1.5 py-0.5 rounded border",
                              isActive
                                ? "bg-background text-accent border-accent"
                                : "bg-muted text-muted-foreground border-border"
                            )}>
                              {item.count}
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                )}

                {/* â”â”â” Agent Library Section (legacy inline list) â”â”â”
                    Hidden when onSelectMainView is set — the menu button
                    above replaces it. Kept inline for hosts that don't
                    opt-in to the main-view router. */}
                {!onSelectMainView && (
                <div>
                  <button
                    onClick={() => setAgentsExpanded(!agentsExpanded)}
                    className={cn(
                      "w-full flex items-center gap-2 px-4 py-3",
                      "text-xs font-semibold text-muted-foreground uppercase tracking-wider",
                      "hover:bg-muted transition-colors"
                    )}
                  >
                    {agentsExpanded ? (
                      <ChevronDown className="size-3.5" />
                    ) : (
                      <ChevronRight className="size-3.5" />
                    )}
                    <Bot className="size-3.5" />
                    <span>Agent Library</span>
                    {agents.length > 0 && (
                      <span className="ml-auto text-xs font-mono bg-background text-accent px-1.5 py-0.5 rounded border border-accent">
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
                          {/* ── Create New Agent button ── */}
                          <button
                            onClick={handleCreateAgent}
                            className={cn(
                              "w-full flex items-center gap-2 px-3 py-2 mb-2 rounded-lg text-xs",
                              "border border-dashed border-border",
                              "text-muted-foreground hover:text-foreground",
                              "hover:bg-muted hover:border-accent",
                              "transition-all cursor-pointer"
                            )}
                          >
                            <Plus className="size-3.5" />
                            <span>Create New Agent</span>
                          </button>

                          {isLoadingAgents ? (
                            <div className="flex justify-center py-4">
                              <Loader2 className="size-5 text-muted-foreground animate-spin" />
                            </div>
                          ) : agents.length === 0 ? (
                            <div className="text-muted-foreground text-xs p-3 text-center">
                              <div className="mb-1">No agents yet</div>
                              <div className="text-xs text-muted-foreground">
                                Click above to create your first agent
                              </div>
                            </div>
                          ) : (
                            <div className="space-y-1">
                              {agents.map((agent) => {
                                const identity = agent.identity;
                                const displayName =
                                  identity?.name || agent.name;
                                const skillCount =
                                  agent.skill_count ??
                                  agent.skills?.length ??
                                  0;
                                const isSelected =
                                  selectedAgentId === agent.id;
                                const modelShort = agent.model
                                  ? agent.model
                                      .replace(/^(claude-|gpt-|gemini-)/, "")
                                      .split("-")
                                      .slice(0, 2)
                                      .join("-")
                                  : null;

                                return (
                                  <div
                                    key={agent.id}
                                    className={cn(
                                      "p-2.5 rounded-lg transition-all group",
                                      "hover:bg-muted border border-transparent",
                                      isSelected &&
                                        "bg-muted border-border shadow-sm"
                                    )}
                                  >
                                    <div className="flex items-center gap-2.5">
                                      {/* Avatar */}
                                      {identity?.avatar ? (
                                        <img
                                          src={identity.avatar}
                                          alt={displayName}
                                          className={cn(
                                            "w-8 h-8 rounded-full object-cover flex-shrink-0",
                                            "border-2 border-border shadow-sm"
                                          )}
                                        />
                                      ) : (
                                        <AgentAvatar name={displayName} emoji={identity?.emoji} size="md" />
                                      )}
                                      <div className="min-w-0 flex-1">
                                        <div className="text-foreground text-sm font-medium truncate">
                                          {displayName}
                                        </div>
                                        <div className="flex items-center gap-1.5 mt-0.5 flex-wrap">
                                          {identity?.creature && (
                                            <span
                                              className="text-xs text-accent-foreground leading-snug break-words"
                                              style={{
                                                display: "-webkit-box",
                                                WebkitLineClamp: 2,
                                                WebkitBoxOrient: "vertical",
                                                overflow: "hidden",
                                              }}
                                            >
                                              {identity.creature}
                                            </span>
                                          )}
                                          {modelShort && (
                                            <span
                                              className={cn(
                                                "text-xs px-1.5 py-0.5 rounded",
                                                "bg-muted text-muted-foreground",
                                                "border border-border"
                                              )}
                                            >
                                              {modelShort}
                                            </span>
                                          )}
                                          {skillCount > 0 && (
                                            <span
                                              className={cn(
                                                "text-xs px-1.5 py-0.5 rounded",
                                                "bg-background text-accent",
                                                "border border-accent"
                                              )}
                                            >
                                              {skillCount} skill
                                              {skillCount !== 1 ? "s" : ""}
                                            </span>
                                          )}
                                          {isSelected && (
                                            <span
                                              className={cn(
                                                "text-xs px-1.5 py-0.5 rounded",
                                                "bg-success-bg text-success",
                                                "border border-success"
                                              )}
                                            >
                                              Active
                                            </span>
                                          )}
                                        </div>
                                      </div>
                                    </div>

                                    {/* Hover actions */}
                                    <div
                                      className={cn(
                                        "flex gap-1 mt-2 transition-all",
                                        isSelected
                                          ? "opacity-100"
                                          : "opacity-0 group-hover:opacity-100"
                                      )}
                                    >
                                      <Button
                                        size="sm"
                                        className="flex-1"
                                        onClick={() => handleAgentChat(agent)}
                                      >
                                        <MessageCircle className="size-3" />
                                        Chat
                                      </Button>
                                      <Button
                                        size="sm"
                                        variant="ghost"
                                        onClick={() => handleAgentEdit(agent)}
                                        title="Edit agent"
                                        aria-label="Edit agent"
                                      >
                                        <Pencil className="size-3" />
                                      </Button>
                                      <Button
                                        size="sm"
                                        variant="ghost"
                                        onClick={() => handleAgentDelete(agent)}
                                        title="Delete agent"
                                        aria-label="Delete agent"
                                      >
                                        <Trash2 className="size-3" />
                                      </Button>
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
                )}

                {/* â”â”â” Offices Section (legacy inline list) â”â”â”
                    Hidden when onSelectMainView is set — the menu button
                    above replaces it. Kept for backward compat. */}
                {!onSelectMainView && (
                <div>
                  <button
                    onClick={() => setOfficesExpanded(!officesExpanded)}
                    className={cn(
                      "w-full flex items-center gap-2 px-4 py-3",
                      "text-xs font-semibold text-muted-foreground uppercase tracking-wider",
                      "hover:bg-muted transition-colors"
                    )}
                  >
                    {officesExpanded ? (
                      <ChevronDown className="size-3.5" />
                    ) : (
                      <ChevronRight className="size-3.5" />
                    )}
                    <Building2 className="size-3.5" />
                    <span>Offices</span>
                    {offices.length > 0 && (
                      <span className="ml-auto text-xs font-mono bg-background text-accent px-1.5 py-0.5 rounded border border-accent">
                        {offices.length}
                      </span>
                    )}
                  </button>

                  <AnimatePresence>
                    {officesExpanded && (
                      <motion.div
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: "auto", opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.2 }}
                        className="overflow-hidden"
                      >
                        <div className="px-2 pb-2">
                          {/* ── Create New Office button ── */}
                          {onCreateOffice && (
                            <button
                              onClick={() => {
                                onCreateOffice();
                                setIsOpen(false);
                              }}
                              className={cn(
                                "w-full flex items-center gap-2 px-3 py-2 mb-2 rounded-lg text-xs",
                                "border border-dashed border-border",
                                "text-muted-foreground hover:text-foreground",
                                "hover:bg-muted hover:border-accent",
                                "transition-all cursor-pointer"
                              )}
                            >
                              <Plus className="size-3.5" />
                              <span>Create New Office</span>
                            </button>
                          )}

                          {offices.length === 0 ? (
                            <div className="text-center py-3 text-muted-foreground">
                              <Building2 className="size-5 mx-auto mb-1 opacity-40" />
                              <p className="text-xs">No offices yet</p>
                              {!onCreateOffice && (
                                <p className="text-xs opacity-60">Use the ðŸ¢ panel to create one</p>
                              )}
                            </div>
                          ) : (
                            <div className="space-y-1">
                              {offices.map((office: any) => {
                                const agentCount = office.agents?.length || 0;
                                const fileCount = office.drops_count || 0;
                                return (
                                  <button
                                    key={office.slug}
                                    onClick={() => router.push(`/office/${office.slug}`)}
                                    className={cn(
                                      "w-full text-left p-2.5 rounded transition-colors group",
                                      "hover:bg-muted border border-transparent",
                                      "hover:border-border"
                                    )}
                                  >
                                    <div className="flex items-center gap-2">
                                      <div className="w-7 h-7 rounded grid place-items-center bg-card border border-border text-xs font-mono font-semibold text-foreground">
                                        {officeInitials(office.name)}
                                      </div>
                                      <div className="min-w-0 flex-1">
                                        <div className="text-foreground text-sm font-medium truncate">
                                          {office.name}
                                        </div>
                                        <div className="flex items-center gap-1.5 mt-0.5">
                                          <span className="text-xs text-muted-foreground">
                                            {agentCount} {agentCount === 1 ? "agent" : "agents"}
                                          </span>
                                          {fileCount > 0 && (
                                            <span className="text-xs text-muted-foreground">
                                              · {fileCount} {fileCount === 1 ? "file" : "files"}
                                            </span>
                                          )}
                                        </div>
                                      </div>
                                    </div>
                                  </button>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </div>
                )}
              </div>

              {/* ─── Footer bar ─── */}
              <div
                className={cn(
                  "px-4 py-3 border-t border-border",
                  "flex items-center justify-between"
                )}
              >
                <span className="text-xs text-muted-foreground">
                  {agents.length} agent{agents.length !== 1 ? "s" : ""} &middot;{" "}
                  {sessions.length} session{sessions.length !== 1 ? "s" : ""}
                </span>
                {onOpenProfile && (
                  <button
                    onClick={onOpenProfile}
                    className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground transition-colors"
                    title="Edit Profile"
                  >
                    {userInitial ? (
                      <span
                        className={cn(
                          "w-5 h-5 rounded-full flex items-center justify-center",
                          "bg-primary text-primary-foreground",
                          "text-[10px] font-semibold"
                        )}
                      >
                        {userInitial}
                      </span>
                    ) : (
                      <UserCircle className="size-3.5" />
                    )}
                    Profile
                  </button>
                )}
              </div>
            </motion.div>
          </>
        )}
      </AnimatePresence>
    </>
  );
};

export default SidebarButton;
