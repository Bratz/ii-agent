"use client";

import { Terminal as XTerm } from "@xterm/xterm";
import { AnimatePresence, LayoutGroup, motion } from "framer-motion";
import {
  Code,
  Globe,
  Terminal as TerminalIcon,
  X,
  Loader2,
  Brain,
  Network,
  ChevronDown,
  ChevronUp,
  Zap,
  Bot,
  UserCircle,
  FileText,
  Building2,
  Folder,
  Settings as SettingsIcon,
} from "lucide-react";
import Image from "next/image";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";

import { useDeviceId } from "@/hooks/use-device-id";
import { brandingConfig } from "@/config/branding";
import { AgentAvatar } from "@/components/inter-agent-thread";
import { useWebSocket } from "@/hooks/use-websocket";
import { useSessionManager } from "@/hooks/use-session-manager";
import { useAppEvents } from "@/hooks/use-app-events";
import { useAppContext } from "@/context/app-context";

import SidebarButton from "@/components/sidebar-button";
import ConnectionStatus from "@/components/connection-status";
import Browser from "@/components/browser";
import CodeEditor from "@/components/code-editor";
import QuestionInput from "@/components/question-input";
import SearchBrowser from "@/components/search-browser";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Tooltip,
  TooltipTrigger,
  TooltipContent,
} from "@/components/ui/tooltip";
import ChatMessage from "@/components/chat-message";
import ImageBrowser from "@/components/image-browser";
import { Message, TAB, TOOL, AgentDefinition, CreateAgentRequest, SkillDefinition, ScheduledTaskDefinition } from "@/typings/agent";
import Markdown from "@/components/markdown";
import { AgentForm } from "@/components/agent-form";
import { useAgentApi } from "@/hooks/use-agent-api";
import { TypingMarkdown } from '@/components/typing-markdown';
import AgentDebuggerPanel from "@/components/agent-debugger-panel";
import AgentMonitoringDashboard from "@/components/agent-monitoring-dashboard";
import { DebugControls } from "@/components/debug-controls";
import { ThemeToggle } from "@/components/theme-toggle";
import { UIModeToggle } from "@/components/ui-mode-toggle";
import { ProfileModal } from "@/components/profile-modal";
import { DynamicGreeting, type AIPrompt } from "@/components/dynamic-greeting";
import { OfficePanel } from "@/components/office-panel";
import AgentLibraryView from "@/components/agent-library-view";
import OfficeListView from "@/components/office-list-view";
import SessionsListView from "@/components/sessions-list-view";
import ApprovalsView from "@/components/approvals-view";
import { FilesPanel } from "@/components/files-panel";
import SettingsDrawer from "@/components/settings-drawer";
import { getCurrentUIMode } from '@/utils/ui-mode';
import React from "react";

const Terminal = dynamic(() => import("@/components/terminal"), {
  ssr: false,
});

const A2UISurface = dynamic(() => import("@/components/a2ui-surface").then(mod => mod.A2UISurface || mod.default), {
  ssr: false,
  loading: () => <div className="flex items-center justify-center h-full text-muted-foreground">Loading form...</div>,
});

const PdfViewer = dynamic(() => import("@/components/pdf-viewer"), {
  ssr: false,
});

export default function HomeContent() {
  const xtermRef = useRef<XTerm | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const { state, dispatch } = useAppContext();
  const { handleEvent, handleClickAction } = useAppEvents({ xtermRef });
  const searchParams = useSearchParams();

  const { deviceId } = useDeviceId();

  // State for thinking messages
  const thinkingScrollRef = useRef<HTMLDivElement>(null);
  const [typingCompleted, setTypingCompleted] = useState<Set<string>>(new Set());
  const [hasNewThinking, setHasNewThinking] = useState(false);
  const [isUserScrolling, setIsUserScrolling] = useState(false);
  const scrollTimeoutRef = useRef<NodeJS.Timeout | null>(null);

 


  const [showROWBOAT, setShowROWBOAT] = useState(false);

  // Use from global state:
  const thinkingMessages = state.thinkingMessages;

  const [showThinking, setShowThinking] = useState(false);
  const [showRightPanel, setShowRightPanel] = useState(false);

  // Auto-show right panel when A2UI surface arrives (Form tab)
  const a2uiMessages = (state as any).a2uiMessages;
  useEffect(() => {
    if (a2uiMessages && a2uiMessages.length > 0) {
      setShowRightPanel(true);
    }
  }, [a2uiMessages]);

  // â”€â”€ Listen for "open-pdf" events from markdown link clicks â”€â”€
  useEffect(() => {
    const handler = (e: Event) => {
      const url = (e as CustomEvent).detail?.url;
      if (url) {
        dispatch({ type: "SET_PDF_URL", payload: url });
        dispatch({ type: "SET_ACTIVE_TAB", payload: TAB.PDF });
        setShowRightPanel(true);
      }
    };
    window.addEventListener("open-pdf", handler);
    return () => window.removeEventListener("open-pdf", handler);
  }, [dispatch]);

  // â”€â”€ OAuth re-auth notification â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
  useEffect(() => {
    const handler = (e: Event) => {
      const detail = (e as CustomEvent).detail;
      toast.error(detail?.message || "OAuth token expired. Please re-authenticate.", {
        duration: 10000,
        id: "reauth-required",
      });
    };
    window.addEventListener("reauth_required", handler);
    return () => window.removeEventListener("reauth_required", handler);
  }, []);

  // â”€â”€ Agent Edit / Create Panel state â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
  const [editingAgent, setEditingAgent] = useState<AgentDefinition | undefined>();
  const [showAgentPanel, setShowAgentPanel] = useState(false);
  const [showProfile, setShowProfile] = useState(false);
  const [showOffice, setShowOffice] = useState(false);
  // OfficePanel mode + target. "create" opens the new-office form;
  // "detail" opens a specific office's view/edit (charter / board /
  // decisions / handoffs / drops). Both close back to the main view.
  const [officePanelMode, setOfficePanelMode] = useState<"create" | "detail">("create");
  const [viewOfficeSlug, setViewOfficeSlug] = useState<string | undefined>(undefined);
  // Main content area router. "chat" is the default landing/chat view.
  // "agents" shows the Agent Library grid full-width in main; "offices"
  // shows the Office List grid; "sessions" shows the session-history list.
  // Set by sidebar menu clicks.
  const [mainView, setMainView] = useState<"chat" | "agents" | "offices" | "sessions" | "approvals">("chat");
  const [showFilesPanel, setShowFilesPanel] = useState(false);
  const [filesBadgeCount, setFilesBadgeCount] = useState(0);
  const [showSettings, setShowSettings] = useState(false);
  // AI-tailored starter prompts (populated by DynamicGreeting); falls back to
  // the hardcoded set below when empty.
  const [aiPrompts, setAiPrompts] = useState<AIPrompt[]>([]);
  const [showResetConfirm, setShowResetConfirm] = useState(false);
  const [connectedAgent, setConnectedAgent] = useState<AgentDefinition | null>(null);
  const { getAgent, updateAgent, createAgent, createSkill, updateSkill } = useAgentApi();

  const handleSidebarEditAgent = async (agentId: string) => {
    try {
      const agent = await getAgent(agentId);
      setEditingAgent(agent);
      setShowAgentPanel(true);
    } catch (err) {
      console.error("Failed to load agent for editing:", err);
      toast.error("Failed to load agent details");
    }
  };

  const handleSidebarCreateAgent = () => {
    setEditingAgent(undefined); // no agent = create mode
    setShowAgentPanel(true);
  };

  // Track the connected agent ID to prevent URL mount from overwriting skills
  const activeAgentIdRef = useRef<string | null>(null);

  const handleSidebarChatWithAgent = async (agentId: string) => {
    try {
      activeAgentIdRef.current = agentId; // Mark this as the active agent
      const agent = await getAgent(agentId);
      setConnectedAgent(agent);
      dispatch({ type: "SET_SELECTED_AGENT_ID", payload: agentId });
      // Clear old skills immediately so stale data doesn't show
      dispatch({ type: "SET_SKILLS", payload: [] });
      // Update URL without full page reload
      window.history.pushState({}, "", `/?agent_id=${agentId}`);
      toast.success(`Connected to ${agent.identity?.name || agent.name}`);
      // Pre-fetch skills for /slash commands (don't wait for agent_initialized)
      const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";
      fetch(`${apiUrl}/api/agents/${agentId}/skills?enabled_only=true`)
        .then(r => r.json())
        .then(resp => {
          // Only apply if this is still the active agent (prevent race with URL mount)
          if (activeAgentIdRef.current === agentId) {
            const skills = resp.skills || [];
            console.log("[skills] Loaded", skills.length, "skills for agent", agentId, agent.name);
            dispatch({ type: "SET_SKILLS", payload: skills });
          }
        })
        .catch(err => console.warn("[skills] Pre-fetch failed:", err));
    } catch (err) {
      console.error("Failed to connect to agent:", err);
      toast.error("Failed to connect to agent");
    }
  };

  // Read agent_id from URL on mount and load agent config
  useEffect(() => {
    const agentIdParam = searchParams.get("agent_id");
    if (agentIdParam && !connectedAgent) {
      getAgent(agentIdParam)
        .then((agent) => {
          setConnectedAgent(agent);
          dispatch({ type: "SET_SELECTED_AGENT_ID", payload: agentIdParam });
          // Pre-fetch skills for /slash commands (only if no manual Chat click overrode)
          if (!activeAgentIdRef.current) {
            activeAgentIdRef.current = agentIdParam;
            const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";
            fetch(`${apiUrl}/api/agents/${agentIdParam}/skills?enabled_only=true`)
              .then(r => r.json())
              .then(resp => {
                if (activeAgentIdRef.current === agentIdParam) {
                  const skills = resp.skills || [];
                  console.log("[skills] Pre-loaded", skills.length, "skills (URL mount)", agentIdParam);
                  dispatch({ type: "SET_SKILLS", payload: skills });
                }
              })
              .catch(() => {});
          }
        })
        .catch((err) => {
          console.error("Failed to load agent from URL:", err);
        });
    }
  }, [searchParams]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleAgentFormSubmit = async (
    data: CreateAgentRequest,
    skills: SkillDefinition[],
    _scheduledTasks: ScheduledTaskDefinition[]
  ) => {
    if (editingAgent) {
      // Edit mode — update agent AND skills
      // Strip skills from agent payload; skills are saved individually below
      const { skills: _skipSkills, ...agentOnlyFields } = data as any;
      await updateAgent(editingAgent.id, agentOnlyFields);
      // Also update skills that have an id (existing skills)
      for (const skill of skills) {
        if (skill.id) {
          await updateSkill(editingAgent.id, skill.id, {
            name: skill.name,
            description: skill.description,
            skill_text: skill.skill_text,
          });
        } else if (skill.name && skill.skill_text) {
          // New skill added in edit mode
          await createSkill(editingAgent.id, {
            name: skill.name,
            description: skill.description || "",
            skill_text: skill.skill_text,
          });
        }
      }
      toast.success("Agent and skills updated successfully");
    } else {
      // Create mode
      const agent = await createAgent(data);
      for (const skill of skills) {
        await createSkill(agent.id, {
          name: skill.name,
          description: skill.description,
          skill_text: skill.skill_text,
        });
      }
      toast.success("Agent created successfully");
    }
    setShowAgentPanel(false);
    setEditingAgent(undefined);
  };

  const handleAgentFormCancel = () => {
    setShowAgentPanel(false);
    setEditingAgent(undefined);
  };

  // Use the Session Manager hook
  const { sessionId, isLoadingSession, isReplayMode, setSessionId } =
    useSessionManager({
      searchParams,
      handleEvent,
    });

  // Use the WebSocket hook with custom handler
  const { socket, sendMessage } = useWebSocket(
    deviceId,
    isReplayMode,
    handleEvent
  );

  // Lightweight badge: count workspace files for the active session.
  // Refreshes on session change, on file_generated events, and (cheaply)
  // every 15s so the badge reflects new artifacts without opening the panel.
  useEffect(() => {
    if (!sessionId || !deviceId) {
      setFilesBadgeCount(0);
      return;
    }
    const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";
    let cancelled = false;
    const fetchCount = () => {
      fetch(
        `${apiUrl}/api/sessions/${encodeURIComponent(sessionId)}/files?owner_id=${encodeURIComponent(deviceId)}`
      )
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (!cancelled && data && Array.isArray(data.files)) {
            setFilesBadgeCount(data.files.length);
          }
        })
        .catch(() => { /* ignore */ });
    };
    fetchCount();
    const onFileGenerated = () => fetchCount();
    window.addEventListener("file_generated", onFileGenerated);
    const poll = window.setInterval(fetchCount, 15000);
    return () => {
      cancelled = true;
      window.removeEventListener("file_generated", onFileGenerated);
      window.clearInterval(poll);
    };
  }, [sessionId, deviceId]);

  const handleEnhancePrompt = () => {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      toast.error("WebSocket connection is not open. Please try again.");
      return;
    }
    dispatch({ type: "SET_GENERATING_PROMPT", payload: true });
    sendMessage({
      type: "enhance_prompt",
      content: {
        model_name: state.selectedModel,
        text: state.currentQuestion,
        files: state.uploadedFiles?.map((file) => `.${file}`),
        tool_args: {
          thinking_tokens: 0,
        },
      },
    });
  };

  const handleQuestionSubmit = async (newQuestion: string) => {
    if (!newQuestion.trim() || state.isLoading) return;

    if (!socket || socket.readyState !== WebSocket.OPEN) {
      toast.error("WebSocket connection is not open. Please try again.");
      dispatch({ type: "SET_LOADING", payload: false });
      return;
    }

    // Clear thinking messages for new query
    dispatch({ type: "CLEAR_THINKING_MESSAGES" });
    setTypingCompleted(new Set());
    setHasNewThinking(false);
    setIsUserScrolling(false);

    // Ensure thinking box is visible for new query
    setShowThinking(true);
    dispatch({ type: "SET_LOADING", payload: true });
    dispatch({ type: "SET_CURRENT_QUESTION", payload: "" });
    dispatch({ type: "SET_COMPLETED", payload: false });
    dispatch({ type: "SET_STOPPED", payload: false });

    if (!sessionId) {
      // Path-separator-agnostic — workspaceInfo may use \ on Windows
      const id = `${state.workspaceInfo}`.split(/[\\/]/).pop();
      if (id) {
        setSessionId(id);
      }
    }

    const newUserMessage: Message = {
      id: Date.now().toString(),
      role: "user",
      content: newQuestion,
      timestamp: Date.now(),
    };

    dispatch({
      type: "ADD_MESSAGE",
      payload: newUserMessage,
    });
    
    // send init agent event when first query
    if (!sessionId) {
      interface InitAgentContent {
        model_name: string | undefined;
        tool_args: typeof state.toolSettings;
        enable_mcp?: boolean;
        mcp_config?: {
          base_url: string;
          sse_endpoint: string;
          api_key: string;
        };
        use_routing?: boolean;
        simple_model?: string;
        complex_model?: string;
        complexity_threshold?: number;
        [key: string]: unknown; // Add index signature to match WebSocketMessageContent
      }

    const initContent: InitAgentContent = {
      model_name: state.selectedModel,
      tool_args: {
        ...state.toolSettings,
        // Ensure routing settings are included
        use_routing: state.toolSettings.use_routing || false,
        simple_model: state.toolSettings.simple_model,
        complex_model: state.toolSettings.complex_model,
        complexity_threshold: state.toolSettings.complexity_threshold || 0.5,
        // ui_mode: getCurrentUIMode(false),
      },
      // Pass routing settings at the top level too for the LLM client
      use_routing: state.toolSettings.use_routing || false,
      simple_model: state.toolSettings.simple_model,
      complex_model: state.toolSettings.complex_model,
      complexity_threshold: state.toolSettings.complexity_threshold || 0.5,
    };

      // If banking mode is enabled, also enable MCP
      if (state.toolSettings.banking_mode) {
        initContent.enable_mcp = true;
        initContent.mcp_config = {
          base_url: process.env.NEXT_PUBLIC_MCP_BASE_URL || "http://localhost:8082",
          sse_endpoint: process.env.NEXT_PUBLIC_MCP_SSE_ENDPOINT || "http://localhost:8084/mcp",
          api_key: process.env.NEXT_PUBLIC_MCP_API_KEY || "test-api-key-123"
        };
      }

      // If connected to a specific agent, pass its config
      if (connectedAgent) {
        initContent.agent_id = connectedAgent.id;
        initContent.agent_name = connectedAgent.identity?.name || connectedAgent.name;
        initContent.system_prompt = connectedAgent.system_prompt;
        initContent.tool_config = connectedAgent.tool_config;
        // Override model if agent has one configured
        if (connectedAgent.model) {
          initContent.model_name = connectedAgent.model;
        }
      }

      sendMessage({
        type: "init_agent",
        content: initContent,
      });
    }

    // Send the query using the existing socket connection
    sendMessage({
      type: "query",
      content: {
        text: newQuestion,
        resume: state.messages.length > 0,
        files: state.uploadedFiles?.map((file) => `.${file}`),
      },
    });
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleQuestionSubmit((e.target as HTMLTextAreaElement).value);
    }
  };

  const handleResetChat = () => {
    window.location.href = "/";
  };

  const handleOpenVSCode = () => {
    let url = process.env.NEXT_PUBLIC_VSCODE_URL || "http://127.0.0.1:8080";
    url += `/?folder=${state.workspaceInfo}`;
    window.open(url, "_blank");
  };

  const parseJson = (jsonString: string) => {
    try {
      return JSON.parse(jsonString);
    } catch {
      return null;
    }
  };

  const handleEditMessage = (newQuestion: string) => {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      toast.error("WebSocket connection is not open. Please try again.");
      dispatch({ type: "SET_LOADING", payload: false });
      return;
    }

    socket.send(
      JSON.stringify({
        type: "edit_query",
        content: {
          text: newQuestion,
          files: state.uploadedFiles?.map((file) => `.${file}`),
        },
      })
    );

    // Update the edited message and remove all subsequent messages
    const editIndex = state.messages.findIndex(
      (m) => m.id === state.editingMessage?.id
    );

    if (editIndex >= 0) {
      const updatedMessages = [...state.messages.slice(0, editIndex + 1)];
      updatedMessages[editIndex] = {
        ...updatedMessages[editIndex],
        content: newQuestion,
      };

      dispatch({
        type: "SET_MESSAGES",
        payload: updatedMessages,
      });
    }

    dispatch({ type: "SET_COMPLETED", payload: false });
    dispatch({ type: "SET_STOPPED", payload: false });
    dispatch({ type: "SET_LOADING", payload: true });
    dispatch({ type: "SET_EDITING_MESSAGE", payload: undefined });
  };

  const getRemoteURL = (path: string | undefined) => {
    if (!path || !state.workspaceInfo) return "";
    // Path-separator-agnostic — workspaceInfo may use \ on Windows
    const workspaceId = state.workspaceInfo.split(/[\\/]/).pop();
    return `${process.env.NEXT_PUBLIC_API_URL}/workspace/${workspaceId}/${path}`;
  };

  const isInChatView = useMemo(
    () => !!sessionId && !isLoadingSession,
    [isLoadingSession, sessionId]
  );

  const handleShare = () => {
    if (!sessionId) return;
    const url = `${window.location.origin}/?id=${sessionId}`;
    navigator.clipboard.writeText(url);
    toast.success("Copied to clipboard");
  };

  const handleCancelQuery = () => {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      toast.error("WebSocket connection is not open.");
      return;
    }

    // Send cancel message to the server
    sendMessage({
      type: "cancel",
      content: {}
    });
    dispatch({ type: "SET_LOADING", payload: false });
    dispatch({ type: "SET_STOPPED", payload: true });
  };

  const isBrowserTool = useMemo(
    () =>
      [
        TOOL.BROWSER_VIEW,
        TOOL.BROWSER_CLICK,
        TOOL.BROWSER_ENTER_TEXT,
        TOOL.BROWSER_PRESS_KEY,
        TOOL.BROWSER_GET_SELECT_OPTIONS,
        TOOL.BROWSER_SELECT_DROPDOWN_OPTION,
        TOOL.BROWSER_SWITCH_TAB,
        TOOL.BROWSER_OPEN_NEW_TAB,
        TOOL.BROWSER_WAIT,
        TOOL.BROWSER_SCROLL_DOWN,
        TOOL.BROWSER_SCROLL_UP,
        TOOL.BROWSER_NAVIGATION,
        TOOL.BROWSER_RESTART,
      ].includes(state.currentActionData?.type as TOOL),
    [state.currentActionData]
  );

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [state.messages?.length]);

  // Enhanced auto-scroll with user scroll detection
  useEffect(() => {
    if (thinkingScrollRef.current && showThinking && !isUserScrolling) {
      const element = thinkingScrollRef.current;
      // Smooth scroll to bottom
      element.scrollTo({
        top: element.scrollHeight,
        behavior: 'smooth'
      });
    }
  }, [thinkingMessages.length, showThinking, isUserScrolling, typingCompleted.size]);

  // Add scroll event handler to detect user scrolling
  useEffect(() => {
    const handleScroll = () => {
      if (!thinkingScrollRef.current) return;
      
      const element = thinkingScrollRef.current;
      const isAtBottom = element.scrollHeight - element.scrollTop - element.clientHeight < 10;
      
      // User is scrolling up
      if (!isAtBottom) {
        setIsUserScrolling(true);
        
        // Clear existing timeout
        if (scrollTimeoutRef.current) {
          clearTimeout(scrollTimeoutRef.current);
        }
        
        // Reset after 3 seconds of no scrolling
        scrollTimeoutRef.current = setTimeout(() => {
          setIsUserScrolling(false);
        }, 3000);
      } else {
        setIsUserScrolling(false);
      }
    };
    
    const element = thinkingScrollRef.current;
    if (element) {
      element.addEventListener('scroll', handleScroll);
      return () => element.removeEventListener('scroll', handleScroll);
    }
  }, [showThinking]);

  // Clear typing completed state when messages are cleared
  useEffect(() => {
    if (thinkingMessages.length === 0) {
      setTypingCompleted(new Set());
    }
  }, [thinkingMessages.length]);

  // New thinking indicator
  useEffect(() => {
    if (thinkingMessages.length > 0 && !showThinking) {
      setHasNewThinking(true);
    }
  }, [thinkingMessages.length, showThinking]);

  return (
    <div className="flex flex-col min-h-screen bg-background dark:bg-transparent">
      {/* Fixed Header for Chat View */}
      {isInChatView && (
        <motion.header
          className="fixed top-0 left-0 right-0 h-16 bg-background border-b border-border z-40"
        >
          <div className="h-full px-4 flex items-center justify-between">
            {/* Left section with proper spacing */}
            <div className="flex items-center gap-3 flex-1">
              {/* Spacer for sidebar button */}
              <div className="w-16" />
              
              {/* Logo and title */}
              <motion.div 
                className="flex items-center gap-2"
                initial={{ opacity: 0, x: -20 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ delay: 0.1 }}
              >
                <h1 className="font-semibold text-base tracking-tight">
                  {brandingConfig.appName}
                </h1>
              </motion.div>
            </div>
            
            {/* Center section - Agent indicator or Routing indicator */}
            {connectedAgent && (
              <motion.div
                initial={{ opacity: 0, scale: 0.9 }}
                animate={{ opacity: 1, scale: 1 }}
                className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-muted border border-border text-xs"
              >
                <AgentAvatar name={connectedAgent.identity?.name || connectedAgent.name} emoji={connectedAgent.identity?.emoji} size="sm" />
                <span className="font-medium text-foreground">
                  {connectedAgent.identity?.name || connectedAgent.name}
                </span>
                <span className="w-1.5 h-1.5 rounded-full bg-success animate-pulse" />
              </motion.div>
            )}
            {state.toolSettings.use_routing && (
              <motion.div
                initial={{ opacity: 0, scale: 0.9 }}
                animate={{ opacity: 1, scale: 1 }}
                className="flex items-center gap-2 px-3 py-1 rounded-full bg-muted/50 text-xs"
              >
                <div className="flex items-center gap-1">
                  <Zap className="size-3 text-warn" />
                  <span>{state.toolSettings.simple_model?.split('/').pop()}</span>
                </div>
                <span className="text-muted-foreground">â†”</span>
                <div className="flex items-center gap-1">
                  <Brain className="size-3 text-primary" />
                  <span>{state.toolSettings.complex_model?.split('/').pop()}</span>
                </div>
              </motion.div>
            )}
            
            {/* Right section */}
            <motion.div 
              className="flex items-center gap-2"
              initial={{ opacity: 0, x: 20 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ delay: 0.2 }}
            >
              {/* Multi-Agent Workflow button hidden — replaced by Office Chat */}
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    className="h-9"
                    variant="outline"
                    onClick={() => setShowResetConfirm(true)}
                  >
                    <X className="size-4" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent>End Session</TooltipContent>
              </Tooltip>
              <div className="ml-2 h-6 w-px bg-border" />
              <UIModeToggle isCopilot={false} compact={true} />
              <div className="ml-2 h-6 w-px bg-border" />
              {/* Top-bar Offices icon REMOVED — entry point is the sidebar
                  menu (LHS) which routes to the full-page Office List view.
                  Kept the divider above for visual rhyme with neighbours. */}
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => setShowFilesPanel(true)}
                    className="h-9 w-9 relative"
                  >
                    <Folder className="size-4" />
                    {filesBadgeCount > 0 && (
                      <span className="absolute -top-0.5 -right-0.5 min-w-4 h-4 px-1 rounded-full bg-primary text-primary-foreground text-[10px] font-semibold flex items-center justify-center leading-none">
                        {filesBadgeCount > 99 ? "99+" : filesBadgeCount}
                      </span>
                    )}
                  </Button>
                </TooltipTrigger>
                <TooltipContent>Workspace Files</TooltipContent>
              </Tooltip>
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => setShowSettings(true)}
                    className="h-9 w-9"
                  >
                    <SettingsIcon className="size-4" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent>Settings</TooltipContent>
              </Tooltip>
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => setShowProfile(true)}
                    className="h-9 w-9"
                  >
                    <UserCircle className="size-4" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent>Profile</TooltipContent>
              </Tooltip>
              <ThemeToggle />
            </motion.div>
          </div>
        </motion.header>
      )}

      {/* Fixed Controls Layer */}
      <div className="fixed top-0 left-0 right-0 z-50 pointer-events-none">
        <div className="flex items-start justify-between p-4">
          {/* Left side controls */}
          <div className="flex flex-col gap-2 pointer-events-auto">
            <SidebarButton
              onEditAgent={handleSidebarEditAgent}
              onChatWithAgent={handleSidebarChatWithAgent}
              onCreateAgent={handleSidebarCreateAgent}
              onCreateOffice={() => {
                setOfficePanelMode("create");
                setViewOfficeSlug(undefined);
                setShowOffice(true);
              }}
              onOpenProfile={() => setShowProfile(true)}
              onSelectMainView={setMainView}
              activeMainView={mainView}
            />
            {isInChatView && (
              <motion.div
                initial={{ opacity: 0, x: -20 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ delay: 0.3 }}
              >
                <DebugControls />
              </motion.div>
            )}
          </div>

          {/* Right side controls */}
          <motion.div 
            className="pointer-events-auto flex items-center gap-2"
            initial={{ opacity: 0, x: 20 }}
            animate={{ opacity: 1, x: 0 }}
          >
            {!isInChatView && (
              <>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => setMainView("offices")}
                      className="h-9 w-9"
                    >
                      <Building2 className="size-4" />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>Offices</TooltipContent>
                </Tooltip>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => setShowFilesPanel(true)}
                      className="h-9 w-9 relative"
                    >
                      <Folder className="size-4" />
                      {filesBadgeCount > 0 && (
                        <span className="absolute -top-0.5 -right-0.5 min-w-4 h-4 px-1 rounded-full bg-primary text-primary-foreground text-[10px] font-semibold flex items-center justify-center leading-none">
                          {filesBadgeCount > 99 ? "99+" : filesBadgeCount}
                        </span>
                      )}
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>Workspace Files</TooltipContent>
                </Tooltip>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => setShowSettings(true)}
                      className="h-9 w-9"
                    >
                      <SettingsIcon className="size-4" />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>Settings</TooltipContent>
                </Tooltip>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => setShowProfile(true)}
                      className="h-9 w-9"
                    >
                      <UserCircle className="size-4" />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>Profile</TooltipContent>
                </Tooltip>
                <UIModeToggle isCopilot={false} compact={true} />
                <div className="ml-2 h-6 w-px bg-border" />
              </>
            )}
            <ThemeToggle />
          </motion.div>
        </div>
      </div>

      {/* Floating thinking box removed (Phase 3 §3.4). Thinking is now
          rendered inline via InlineThinkingBlock in chat-message.tsx.
          The debugger panel below remains as the devtools surface. */}

      {/* Debug Panel */}
      {state.debuggerEnabled && isInChatView && (
        <AgentDebuggerPanel 
          agentEvents={state.debugEvents}
          thinkingMessages={state.thinkingMessages}
          toolCalls={state.debugEvents.filter(e => e.type === 'tool_call')}
        />
      )}
      
      {/* Monitoring Dashboard Modal */}
      <AnimatePresence>
        {state.monitoringEnabled && isInChatView && (
          <AgentMonitoringDashboard 
            sessionId={sessionId}
            agentData={{
              metrics: state.agentMetrics,
              events: state.debugEvents,
              thinkingMessages: state.thinkingMessages
            }}
            onClose={() => dispatch({ type: "TOGGLE_MONITORING", payload: false })}
          />
        )}
      </AnimatePresence>

      {/* Main Content Area */}
      <main className={`flex-1 flex flex-col items-center justify-center min-h-screen ${isInChatView ? 'pt-16' : ''}`}>
        {/* Loading State */}
        {isLoadingSession ? (
          <motion.div 
            initial={{ opacity: 0, scale: 0.9 }}
            animate={{ opacity: 1, scale: 1 }}
            className="flex flex-col items-center justify-center p-8"
          >
            <div className="relative">
              <Loader2 className="size-12 text-foreground animate-spin" />
              <motion.div
                className="absolute inset-0 h-12 w-12 rounded-full border-2 border-primary"
                animate={{ scale: [1, 1.2, 1], opacity: [0.5, 0, 0.5] }}
                transition={{ duration: 2, repeat: Infinity }}
              />
            </div>
            <p className="text-foreground text-lg mt-4">Loading session history...</p>
          </motion.div>
        ) : mainView === "agents" && !isInChatView ? (
          /* â”€â”€ Agent Library main view â”€â”€ */
          <AgentLibraryView
            onChat={handleSidebarChatWithAgent}
            onEdit={handleSidebarEditAgent}
            onCreate={handleSidebarCreateAgent}
            onBack={() => setMainView("chat")}
          />
        ) : mainView === "offices" && !isInChatView ? (
          /* â”€â”€ Office List main view â”€â”€ */
          <OfficeListView
            onCreate={() => {
              setOfficePanelMode("create");
              setViewOfficeSlug(undefined);
              setShowOffice(true);
            }}
            onView={(slug) => {
              setOfficePanelMode("detail");
              setViewOfficeSlug(slug);
              setShowOffice(true);
            }}
            onBack={() => setMainView("chat")}
          />
        ) : mainView === "sessions" && !isInChatView ? (
          /* â”€â”€ Sessions main view â”€â”€ */
          <SessionsListView
            onBack={() => setMainView("chat")}
          />
        ) : mainView === "approvals" && !isInChatView ? (
          /* â”€â”€ Approvals main view (cross-office, agent-wise rollup) â”€â”€ */
          <ApprovalsView
            onBack={() => setMainView("chat")}
          />
        ) : (
          <LayoutGroup>
            <AnimatePresence mode="wait">
              {!isInChatView ? (
                /* Landing Page View */
                <motion.div
                  key="landing"
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  className="flex flex-col items-center justify-center w-full max-w-4xl px-4 mx-auto relative"
                >
                  <motion.h1
                    className="text-2xl sm:text-3xl font-semibold tracking-tight text-center mb-8"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    transition={{ delay: 0.2 }}
                  >
                    {brandingConfig.appName}
                  </motion.h1>

                  {/* Connected-agent indicator now lives as a slim chip
                      docked right above the input (see below), not as a hero
                      card. Greeting + prompt cards get all the vertical
                      breathing room. */}

                  {state.messages.length === 0 && !isInChatView && (
                    <motion.div
                      initial={{ opacity: 0, y: 20 }}
                      animate={{ opacity: 1, y: 0 }}
                      className="flex flex-col items-center justify-center flex-1 px-4 pb-8"
                    >
                      <DynamicGreeting
                        agentId={connectedAgent?.id || ""}
                        onPromptsReady={setAiPrompts}
                      />
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 max-w-2xl w-full">
                        {aiPrompts.length >= 4 ? (
                          aiPrompts.slice(0, 4).map((item) => (
                            <button
                              key={item.title}
                              onClick={() => {
                                dispatch({ type: "SET_CURRENT_QUESTION", payload: item.prompt });
                              }}
                              className="text-left p-4 surface-1 hover:bg-muted/50 transition-all group"
                            >
                              <p className="text-sm font-medium text-foreground group-hover:text-primary transition-colors">{item.title}</p>
                              <p className="text-xs text-muted-foreground mt-1 line-clamp-2">{item.prompt}</p>
                            </button>
                          ))
                        ) : (
                          // Skeleton: 4 shimmering placeholders while /api/greeting
                          // is in flight. No more wrong-domain hardcoded prompts —
                          // if the API fails, we just show nothing here (the
                          // input box is still fully usable).
                          Array.from({ length: 4 }).map((_, i) => (
                            <div
                              key={i}
                              className="p-4 surface-1 animate-pulse"
                              aria-hidden
                            >
                              <div className="h-3.5 w-2/5 bg-muted/60 rounded mb-2" />
                              <div className="h-3 w-full bg-muted/40 rounded mb-1.5" />
                              <div className="h-3 w-4/5 bg-muted/40 rounded" />
                            </div>
                          ))
                        )}
                      </div>
                    </motion.div>
                  )}

                  <motion.div
                    initial={{ y: 20, opacity: 0 }}
                    animate={{ y: 0, opacity: 1 }}
                    transition={{ delay: 0.3 }}
                    className="w-full flex flex-col items-center"
                  >
                    {/* Slim "Connected to {agent}" chip docked just above the
                        input. Replaces the old hero card. ~24px tall, no card
                        chrome, X reveals on hover. Tooltip on the green dot
                        explains "Connected". */}
                    {connectedAgent && (
                      <motion.div
                        initial={{ opacity: 0, y: 4 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{ duration: 0.25 }}
                        className="group flex items-center gap-2 max-w-2xl w-full px-2 mb-1.5 text-xs"
                      >
                        <span className="flex items-center gap-1.5 text-muted-foreground">
                          <span
                            className="w-1.5 h-1.5 rounded-full bg-success animate-pulse"
                            title="Connected"
                          />
                          <span className="text-muted-foreground/70">Chatting with</span>
                        </span>
                        {connectedAgent.identity?.avatar ? (
                          <img
                            src={connectedAgent.identity.avatar}
                            alt={connectedAgent.identity?.name || connectedAgent.name}
                            className="w-4 h-4 rounded-full object-cover"
                          />
                        ) : connectedAgent.identity?.emoji ? (
                          <span className="text-sm leading-none">
                            {connectedAgent.identity.emoji}
                          </span>
                        ) : null}
                        <span className="font-medium text-foreground/90 truncate">
                          {connectedAgent.identity?.name || connectedAgent.name}
                        </span>
                        <button
                          onClick={() => {
                            setConnectedAgent(null);
                            dispatch({ type: "SET_SELECTED_AGENT_ID", payload: null });
                            window.history.pushState({}, "", "/");
                          }}
                          className="ml-auto opacity-0 group-hover:opacity-100 transition-opacity p-0.5 rounded hover:bg-muted/60 text-muted-foreground hover:text-foreground cursor-pointer"
                          title="Disconnect"
                          aria-label="Disconnect agent"
                        >
                          <X className="size-3" />
                        </button>
                      </motion.div>
                    )}
                    <QuestionInput
                      placeholder={
                        connectedAgent
                          ? `Ask ${connectedAgent.identity?.name || connectedAgent.name} a question...`
                          : `Give ${brandingConfig.appName} a task to work on...`
                      }
                      value={state.currentQuestion}
                      setValue={(value) =>
                        dispatch({ type: "SET_CURRENT_QUESTION", payload: value })
                      }
                      handleKeyDown={handleKeyDown}
                      handleSubmit={handleQuestionSubmit}
                      isDisabled={!socket || socket.readyState !== WebSocket.OPEN}
                      handleEnhancePrompt={handleEnhancePrompt}
                      socket={socket}
                    />
                  </motion.div>
                  
                  <motion.div
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    transition={{ delay: 0.5 }}
                    className="mt-8"
                  >
                    <ConnectionStatus />
                  </motion.div>
                </motion.div>
              ) : (
                /* Chat View */
                <motion.div
                  key="chat"
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  className={`w-full grid ${showRightPanel ? 'grid-cols-10' : 'grid-cols-1'} gap-4 p-4 max-w-[1920px] mx-auto`}
                >
                  {/* Chat Column */}
                  <div className={showRightPanel ? 'col-span-4' : 'col-span-1 max-w-4xl mx-auto w-full'}>
                    <ChatMessage
                      handleClickAction={handleClickAction}
                      isReplayMode={isReplayMode}
                      messagesEndRef={messagesEndRef}
                      setCurrentQuestion={(value) =>
                        dispatch({ type: "SET_CURRENT_QUESTION", payload: value })
                      }
                      handleKeyDown={handleKeyDown}
                      handleQuestionSubmit={handleQuestionSubmit}
                      handleEnhancePrompt={handleEnhancePrompt}
                      handleCancel={handleCancelQuery}
                      handleEditMessage={handleEditMessage}
                      socket={socket}
                    />
                  </div>

                  {/* Toggle button for right panel */}
                  <motion.div
                    initial={{ opacity: 0, scale: 0 }}
                    animate={{ opacity: 1, scale: 1 }}
                    transition={{ delay: 0.5 }}
                    className="fixed bottom-20 right-4 z-30"
                  >
                    <Button
                      variant="outline"
                      size="icon"
                      onClick={() => setShowRightPanel(!showRightPanel)}
                      className="shadow-lg hover:shadow-xl transition-all group"
                      title={showRightPanel ? "Hide panels" : "Show panels"}
                    >
                      <motion.div
                        animate={{ rotate: showRightPanel ? 180 : 0 }}
                        transition={{ duration: 0.3 }}
                      >
                        <ChevronUp className="size-4 group-hover:text-primary transition-colors" />
                      </motion.div>
                    </Button>
                  </motion.div>

                  {/* Right Panel */}
                  <AnimatePresence>
                    {showRightPanel && (
                      <motion.div 
                        initial={{ opacity: 0, x: 20 }}
                        animate={{ opacity: 1, x: 0 }}
                        exit={{ opacity: 0, x: 20 }}
                        className="col-span-6"
                      >
                        <div className="bg-card border border-border rounded-lg overflow-hidden h-full flex flex-col">
                          {/* Tab Header */}
                          <div className="p-4 border-b border-border bg-muted/30">
                            <div className="flex items-center justify-between">
                              <div className="flex gap-2">
                                {[
                                  { tab: TAB.BROWSER, icon: Globe, label: "Browser" },
                                  { tab: TAB.CODE, icon: Code, label: "Code" },
                                  { tab: TAB.TERMINAL, icon: TerminalIcon, label: "Terminal" },
                                  { tab: TAB.FORM, icon: FileText, label: "Form" },
                                  { tab: TAB.PDF, icon: FileText, label: "PDF" }
                                ].map(({ tab, icon: Icon, label }) => (
                                  <Button
                                    key={tab}
                                    size="sm"
                                    variant={state.activeTab === tab ? "default" : "outline"}
                                    onClick={() =>
                                      dispatch({
                                        type: "SET_ACTIVE_TAB",
                                        payload: tab,
                                      })
                                    }
                                  >
                                    <Icon className="size-4" />
                                    <span className="ml-2">{label}</span>
                                  </Button>
                                ))}
                              </div>
                              
                              <Button
                                variant="outline"
                                onClick={handleOpenVSCode}
                                className="hover:bg-muted transition-colors"
                              >
                                <Image
                                  src="/vscode.png"
                                  alt="VS Code"
                                  width={20}
                                  height={20}
                                  style={{ width: '20px', height: 'auto' }}
                                />
                                <span className="ml-2 hidden lg:inline">Open with VS Code</span>
                              </Button>
                            </div>
                          </div>

                          {/* Tab Content */}
                          <div className="flex-1 overflow-hidden">
                            <AnimatePresence mode="wait">
                              {state.activeTab === TAB.BROWSER && (
                                <motion.div
                                  key="browser"
                                  initial={{ opacity: 0 }}
                                  animate={{ opacity: 1 }}
                                  exit={{ opacity: 0 }}
                                  className="h-full"
                                >
                                  {state.currentActionData?.type === TOOL.WEB_SEARCH ? (
                                    <SearchBrowser
                                      keyword={state.currentActionData?.data.tool_input?.query}
                                      search_results={
                                        state.currentActionData?.data?.result
                                          ? parseJson(state.currentActionData?.data?.result as string)
                                          : undefined
                                      }
                                    />
                                  ) : (state.currentActionData?.type === TOOL.IMAGE_GENERATE ||
                                      state.currentActionData?.type === TOOL.IMAGE_SEARCH) ? (
                                    <ImageBrowser
                                      url={
                                        state.currentActionData?.data.tool_input?.output_filename ||
                                        state.currentActionData?.data.tool_input?.query
                                      }
                                      images={
                                        state.currentActionData?.type === TOOL.IMAGE_SEARCH
                                          ? parseJson(state.currentActionData?.data?.result as string)
                                              ?.map((item: { image_url: string }) => item?.image_url)
                                          : [getRemoteURL(state.currentActionData?.data.tool_input?.output_filename)]
                                      }
                                    />
                                  ) : (
                                    <Browser
                                      url={state.currentActionData?.data?.tool_input?.url || state.browserUrl}
                                      screenshot={
                                        isBrowserTool
                                          ? (state.currentActionData?.data.result as string)
                                          : undefined
                                      }
                                      raw={
                                        state.currentActionData?.type === TOOL.VISIT
                                          ? (state.currentActionData?.data?.result as string)
                                          : undefined
                                      }
                                    />
                                  )}
                                </motion.div>
                              )}
                              
                              {state.activeTab === TAB.CODE && (
                                <motion.div
                                  key="code"
                                  initial={{ opacity: 0 }}
                                  animate={{ opacity: 1 }}
                                  exit={{ opacity: 0 }}
                                  className="h-full"
                                >
                                  <CodeEditor
                                    currentActionData={state.currentActionData}
                                    activeTab={state.activeTab}
                                    workspaceInfo={state.workspaceInfo}
                                    activeFile={state.activeFileCodeEditor}
                                    setActiveFile={(file) =>
                                      dispatch({
                                        type: "SET_ACTIVE_FILE",
                                        payload: file,
                                      })
                                    }
                                    filesContent={state.filesContent}
                                    isReplayMode={isReplayMode}
                                  />
                                </motion.div>
                              )}
                              
                              {state.activeTab === TAB.TERMINAL && (
                                <motion.div
                                  key="terminal"
                                  initial={{ opacity: 0 }}
                                  animate={{ opacity: 1 }}
                                  exit={{ opacity: 0 }}
                                  className="h-full"
                                >
                                  <Terminal ref={xtermRef} />
                                </motion.div>
                              )}

                              {state.activeTab === TAB.FORM && (
                                <motion.div
                                  key="form"
                                  initial={{ opacity: 0 }}
                                  animate={{ opacity: 1 }}
                                  exit={{ opacity: 0 }}
                                  className="h-full"
                                >
                                  <A2UISurface
                                    onAction={(action) => {
                                      // Send form action to server via WebSocket
                                      sendMessage({
                                        type: "a2ui_action",
                                        content: {
                                          action_name: action.action_name,
                                          surface_id: action.surface_id,
                                          source_component_id: action.source_component_id,
                                          timestamp: action.timestamp,
                                          context: action.context,
                                        },
                                      });
                                    }}
                                    onClear={() => {
                                      dispatch({ type: "CLEAR_A2UI_MESSAGES" });
                                    }}
                                  />
                                </motion.div>
                              )}

                              {state.activeTab === TAB.PDF && (
                                <motion.div
                                  key="pdf"
                                  initial={{ opacity: 0 }}
                                  animate={{ opacity: 1 }}
                                  exit={{ opacity: 0 }}
                                  className="h-full"
                                >
                                  <PdfViewer url={state.pdfUrl} />
                                </motion.div>
                              )}
                            </AnimatePresence>
                          </div>
                        </div>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </motion.div>
              )}
            </AnimatePresence>
          </LayoutGroup>
        )}
      </main>

      {/* ROWBOAT Modal - Now at the end, outside of all conditionals */}
      {/* ROWBOAT Modal */}
      {showROWBOAT && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 bg-black/40 z-50 cursor-pointer"
          onClick={() => setShowROWBOAT(false)}
        >
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.95, opacity: 0 }}
            className="fixed inset-4 bg-background border rounded-lg shadow-lg overflow-hidden cursor-auto"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="h-full flex flex-col">
              <div className="flex items-center justify-between p-4 border-b">
                <div className="flex items-center gap-2">
                  <Network className="size-5 text-primary" />
                  <h2 className="text-lg font-semibold">Workflow Studio</h2>
                </div>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => setShowROWBOAT(false)}
                >
                  <X className="size-4" />
                </Button>
              </div>
              <div className="flex-1 overflow-hidden">
                <React.Suspense fallback={<div className="p-4">Loading...</div>}>
                  {(() => {
                    try {
                      // Fixed import path
                      const { registry } = require('@/agentic-ui/registry');
                      const Component = registry.ROWBOATDashboard;
                      
                      if (!Component) {
                        console.error('ROWBOATDashboard not found in registry');
                        return (
                          <div className="p-4 text-center">
                            <p className="text-danger mb-2">Error: Workflows component not found</p>
                            <p className="text-sm text-muted-foreground">Check console for details</p>
                          </div>
                        );
                      }
                      
                      return <Component />;
                    } catch (error) {
                      const errorMessage = error instanceof Error ? error.message : 'Unknown error occurred';
                      console.error('Error loading ROWBOAT:', error);
                      return (
                        <div className="p-4 text-center">
                          <p className="text-danger mb-2">Error loading Workflows</p>
                          <p className="text-sm text-muted-foreground">{errorMessage}</p>
                        </div>
                      );
                    }
                  })()}
                </React.Suspense>
              </div>
            </div>
          </motion.div>
        </motion.div>
      )}

      {/* â”€â”€ Agent Edit / Create Slide-Over Panel â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <AnimatePresence>
        {showAgentPanel && (
          <>
            {/* Backdrop — frosted */}
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="fixed inset-0 bg-black/40 z-[60] cursor-pointer"
              onClick={handleAgentFormCancel}
            />
            {/* Slide-over panel — glassmorphism */}
            <motion.div
              initial={{ x: "100%" }}
              animate={{ x: 0 }}
              exit={{ x: "100%" }}
              transition={{ type: "spring", damping: 25, stiffness: 300 }}
              className="fixed right-0 top-0 h-full w-full max-w-2xl z-[60] overflow-y-auto surface-floating border-l border-border-2 shadow-2xl"
            >
              <div className="p-6">
                <div className="flex items-center justify-between mb-6">
                  <h2 className="text-lg font-semibold text-foreground">
                    {editingAgent
                      ? `Edit Agent \u2014 ${editingAgent.identity?.name || editingAgent.name}`
                      : "Create New Agent"}
                  </h2>
                  <button
                    onClick={handleAgentFormCancel}
                    className="p-1.5 rounded hover:bg-white/[0.08] transition-colors cursor-pointer"
                  >
                    <X className="size-5 text-muted-foreground" />
                  </button>
                </div>
                <AgentForm
                  agent={editingAgent}
                  ownerId={deviceId}
                  workspacePath={state.workspaceInfo || undefined}
                  onSubmit={handleAgentFormSubmit}
                  onCancel={handleAgentFormCancel}
                />
              </div>
            </motion.div>
          </>
        )}
      </AnimatePresence>

      {/* Profile Modal */}
      <ProfileModal isOpen={showProfile} onClose={() => setShowProfile(false)} />
      {/* OfficePanel is used for the create-office form AND the
          office-detail editor (charter / board / decisions / handoffs /
          drops). Browsing offices is handled by the full-page
          <OfficeListView> in the main area. The mode is set by whoever
          opened the panel: + New Office → "create"; âœ on a card → "detail". */}
      <OfficePanel
        isOpen={showOffice}
        onClose={() => setShowOffice(false)}
        initialMode={officePanelMode}
        initialOfficeSlug={viewOfficeSlug}
      />
      <FilesPanel
        isOpen={showFilesPanel}
        onClose={() => setShowFilesPanel(false)}
        sessionId={sessionId}
        deviceId={deviceId}
      />
      <SettingsDrawer isOpen={showSettings} onClose={() => setShowSettings(false)} />

      {/* Reset Chat Confirmation Dialog */}
      <Dialog open={showResetConfirm} onOpenChange={setShowResetConfirm}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>End this session?</DialogTitle>
            <DialogDescription>
              Your conversation history will be cleared. This action cannot be undone.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter className="flex gap-2 sm:justify-end">
            <Button variant="outline" onClick={() => setShowResetConfirm(false)}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={handleResetChat}>
              End Session
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}