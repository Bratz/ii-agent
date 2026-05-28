"use client";

/**
 * Office Chat
 *
 * Multi-agent group chat with @mention routing, SSE streaming,
 * 3D Orb with audio reactivity, Thought Stream, Audio Visualizer,
 * Theme system, Notifications, Voice Input, and sidebar panels.
 *
 * Route: /office/[slug]
 */

import { useState, useEffect, useRef, useCallback } from "react";
import { useParams, useRouter } from "next/navigation";
import {
  Building2, Send, ArrowLeft, FileText, Clock, FolderOpen,
  Edit3, Loader2, Users, X, PanelRightOpen, PanelRightClose,
  Activity, BookOpen, ListTodo, BrainCircuit, Sliders, Music,
  MessageCircle, Bot, Wrench, CircleDot, ShieldAlert, ShieldCheck, ShieldMinus,
  Hourglass, CheckCircle, XCircle, Sparkles,
  ChevronDown, ChevronRight, Scroll, Gavel, ArrowRightLeft, Paperclip, Pencil,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { MessageContent } from "@/components/message-content";
import { DynamicGreeting, type AIPrompt } from "@/components/dynamic-greeting";
// AgentPill replaced by WorkflowStrip â€” keep import commented out in case
// we want to fall back. import { AgentPill } from "@/components/agent-pill";
import WorkflowStrip, { type WorkflowNode } from "@/components/workflow-strip";
// IntegrationHealthBanner replaced by NotificationsBell in the top toolbar.
// Kept the import path commented so anyone restoring it knows where to look.
// import IntegrationHealthBanner from "@/components/integration-health-banner";
import NotificationsBell from "@/components/notifications-bell";
import Markdown from "@/components/markdown";
import { escapeUnknownTags } from "@/utils/content-cleaner";
import MarkdownEditModal from "@/components/markdown-edit-modal";
import { getAgentColor, AgentAvatar } from "@/components/inter-agent-thread";
import { useDeviceId } from "@/hooks/use-device-id";
import SidebarButton from "@/components/sidebar-button";

// Workbench panels
import dynamic from "next/dynamic";
import { SystemMonitorPanel } from "@/components/system-monitor-panel";
import SkillsBrowserPanel from "@/components/skills-browser-panel";
// TaskManagerPanel = interactive board.md checkbox editor (toggle done,
// add new task, status indicators). Surfaces as the "Checklist" tab.
// Files > Board section is the read-rendered + full-edit view of the
// same board.md file; Checklist is the quick-toggle tactical view.
import TaskManagerPanel from "@/components/task-manager-panel";
import SchedulePanel from "@/components/schedule-panel";
import MemoryTimelinePanel from "@/components/memory-timeline-panel";
import TTSToggle from "@/components/tts-toggle";
import type { TTSHandle } from "@/components/tts-toggle";

// Orb / voice subsystem
import ThoughtStream from "@/components/thought-stream";
import AudioVisualizer from "@/components/audio-visualizer";
import OrbMessages from "@/components/orb-messages";
import type { OrbMessage } from "@/components/orb-messages";
import VoiceInput from "@/components/voice-input";
import WorkbenchControls from "@/components/workbench-controls";
import { OfficeThemeProvider, useOfficeTheme } from "@/components/office-theme-provider";
import {
  NotificationProvider,
  useNotifications,
} from "@/components/notification-provider";

// PDF Viewer â€” dynamic import
const PdfViewer = dynamic(() => import("@/components/pdf-viewer"), { ssr: false });

// A2UI Surface â€” for rendering agent-generated dashboards
import { DirectA2UIForm } from "@/components/a2ui-surface";
import type { A2UIMessage } from "@/typings/agent";

// 3D Orb â€” dynamic import to avoid SSR issues with Three.js
const OfficeOrb = dynamic(() => import("@/components/office-orb"), {
  ssr: false,
  loading: () => (
    <div className="w-full h-full flex items-center justify-center">
      <div className="size-16 rounded-full bg-gradient-to-br from-primary/20 to-accent/20 animate-pulse" />
    </div>
  ),
});

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

/* â”€â”€ Types â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */

interface Office {
  name: string;
  slug: string;
  agents: string[];
  description: string;
  drops?: { name: string; size: number }[];
  log_entries?: string[];
  decisions?: string[];
  handoffs?: { name: string; data?: any }[];
}

interface AgentInfo {
  id: string;
  name: string;
  identity?: { emoji?: string; name?: string };
}

interface ChatMessage {
  id: string;
  role: "user" | "agent" | "system";
  text: string;
  agentName?: string;
  agentEmoji?: string;
  timestamp: number;
}

type OrbState = "idle" | "thinking" | "responding";
type SidebarTab = "files" | "monitor" | "skills" | "schedule" | "checklist" | "timeline" | "controls" | "audio";

/* â”€â”€ Inner component (consumes theme context) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */

function OfficeChatInner() {
  const params = useParams();
  const router = useRouter();
  const slug = params?.slug as string;
  const { deviceId } = useDeviceId();
  const { accentColor } = useOfficeTheme();
  const { notify } = useNotifications();

  /* â”€â”€ Core state â”€â”€ */
  const [office, setOffice] = useState<Office | null>(null);
  const [agents, setAgents] = useState<AgentInfo[]>([]);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  // P10.f â€” customer device_ids seen on /live, most-recent first.
  // Drives the "recent sessions" drill-in strip.
  const [recentCustomers, setRecentCustomers] = useState<string[]>([]);
  const [input, setInput] = useState("");
  const [isProcessing, setIsProcessing] = useState(false);
  const [boardContent, setBoardContent] = useState("");
  const [charterContent, setCharterContent] = useState("");
  // (Legacy pill row removed in favour of WorkflowStrip.)
  // Workflow strip â€” n8n-style chain visualisation. Updated by SSE events:
  //   agent_start          â†’ upsert as 'active', mark previous as 'completed'
  //   agent_response_end   â†’ mark as 'completed' (in case chain stops here)
  //   thread_complete      â†’ mark all as 'completed' (frozen)
  // Idle until first chain runs; then keeps last chain visible.
  const [workflowChain, setWorkflowChain] = useState<WorkflowNode[]>([]);
  // Files staged for upload alongside the next message. Cleared on send.
  const [pendingAttachments, setPendingAttachments] = useState<File[]>([]);
  const [isUploading, setIsUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  // Collapsible state for the files sidebar â€” each section auto-opens on
  // first paint when its content is non-empty (see effect below).
  const [openSections, setOpenSections] = useState<Record<string, boolean>>({
    board: true, charter: false, drops: false, activity: false,
    decisions: false, handoffs: false,
  });
  const toggleSection = (key: string) =>
    setOpenSections((s) => ({ ...s, [key]: !s[key] }));
  // AI-generated starter prompts (tailored to office + agents). Populated by
  // the DynamicGreeting fetch; falls back to hardcoded set when empty.
  const [aiPrompts, setAiPrompts] = useState<AIPrompt[]>([]);

  /* â”€â”€ Workbench / orb state â”€â”€ */
  const [orbState, setOrbState] = useState<OrbState>("idle");
  const [activeAgent, setActiveAgent] = useState<string>("");
  const [activeAgentColor, setActiveAgentColor] = useState<string>("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  // Default to "files" â€” most office-relevant tab. Was "monitor" but
  // monitor is system telemetry, not workflow context.
  const [sidebarTab, setSidebarTab] = useState<SidebarTab>("files");
  const [ttsEnabled, setTtsEnabled] = useState(false);

  /* â”€â”€ Phase 2 state â”€â”€ */
  const [thoughtEntries, setThoughtEntries] = useState<string[]>([]);
  const [orbMessages, setOrbMessages] = useState<OrbMessage[]>([]);
  const [audioLevel, setAudioLevel] = useState(0);
  const [orbSettings, setOrbSettings] = useState({ distortion: 1, speed: 1, particles: 1 });
  const [orbEnabled, setOrbEnabled] = useState(false); // Off by default â€” toggle via the orb button in the header

  /* â”€â”€ PDF viewer state â”€â”€ */
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);

  /* â”€â”€ A2UI dashboard state â”€â”€ */
  const [a2uiMessages, setA2uiMessages] = useState<A2UIMessage[]>([]);
  const [a2uiSurfaceId, setA2uiSurfaceId] = useState<string>("");
  const [a2uiPanelOpen, setA2uiPanelOpen] = useState(false);

  /* â”€â”€ Approval dialog state â”€â”€ */
  const [pendingApproval, setPendingApproval] = useState<{
    approval_id: string;
    action_description: string;
    command?: string;
    risk_level: string;
  } | null>(null);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const ttsRef = useRef<TTSHandle>(null);
  // P6.b â€” shared de-dup ledger across the two SSE consumers:
  //   1) the per-turn EventSource opened inside `sendMessage` when the
  //      operator submits a message themselves (`/api/office-chat-stream`)
  //   2) the mount-time `/api/offices/.../live` EventSource that mirrors
  //      every event for the office (regardless of which surface
  //      triggered the turn).
  // Every event the backend bus emits carries a monotonic `_event_id`.
  // Whichever consumer sees it first records it here; the other one
  // skips. Prevents duplicate bubbles when the operator types into
  // THIS page (both consumers see the same turn).
  const seenEventIdsRef = useRef<Set<number>>(new Set());

  /* â”€â”€ Load office details â”€â”€ */
  useEffect(() => {
    if (!deviceId || !slug) return;
    async function load() {
      try {
        const res = await fetch(`${API_URL}/api/offices/${encodeURIComponent(deviceId!)}/${slug}`);
        if (res.ok) setOffice(await res.json());

        const boardRes = await fetch(`${API_URL}/api/offices/${encodeURIComponent(deviceId!)}/${slug}/board`);
        if (boardRes.ok) {
          const boardData = await boardRes.json();
          setBoardContent(boardData.content || "");
        }

        const charterRes = await fetch(`${API_URL}/api/offices/${encodeURIComponent(deviceId!)}/${slug}/charter`);
        if (charterRes.ok) {
          const charterData = await charterRes.json();
          setCharterContent(charterData.content || "");
        }

        const agentsRes = await fetch(`${API_URL}/api/agents?owner_id=${encodeURIComponent(deviceId!)}`);
        if (agentsRes.ok) {
          const agentsData = await agentsRes.json();
          const list = agentsData.agents || agentsData || [];
          setAgents(list.map((a: any) => ({ id: a.id, name: a.name, identity: a.identity })));
        }
      } catch { /* ignore */ }
    }
    load();
  }, [deviceId, slug]);

  /* â”€â”€ Auto-open files-tab sections that have content. Runs once when
        the data first lands; user toggles after that are sticky for the
        session. â”€â”€ */
  const autoOpenAppliedRef = useRef(false);
  useEffect(() => {
    if (autoOpenAppliedRef.current) return;
    if (!office) return;
    autoOpenAppliedRef.current = true;
    setOpenSections((s) => ({
      ...s,
      board: !!boardContent.trim(),
      charter: !!charterContent.trim(),
      drops: !!(office.drops && office.drops.length),
      activity: !!(office.log_entries && office.log_entries.length),
      decisions: !!(office.decisions && office.decisions.length),
      handoffs: !!(office.handoffs && office.handoffs.length),
    }));
  }, [office, boardContent, charterContent]);

  /* â”€â”€ Auto-scroll â”€â”€ */
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  /* â”€â”€ PDF viewer: listen for open-pdf events from markdown link clicks â”€â”€ */
  useEffect(() => {
    const handler = (e: Event) => {
      const detail = (e as CustomEvent).detail;
      if (detail?.url) setPdfUrl(detail.url);
    };
    window.addEventListener("open-pdf", handler);
    return () => window.removeEventListener("open-pdf", handler);
  }, []);

  /* â”€â”€ Refresh office drops/log when files are generated â”€â”€ */
  useEffect(() => {
    const handler = () => {
      if (!deviceId || !slug) return;
      fetch(`${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${slug}`)
        .then((res) => (res.ok ? res.json() : null))
        .then((detail) => {
          if (detail) {
            setOffice((prev) => prev ? {
              ...prev,
              drops: detail.drops || prev.drops,
              log_entries: detail.log_entries || prev.log_entries,
              decisions: detail.decisions || prev.decisions,
              handoffs: detail.handoffs || prev.handoffs,
            } : prev);
          }
        })
        .catch(() => {});
    };
    window.addEventListener("file_generated", handler);
    return () => window.removeEventListener("file_generated", handler);
  }, [deviceId, slug]);

  /* â”€â”€ Simulate audio level from agent activity â”€â”€ */
  useEffect(() => {
    if (orbState === "responding") {
      const iv = setInterval(() => {
        setAudioLevel(0.3 + Math.random() * 0.5);
      }, 100);
      return () => { clearInterval(iv); setAudioLevel(0); };
    } else if (orbState === "thinking") {
      const iv = setInterval(() => {
        setAudioLevel(0.1 + Math.random() * 0.2);
      }, 150);
      return () => { clearInterval(iv); setAudioLevel(0); };
    } else {
      setAudioLevel(0);
    }
  }, [orbState]);

  /* â”€â”€ P6.b â€” mount-time /live subscription â”€â”€
   *
   * Opens a persistent EventSource to /api/offices/{device}/{slug}/live
   * so this tab sees every event from every turn in the office, no
   * matter who initiated it (customer via BFF, operator via THIS page,
   * scheduled-task daemon, sub-agent handoff).
   *
   * Handler is a focused subset of the per-turn `/chat-stream` handler:
   * it updates the operator-visible state (orb messages, thought stream,
   * workflow strip, chat bubbles for streaming agent replies, A2UI
   * surface panel) but skips submit-only side-effects like notify(),
   * TTS, isProcessing toggles, and approval prompts (those still live
   * on the submit-time handler so the operator's own turns behave
   * unchanged).
   *
   * De-dup against the submit-time handler via `seenEventIdsRef` â€” when
   * the operator types into THIS page, both consumers receive the same
   * events; whichever sees an `_event_id` first wins.
   */
  useEffect(() => {
    if (!deviceId || !slug) return;

    const url = `${API_URL}/api/offices/${deviceId}/${slug}/live`;
    const es = new EventSource(url);

    es.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);

        // De-dup ledger â€” events without an _event_id (the local
        // prelude `live_subscribed`) always pass through.
        const eid = data._event_id;
        if (typeof eid === "number") {
          if (seenEventIdsRef.current.has(eid)) return;
          seenEventIdsRef.current.add(eid);
        }

        // P10.f â€” track customer device_ids seen on this feed so the
        // operator can drill into a per-customer view. Bus injects
        // `_customer` on every published event (P10.a). Keep last 10,
        // most-recent first, de-duplicated.
        const cust: string | undefined = data._customer;
        if (cust && typeof cust === "string") {
          setRecentCustomers((prev) => {
            if (prev[0] === cust) return prev;        // hot path: same as last
            const without = prev.filter((c) => c !== cust);
            return [cust, ...without].slice(0, 10);
          });
        }

        // Handshake â€” confirm the live stream is wired.
        if (data.event === "live_subscribed") {
          addOrbMessage(`Live monitor connected Â· ${slug}`, "info");
          return;
        }

        // Stable bubble id per (office, turn). One agent per turn in
        // the SSE stream, so (office, turn) uniquely identifies a reply.
        // Earlier version included agent_name in the key â€” that BROKE
        // text_delta lookups because server-side text_delta frames do
        // NOT carry agent_name. The bubble is created by
        // agent_response_start (which has agent_name â†’ correct display
        // label) and subsequent text_delta / agent_response_end frames
        // find it by id and update text only. Same pattern as the
        // submit handler at line 510.
        const liveBubbleId = (turn: number | undefined) =>
          `live-${data._office || slug}-${turn ?? 0}`;

        if (data.event === "agent_start") {
          setOrbState("thinking");
          setActiveAgent(data.agent_name || "");
          setActiveAgentColor(getAgentColor(data.agent_name || "").text);
          addOrbMessage(`Routing to ${data.agent_name || "agent"}`, "info");
          // Mirror the workflow strip update so the live monitor shows
          // the same chain visualisation as a submit-time turn.
          const sName = data.agent_name || "";
          const matched = agents.find(
            (ag) => ag.name === sName || ag.identity?.name === sName,
          );
          const sId = matched?.id || `name:${sName}`;
          const sEmoji = matched?.identity?.emoji;
          setWorkflowChain((prev) => {
            const isNewChain = data.turn === 1 || data.turn === undefined;
            const base = isNewChain ? [] : prev.map((n) =>
              n.status === "active" ? { ...n, status: "completed" as const } : n,
            );
            if (base.length && base[base.length - 1].agentId === sId) {
              return base.map((n, i) =>
                i === base.length - 1 ? { ...n, status: "active" as const } : n,
              );
            }
            return [
              ...base,
              { agentId: sId, name: sName, emoji: sEmoji, status: "active" as const },
            ];
          });

        } else if (data.event === "agent_response_start") {
          setOrbState("responding");
          addOrbMessage("Generating responseâ€¦", "thinking");
          const id = liveBubbleId(data.turn);
          // Bubble owns the agent name â€” set on creation, never overwritten.
          setMessages((prev) => {
            if (prev.some((m) => m.id === id)) return prev;
            return [...prev, {
              id,
              role: "agent" as const,
              text: "",
              agentName: data.agent_name || "Agent",
              agentEmoji: data.agent_emoji,
              timestamp: Date.now(),
            }];
          });

        } else if (data.event === "text_delta") {
          // text_delta doesn't carry agent_name â€” look up by (office, turn)
          // and append text. If the bubble was already created by
          // agent_response_start, its agentName stays correct.
          const id = liveBubbleId(data.turn);
          setMessages((prev) => {
            const existing = prev.find((m) => m.id === id);
            if (existing) {
              return prev.map((m) =>
                m.id === id ? { ...m, text: m.text + (data.delta || "") } : m,
              );
            }
            // No agent_response_start seen yet (rare race) â€” create a
            // placeholder bubble; its name will be set when the
            // subsequent agent_response_end fires with agent_name.
            return [...prev, {
              id,
              role: "agent" as const,
              text: data.delta || "",
              agentName: "Agent",  // placeholder until agent_response_end
              agentEmoji: undefined,
              timestamp: Date.now(),
            }];
          });

        } else if (data.event === "agent_response_end") {
          const id = liveBubbleId(data.turn);
          setMessages((prev) => {
            const existing = prev.find((m) => m.id === id);
            if (existing) {
              // Update text AND fix agentName if it was a placeholder
              // from a racing text_delta. agent_emoji too, if missing.
              return prev.map((m) =>
                m.id === id
                  ? {
                      ...m,
                      text: data.text || m.text,
                      agentName: m.agentName === "Agent" && data.agent_name ? data.agent_name : m.agentName,
                      agentEmoji: m.agentEmoji || data.agent_emoji,
                    }
                  : m,
              );
            }
            // No prior text_delta â€” create a fresh bubble with the final text.
            return [...prev, {
              id,
              role: "agent" as const,
              text: data.text || "",
              agentName: data.agent_name || "Agent",
              agentEmoji: data.agent_emoji,
              timestamp: Date.now(),
            }];
          });
          addOrbMessage(`${data.agent_name || "Agent"} responded`, "complete");

        } else if (data.event === "tool_call") {
          addOrbMessage(`tool: ${data.tool_name || "?"}`, "tool");
          setThoughtEntries((prev) => [
            ...prev,
            `TOOL: ${data.tool_name} ${(data.input_preview || "").slice(0, 60)}`,
          ]);

        } else if (data.event === "tool_result") {
          setThoughtEntries((prev) => [...prev, `RESULT: ${data.tool_name} âœ“`]);

        } else if (data.event === "thought") {
          setThoughtEntries((prev) => [...prev, data.text || ""]);
          if (data.type === "info" || data.type === "complete") {
            addOrbMessage(data.text || "", data.type);
          }

        } else if (data.event === "a2ui_surface") {
          const surfaceMessages = data.messages || [];
          if (surfaceMessages.length > 0) {
            setA2uiMessages(surfaceMessages);
            setA2uiSurfaceId(data.surface_id || "dashboard");
            setA2uiPanelOpen(true);
            addOrbMessage(`ðŸ“Š surface: ${data.surface_id || "dashboard"}`, "complete");
          }

        } else if (data.event === "file_generated") {
          // Same handling as the submit-time handler â€” show a download link.
          const fname = data.filename || "file";
          const fpath = data.path || "";
          setMessages((prev) => [...prev, {
            id: `live-file-${eid ?? Date.now()}`,
            role: "system",
            text: `**${data.agent_name || "agent"}** generated: [${fname}](${API_URL}${fpath})`,
            timestamp: Date.now(),
          }]);
          addOrbMessage(`FILE: ${fname}`, "complete");
          window.dispatchEvent(new CustomEvent("file_generated", { detail: { filename: fname } }));

        } else if (data.event === "thread_complete") {
          setOrbState("idle");
          setActiveAgent("");
          setWorkflowChain((prev) =>
            prev.map((n) => ({ ...n, status: "completed" as const })),
          );
          // Don't close the EventSource â€” keep listening for the next turn.
          addOrbMessage(`turn complete (${data.turns || 1})`, "complete");
        }
        // Other events (agent_error, approval_required, error) intentionally
        // not mirrored here â€” they're operator-action affordances handled by
        // the submit-time handler.
      } catch (err) {
        console.warn("/live SSE parse error:", err);
      }
    };

    es.onerror = () => {
      // EventSource auto-reconnects on transient errors; no manual
      // handling needed. Closed-state errors mean the server ended
      // the stream â€” also fine for a mount-time subscriber.
    };

    return () => {
      es.close();
      // Clear the de-dup ledger when the operator navigates away â€” fresh
      // mount gets a fresh subscription and a fresh seen-set.
      seenEventIdsRef.current.clear();
    };
  }, [deviceId, slug]); // eslint-disable-line react-hooks/exhaustive-deps

  /* â”€â”€ Agent helpers â”€â”€ */
  const getAgentName = (agentId: string) => {
    const a = agents.find((ag) => ag.id === agentId);
    return a?.name || agentId.slice(0, 8);
  };

  const getAgentEmoji = (agentId: string) => {
    const a = agents.find((ag) => ag.id === agentId);
    return a?.identity?.emoji;
  };

  const getAgentDisplayName = (agentId: string) => {
    const a = agents.find((ag) => ag.id === agentId);
    return a?.identity?.name || a?.name || agentId.slice(0, 8);
  };

  /* â”€â”€ Add orb message helper â”€â”€ */
  const addOrbMessage = useCallback((text: string, type: OrbMessage["type"]) => {
    const msg: OrbMessage = { id: `orb-${Date.now()}-${Math.random()}`, text, type };
    setOrbMessages((prev) => [...prev.slice(-2), msg]); // Keep max 3 in state
    // Auto-remove after 6s (matches visual orbit lifetime)
    setTimeout(() => {
      setOrbMessages((prev) => prev.filter((m) => m.id !== msg.id));
    }, 6000);
  }, []);

  /* â”€â”€ Upload pending attachments (if any) to the office's uploads/ dir.
        Returns the saved filenames so they can be referenced in the
        outgoing message. Throws on hard failure so handleSend can abort. */
  const uploadPendingAttachments = async (): Promise<string[]> => {
    if (!pendingAttachments.length || !office || !deviceId) return [];
    setIsUploading(true);
    try {
      const fd = new FormData();
      pendingAttachments.forEach((f, i) => fd.append(`file_${i}`, f, f.name));
      const res = await fetch(
        `${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${office.slug}/uploads`,
        { method: "POST", body: fd },
      );
      if (!res.ok) {
        const detail = await res.text().catch(() => "");
        throw new Error(`Upload failed (${res.status}): ${detail.slice(0, 200)}`);
      }
      const data = await res.json();
      return (data.files || []).map((f: { name: string }) => f.name);
    } finally {
      setIsUploading(false);
    }
  };

  /* â”€â”€ Send message with SSE streaming â”€â”€ */
  const handleSend = async () => {
    const text = input.trim();
    // Allow send when there are attachments even if the text is empty â€”
    // an attached file with no caption is still a meaningful message.
    if ((!text && pendingAttachments.length === 0) || !deviceId || !office) return;

    // Upload first (so agents can reference real filenames in the prompt)
    let attachedNames: string[] = [];
    try {
      attachedNames = await uploadPendingAttachments();
    } catch (err) {
      console.error("Attachment upload failed:", err);
      addOrbMessage(`Upload failed: ${err instanceof Error ? err.message : "unknown"}`, "error");
      return;
    }

    // Prepend an [Attached: ...] preamble so agents see the filename in
    // their context. Files live in $OFFICE_DIR/uploads/{name} â€” agents
    // with bash can `cat` them.
    const attachedPreamble = attachedNames.length
      ? `[Attached file${attachedNames.length === 1 ? "" : "s"}: ${attachedNames.map((n) => `uploads/${n}`).join(", ")}]\n`
      : "";
    const finalText = (attachedPreamble + (text || "(see attached)")).trim();

    const userMsg: ChatMessage = {
      id: `user-${Date.now()}`,
      role: "user",
      text: finalText,
      timestamp: Date.now(),
    };
    setMessages((prev) => [...prev, userMsg]);
    setInput("");
    setPendingAttachments([]);
    setIsProcessing(true);
    setThoughtEntries([]); // Clear previous thoughts

    // Unique prefix for this request â€” ensures message IDs don't collide across requests
    const reqId = Date.now();

    try {
      // Detect @mention. Use finalText (with attachment preamble) so the
      // backend receives the full payload â€” but match @mentions against
      // the user-typed text so attachments don't break routing.
      const mentionMatch = text.match(/^@(\S+)\s+([\s\S]*)/);
      let targetAgentName = "";
      let actualQuery = finalText;

      if (mentionMatch) {
        const mentionToken = mentionMatch[1].toLowerCase();
        // Strip the @mention but PRESERVE any attachment preamble so
        // agents still see the filename when reached via @.
        actualQuery = (attachedPreamble + mentionMatch[2]).trim();
        for (const a of agents) {
          if (!office.agents.includes(a.id)) continue;
          const nameSlug = a.name.replace(/\s+/g, "").toLowerCase();
          const displaySlug = (a.identity?.name || "").replace(/\s+/g, "").toLowerCase();
          if (nameSlug === mentionToken || displaySlug === mentionToken ||
              nameSlug.includes(mentionToken) || displaySlug.includes(mentionToken)) {
            targetAgentName = a.name;
            break;
          }
        }
      }

      if (!targetAgentName && office.agents.length > 0) {
        targetAgentName = getAgentName(office.agents[0]);
      }

      // SSE streaming
      const sseParams = new URLSearchParams({
        device_id: deviceId!,
        office_slug: slug,
        agent_name: targetAgentName,
        message: actualQuery,
      });

      const eventSource = new EventSource(`${API_URL}/api/office-chat-stream?${sseParams}`);

      eventSource.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          // P6.b â€” claim this event_id in the shared ledger so the
          // mount-time /live subscriber skips it (would otherwise
          // duplicate bubbles when the operator types into THIS page).
          const _eid = data._event_id;
          if (typeof _eid === "number") seenEventIdsRef.current.add(_eid);
          if (data.event === "agent_start") {
            setOrbState("thinking");
            setActiveAgent(data.agent_name || "");
            setActiveAgentColor(getAgentColor(data.agent_name || "").text);
            addOrbMessage(`Routing to ${data.agent_name}`, "info");

            // Update workflow strip â€” append this agent as active, mark
            // previous active as completed. Resets the strip if this is
            // turn 1 (start of a fresh chain).
            const sName = data.agent_name || "";
            const sId = (() => {
              const a = agents.find(
                (ag) =>
                  ag.name === sName ||
                  ag.identity?.name === sName,
              );
              return a?.id || `name:${sName}`;
            })();
            const sEmoji = (() => {
              const a = agents.find(
                (ag) =>
                  ag.name === sName ||
                  ag.identity?.name === sName,
              );
              return a?.identity?.emoji;
            })();
            setWorkflowChain((prev) => {
              const isNewChain = data.turn === 1 || data.turn === undefined;
              const base = isNewChain ? [] : prev.map((n) =>
                n.status === "active" ? { ...n, status: "completed" as const } : n,
              );
              // Avoid duplicate appends if same agent fires twice
              if (base.length && base[base.length - 1].agentId === sId) {
                return base.map((n, i) =>
                  i === base.length - 1 ? { ...n, status: "active" as const } : n,
                );
              }
              return [
                ...base,
                { agentId: sId, name: sName, emoji: sEmoji, status: "active" as const },
              ];
            });

            setMessages((prev) => {
              // Remove any existing typing indicators to avoid duplicate keys
              const filtered = prev.filter((m) => !m.id.startsWith("typing-"));
              return [...filtered, {
                id: `typing-${reqId}-${data.turn}`,
                role: "system",
                text: `${data.agent_name} is thinking...`,
                timestamp: Date.now(),
              }];
            });

          } else if (data.event === "thought") {
            // Thought Stream entries from backend
            setThoughtEntries((prev) => [...prev, data.text || ""]);
            // Also show as orb message
            addOrbMessage(data.text || "", data.type || "info");

          } else if (data.event === "agent_response_start") {
            const agentMsgId = `agent-${reqId}-${data.turn}`;
            setOrbState("responding");
            addOrbMessage("Generating response...", "thinking");
            setMessages((prev) => {
              const filtered = prev.filter((m) => !m.id.startsWith("typing-"));
              return [...filtered, {
                id: agentMsgId,
                role: "agent" as const,
                text: "",
                agentName: data.agent_name || "Agent",
                agentEmoji: data.agent_emoji,
                timestamp: Date.now(),
              }];
            });

          } else if (data.event === "text_delta") {
            const agentMsgId = `agent-${reqId}-${data.turn}`;
            setOrbState("responding");
            setMessages((prev) => {
              const existing = prev.find((m) => m.id === agentMsgId);
              if (existing) {
                // Append delta to existing bubble
                return prev.map((m) =>
                  m.id === agentMsgId
                    ? { ...m, text: m.text + (data.delta || "") }
                    : m
                );
              }
              // First delta â€” auto-create the agent bubble (progressive streaming)
              const filtered = prev.filter((m) => !m.id.startsWith("typing-"));
              return [...filtered, {
                id: agentMsgId,
                role: "agent" as const,
                text: data.delta || "",
                agentName: activeAgent || "Agent",
                agentEmoji: undefined,
                timestamp: Date.now(),
              }];
            });

          } else if (data.event === "agent_response_end") {
            const agentMsgId = `agent-${reqId}-${data.turn}`;
            setMessages((prev) => prev.map((m) =>
              m.id === agentMsgId
                ? { ...m, text: data.text || m.text }
                : m
            ));
            addOrbMessage("Response complete", "complete");

            // Notification
            notify({
              type: "agent",
              title: `${data.agent_name} responded`,
              message: (data.text || "").slice(0, 80) + "...",
              agentName: data.agent_name,
            });

            // TTS
            if (ttsEnabled && ttsRef.current && data.text) {
              const plainText = data.text
                .replace(/#{1,6}\s/g, "")
                .replace(/\*\*([^*]+)\*\*/g, "$1")
                .replace(/\*([^*]+)\*/g, "$1")
                .replace(/`[^`]+`/g, "")
                .replace(/```[\s\S]*?```/g, "")
                .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
                .slice(0, 500);
              ttsRef.current.speak(plainText);
            }

          } else if (data.event === "agent_response") {
            // Legacy fallback
            setOrbState("responding");
            setMessages((prev) => {
              const filtered = prev.filter((m) => !m.id.startsWith("typing-"));
              return [...filtered, {
                id: `agent-${Date.now()}-${data.turn}`,
                role: "agent" as const,
                text: data.text || "No response",
                agentName: data.agent_name || "Agent",
                agentEmoji: data.agent_emoji,
                timestamp: Date.now(),
              }];
            });

          } else if (data.event === "agent_error") {
            setOrbState("idle");
            notify({ type: "error", title: "Agent Error", message: data.error });
            setMessages((prev) => {
              const filtered = prev.filter((m) => !m.id.startsWith("typing-"));
              return [...filtered, {
                id: `err-${Date.now()}`,
                role: "system",
                text: `${data.agent_name}: Error \u2014 ${data.error}`,
                timestamp: Date.now(),
              }];
            });

          } else if (data.event === "a2ui_surface") {
            // Agent generated an interactive dashboard via canvas tool
            const surfaceMessages = data.messages || [];
            const surfaceId = data.surface_id || "dashboard";
            if (surfaceMessages.length > 0) {
              setA2uiMessages(surfaceMessages);
              setA2uiSurfaceId(surfaceId);
              setA2uiPanelOpen(true);
              addOrbMessage(`ðŸ“Š Dashboard: ${surfaceId}`, "complete");
              setMessages((prev) => [...prev, {
                id: `a2ui-${Date.now()}`,
                role: "system",
                text: `ðŸ“Š **${data.agent_name}** generated dashboard: **${surfaceId}**`,
                timestamp: Date.now(),
              }]);
              notify({
                type: "success",
                title: "Dashboard Ready",
                message: `${surfaceId} from ${data.agent_name}`,
                agentName: data.agent_name,
              });
            }

          } else if (data.event === "file_generated") {
            // Agent generated a file (PDF, etc.) â€” show download link in chat
            const fname = data.filename || "file";
            const fpath = data.path || "";
            setMessages((prev) => [...prev, {
              id: `file-${Date.now()}`,
              role: "system",
              text: `**${data.agent_name}** generated: [${fname}](${API_URL}${fpath})`,
              timestamp: Date.now(),
            }]);
            addOrbMessage(`FILE: ${fname}`, "complete");
            notify({
              type: "success",
              title: "File Generated",
              message: fname,
              agentName: data.agent_name,
            });
            // Notify OfficePanel to refresh drops listing
            window.dispatchEvent(new CustomEvent("file_generated", { detail: { filename: fname } }));

          } else if (data.event === "tool_call") {
            // Real-time tool call visibility
            const toolName = data.tool_name || "tool";
            addOrbMessage(`TOOL: ${toolName}`, "tool");
            setThoughtEntries((prev) => [...prev, `TOOL: ${toolName} ${(data.input_preview || "").slice(0, 60)}`]);

          } else if (data.event === "tool_result") {
            const toolName = data.tool_name || "tool";
            setThoughtEntries((prev) => [...prev, `RESULT: ${toolName} âœ“`]);

          } else if (data.event === "approval_required") {
            // Show approval dialog â€” agent is blocked waiting for response
            setPendingApproval({
              approval_id: data.approval_id,
              action_description: data.action_description || "",
              command: data.command,
              risk_level: data.risk_level || "medium",
            });
            addOrbMessage("Awaiting approval", "info");
            notify({
              type: "agent",
              title: "Approval Required",
              message: (data.action_description || "").slice(0, 80),
            });

          } else if (data.event === "thread_complete") {
            setOrbState("idle");
            setActiveAgent("");
            // Freeze the workflow strip in fully-completed state.
            setWorkflowChain((prev) =>
              prev.map((n) => ({ ...n, status: "completed" as const })),
            );
            if (data.turns > 1) {
              setMessages((prev) => [...prev, {
                id: `complete-${Date.now()}`,
                role: "system",
                text: `Thread complete \u2014 ${data.turns} agents responded`,
                timestamp: Date.now(),
              }]);
            }
            eventSource.close();
            setIsProcessing(false);

          } else if (data.event === "error") {
            setOrbState("idle");
            notify({ type: "error", title: "Error", message: data.detail });
            setMessages((prev) => [...prev, {
              id: `err-${Date.now()}`,
              role: "system",
              text: `Error: ${data.detail}`,
              timestamp: Date.now(),
            }]);
            eventSource.close();
            setIsProcessing(false);
          }
        } catch (parseErr) {
          console.warn("SSE parse error:", parseErr);
        }
      };

      eventSource.onerror = (ev) => {
        // EventSource fires onerror both on real errors AND when the server
        // naturally closes the stream. Only treat it as an error if we haven't
        // received thread_complete yet (readyState === CONNECTING means retry,
        // CLOSED means the server ended it).
        if (eventSource.readyState === EventSource.CLOSED) {
          // Server closed cleanly â€” thread_complete handler already ran
          // or the stream ended naturally. Just clean up.
          setIsProcessing(false);
          return;
        }
        // Real error â€” retry once before giving up
        console.warn("SSE error, closing:", ev);
        setOrbState("idle");
        eventSource.close();
        setIsProcessing(false);
      };

      return;
    } catch (e) {
      setOrbState("idle");
      setMessages((prev) => [...prev, {
        id: `err-${Date.now()}`,
        role: "system",
        text: `Error: ${e instanceof Error ? e.message : "Unknown error"}`,
        timestamp: Date.now(),
      }]);
    } finally {
      setIsProcessing(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const insertMention = (agentId: string) => {
    const a = agents.find((ag) => ag.id === agentId);
    const name = (a?.identity?.name || a?.name || "").replace(/\s+/g, "");
    setInput((prev) => `@${name} ${prev}`);
    inputRef.current?.focus();
  };

  /* â”€â”€ Voice input handler â”€â”€ */
  const handleVoiceTranscript = useCallback((transcript: string) => {
    setInput((prev) => prev + transcript);
    inputRef.current?.focus();
  }, []);

  /* â”€â”€ Approval response handler (3-tier: allow-once, allow-always, deny) â”€â”€ */
  const handleApprovalResponse = useCallback(async (decision: "allow-once" | "always" | "deny") => {
    if (!pendingApproval || !deviceId) return;
    try {
      await fetch(`${API_URL}/api/office-approval-response`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          approval_id: pendingApproval.approval_id,
          decision: decision === "allow-once" ? true : decision === "always" ? "always" : false,
          device_id: deviceId,
          office_slug: slug,
        }),
      });
      const label = decision === "deny" ? "Denied" : decision === "always" ? "Always Allow" : "Approved";
      addOrbMessage(label, decision === "deny" ? "info" : "complete");
    } catch { /* ignore */ }
    setPendingApproval(null);
  }, [pendingApproval, deviceId, slug, addOrbMessage]);

  /* â”€â”€ Sidebar tab definitions â”€â”€
   * Two tiers (Option B restructure):
   *   PRIMARY  â€” work-focused, top tab row, fits in ONE line at panel width:
   *              Files Â· Tasks Â· Timeline Â· Skills
   *   SECONDARY â€” aesthetic / debug, hidden behind a âš™ gear at the bottom:
   *              Monitor Â· Audio Â· Controls
   * Files goes first because it's the most office-relevant artifact set
   * (Charter, Board, Decisions, Drops, Handoffs, Activity).
   */
  const primarySidebarTabs: { key: SidebarTab; icon: React.ReactNode; label: string }[] = [
    { key: "files",     icon: <FolderOpen className="size-3.5" />,   label: "Files" },
    { key: "checklist", icon: <ListTodo className="size-3.5" />,     label: "Checklist" },
    { key: "schedule",  icon: <Clock className="size-3.5" />,        label: "Schedule" },
    { key: "timeline",  icon: <BrainCircuit className="size-3.5" />, label: "Timeline" },
    { key: "skills",    icon: <BookOpen className="size-3.5" />,     label: "Skills" },
  ];
  const secondarySidebarTabs: { key: SidebarTab; icon: React.ReactNode; label: string }[] = [
    { key: "monitor",  icon: <Activity className="size-3.5" />, label: "Monitor" },
    { key: "audio",    icon: <Music className="size-3.5" />,    label: "Audio" },
    { key: "controls", icon: <Sliders className="size-3.5" />,  label: "Controls" },
  ];
  // Local state for the gear-menu popover at the panel bottom
  const [gearMenuOpen, setGearMenuOpen] = useState(false);

  // Markdown edit modal state â€” opened from Charter / Board edit buttons
  const [mdEditTarget, setMdEditTarget] = useState<null | "charter" | "board">(null);

  // Close Workbench on Esc â€” matches AgentForm modal UX
  useEffect(() => {
    if (!sidebarOpen) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSidebarOpen(false);
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [sidebarOpen]);

  /* â”€â”€ Loading state â”€â”€ */
  if (!office) {
    return (
      <div className="flex items-center justify-center h-screen bg-background dark:bg-transparent">
        <div className="flex flex-col items-center gap-3">
          <div className="size-12 rounded-full surface-2 flex items-center justify-center ring-1 ring-inset ring-border/30">
            <Loader2 className="size-5 animate-spin text-muted-foreground" />
          </div>
          <p className="text-xs text-muted-foreground">Loading office...</p>
        </div>
      </div>
    );
  }

  /* â”€â”€ Render â”€â”€ */
  return (
    <div className="flex flex-col h-screen bg-background dark:bg-transparent overflow-hidden max-w-[1800px] mx-auto w-full">
      {/* LHS Sidebar toggle */}
      <div className="fixed top-0 left-0 z-sidebar-button p-4 pointer-events-none">
        <div className="pointer-events-auto">
          <SidebarButton />
        </div>
      </div>

      {/* Fixed Header */}
      <header className="h-16 surface-1 bg-card/70 border-b border-border/40 z-header flex-shrink-0">
        <div className="h-full px-4 lg:px-6 flex items-center justify-between max-w-[1800px] mx-auto w-full">
          <div className="flex items-center gap-3 flex-1">
            <div className="w-16" />
            <Button variant="ghost" size="icon" onClick={() => router.push("/")} className="size-9">
              <ArrowLeft className="size-4" />
            </Button>

            {/* Orb in header â€” compact, with floating messages (toggleable) */}
            {orbEnabled ? (
              <div className="relative size-10 rounded-full overflow-hidden flex-shrink-0">
                <OfficeOrb
                  state={orbState}
                  agentName={activeAgent}
                  agentColor={activeAgentColor || accentColor}
                  audioLevel={audioLevel}
                  distortion={orbSettings.distortion}
                  rotationSpeed={orbSettings.speed}
                />
              </div>
            ) : (
              // Compact status dot replaces the redundant chat-icon circle.
              // Subtitle ("X is respondingâ€¦") already conveys state textually.
              <div
                className={`size-2 rounded-full flex-shrink-0 transition-colors ${
                  orbState === "thinking"
                    ? "bg-warn animate-pulse"
                    : orbState === "responding"
                    ? "bg-success animate-pulse"
                    : "bg-muted-foreground/30"
                }`}
                aria-label={`Agent state: ${orbState}`}
              />
            )}

            {/* Orb floating messages â€” only when 3D orb is enabled */}
            {orbEnabled && (
              <div className="relative w-48 h-10 flex-shrink-0 hidden lg:block">
                <OrbMessages messages={orbMessages} maxMessages={2} />
              </div>
            )}

            <div className="min-w-0">
              <h1 className="font-semibold text-base tracking-tight truncate flex items-center gap-1.5">
                {office.agents.length === 1 && getAgentEmoji(office.agents[0]) && (
                  <span>{getAgentEmoji(office.agents[0])}</span>
                )}
                {office.agents.length === 1
                  ? getAgentDisplayName(office.agents[0])
                  : office.name}
              </h1>
              <p className="text-xs text-muted-foreground truncate">
                {orbState === "thinking" ? `${activeAgent} is thinking...` :
                 orbState === "responding" ? `${activeAgent} is responding...` :
                 office.agents.length === 1 ? office.name : office.description}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {/* Voice Input */}
            <VoiceInput
              onTranscript={handleVoiceTranscript}
              disabled={isProcessing}
              accentColor={accentColor}
            />

            {/* TTS Toggle */}
            <TTSToggle
              ref={ttsRef}
              enabled={ttsEnabled}
              onToggle={setTtsEnabled}
            />

            {/* Orb toggle */}
            <Button
              variant={orbEnabled ? "secondary" : "ghost"}
              size="sm"
              onClick={() => setOrbEnabled(!orbEnabled)}
              className="text-xs h-9 px-2"
              title={orbEnabled ? "Disable 3D orb" : "Enable 3D orb"}
            >
              {orbEnabled ? <Sparkles className="size-4" /> : <MessageCircle className="size-4" />}
            </Button>

            {/* Agent count badge REMOVED â€” duplicated by the WorkflowStrip's
                "N members â–¾" dropdown (interactive, shows each agent +
                click-to-@mention). Static badge here was redundant. */}

            {/* Notifications bell â€” replaces in-content IntegrationHealthBanner.
                Scans recent chat messages for known auth/connection failure
                signals; opens a popover dropdown listing each issue with a
                Reconnect deep-link + dismiss. Stays out of the way until
                something actually needs attention. */}
            <NotificationsBell
              scanText={messages
                .slice(-15)
                .map((m) => m.text || "")
                .join("\n")}
            />

            {/* Workbench sidebar toggle. The right-side panel is the office's
                workbench: artifacts (Files), schedule (cron jobs),
                memory (Timeline), capabilities (Skills), and dev tools
                (gear menu). */}
            <Button
              variant={sidebarOpen ? "secondary" : "outline"}
              size="sm"
              onClick={() => setSidebarOpen(!sidebarOpen)}
              className="text-xs h-9"
              title={sidebarOpen ? "Close workbench" : "Open workbench"}
            >
              {sidebarOpen ? (
                <PanelRightClose className="size-3.5 mr-1.5" />
              ) : (
                <PanelRightOpen className="size-3.5 mr-1.5" />
              )}
              Workbench
            </Button>
          </div>
        </div>
      </header>

      {/* Content */}
      <div className="flex flex-1 min-h-0">
        {/* Main Chat Area */}
        <div className="flex-1 flex flex-col min-w-0 relative">
          {/* Workflow strip â€” n8n-style chain visualisation. Replaces the
              static pill row. Idle: shows just an "All members" dropdown.
              Active: shows the chain of agents in execution order with
              live status (âœ“ completed, âŸ³ active, ghost pending). The
              "members" dropdown on the right always offers the full
              roster for @mention. */}
          <WorkflowStrip
            chain={workflowChain}
            roster={office.agents.map((aid) => {
              const a = agents.find((ag) => ag.id === aid);
              return {
                id: aid,
                name: getAgentDisplayName(aid),
                emoji: a?.identity?.emoji,
              };
            })}
            onMention={insertMention}
          />

          {/* P10.f â€” operator drill-in strip: per-agent + per-customer
              views. Each agent tile links to the per-agent timeline;
              recent customer device_ids link to the per-customer thread.
              Both are operator-only on the backend (403 for customers). */}
          <div className="border-b border-border/30 bg-card/20 px-4 md:px-8 py-2.5 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
            <span className="text-muted-foreground uppercase tracking-wide font-medium">
              Drill into
            </span>
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-muted-foreground">Agent:</span>
              {office.agents.map((aid) => {
                const display = getAgentDisplayName(aid);
                const a = agents.find((ag) => ag.id === aid);
                const emoji = a?.identity?.emoji;
                return (
                  <a
                    key={aid}
                    href={`/office/${slug}/agent/${encodeURIComponent(display)}`}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border border-border/40 hover:bg-accent/40 transition-colors"
                    title={`Per-agent timeline for ${display}`}
                  >
                    {emoji && <span>{emoji}</span>}
                    <span>{display}</span>
                  </a>
                );
              })}
            </div>
            {recentCustomers.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-muted-foreground">Recent customers:</span>
                {recentCustomers.map((cust) => (
                  <a
                    key={cust}
                    href={`/office/${slug}/session/${encodeURIComponent(cust)}`}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border border-border/40 hover:bg-accent/40 transition-colors font-mono"
                    title={`Per-customer session: ${cust}`}
                  >
                    {cust.slice(0, 8)}
                  </a>
                ))}
              </div>
            )}
          </div>

          {/* Integration health surface moved to NotificationsBell in the
              top toolbar (counted bell icon + popover). Frees up vertical
              space for the chat. */}

          {/* Messages */}
          <div className="flex-1 overflow-y-auto py-4 px-4 md:px-8 lg:px-8">
            {/* message list rendered below */}
            <div className="max-w-4xl mx-auto space-y-4">
              {/* Welcome screen â€” anchored to top of chat area, just below
                  the pill row. No vertical centering: empty state should not
                  push the greeting halfway down the screen. */}
              {messages.length === 0 && (
                <div className="flex flex-col items-center px-4 pt-2 pb-6">
                  {/* Large Orb still rendered when orb mode is on */}
                  {orbEnabled && (
                    <div className="w-40 h-40 mb-6 relative">
                      <OfficeOrb state="idle" agentColor={accentColor} audioLevel={0} />
                      <OrbMessages messages={orbMessages} maxMessages={3} />
                    </div>
                  )}

                  <DynamicGreeting
                    officeSlug={office.slug}
                    officeName={office.name}
                    officeDescription={office.description || ""}
                    agentNames={office.agents.map(getAgentDisplayName)}
                    onPromptsReady={setAiPrompts}
                  />

                  <p className="text-xs text-muted-foreground/70 -mt-4 mb-6">
                    {office.agents.length === 1
                      ? `Working with ${getAgentDisplayName(office.agents[0])}`
                      : `In ${office.name} â€” ${office.agents.length} agents available`}
                  </p>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-w-3xl w-full">
                    {(() => {
                      // Priority order:
                      //   1. Recent user prompts FROM THIS OFFICE (resume-ability)
                      //   2. AI-tailored prompts from /api/greeting (inspiration)
                      //   3. Hardcoded generic fallback (last resort)
                      // Recent prompts are parsed from the office decisions
                      // log: each chain produces an entry like
                      //   [2026-04-30 13:26] [Office Chain] User asked: "..." â†’ N agents...
                      // Dedupe by trimmed prompt, keep most recent 4.
                      const recent: AIPrompt[] = [];
                      if (office.decisions && office.decisions.length) {
                        const seen = new Set<string>();
                        // Normalize for dedupe: case-insensitive, collapse
                        // whitespace, strip trailing punctuation. So
                        // "Execute the board" â‰ˆ "execute the board." â‰ˆ
                        // "execute the board status" only if the prefix
                        // overlap is significant. We use a simple "first 8
                        // significant words" key so true variants stay
                        // separate but typo/case/punctuation noise collapses.
                        const dedupeKey = (s: string): string => {
                          const norm = s
                            .toLowerCase()
                            .replace(/\s+/g, " ")
                            .replace(/[.!?,;:'"`]+/g, "")
                            .trim();
                          // First 8 words â€” anything longer is "extra detail"
                          // that shouldn't create a separate Resume card.
                          return norm.split(" ").slice(0, 8).join(" ");
                        };
                        // Walk newest â†’ oldest (decisions are appended chronologically)
                        for (let i = office.decisions.length - 1; i >= 0 && recent.length < 4; i--) {
                          const line = office.decisions[i];
                          const m = line.match(/User asked:\s*"([^"]+)"/);
                          if (!m) continue;
                          const prompt = m[1].trim();
                          if (!prompt) continue;
                          const key = dedupeKey(prompt);
                          if (!key || seen.has(key)) continue;
                          seen.add(key);
                          // Title = first 40 chars or up to first sentence break
                          const title = prompt.length <= 40
                            ? prompt
                            : prompt.slice(0, 40).replace(/\s+\S*$/, "") + "â€¦";
                          recent.push({ title: `Resume: ${title}`, prompt });
                        }
                      }
                      if (recent.length >= 4) return recent;
                      // Mix in AI prompts to fill the remaining slots
                      const ai = aiPrompts.slice(0, 4 - recent.length);
                      const merged: AIPrompt[] = [...recent, ...ai];
                      if (merged.length >= 4) return merged.slice(0, 4);
                      // Final fallback: hardcoded generics
                      const isSolo = office.agents.length === 1;
                      const prefix = isSolo ? "" : `@${office.agents[0] ? getAgentDisplayName(office.agents[0]).replace(/\s+/g, "") : "agent"} `;
                      const fallback: AIPrompt[] = [
                        { title: "Health Check", prompt: `${prefix}run a full health check and report status` },
                        { title: "Daily Summary", prompt: `${prefix}generate today's summary report with key metrics` },
                        { title: "Review Alerts", prompt: `${prefix}review all pending alerts and flag critical items` },
                        { title: isSolo ? "Generate Report" : "Team Status", prompt: isSolo ? `${prefix}generate a PDF report on current portfolio status` : `${prefix}what is the current status across all agents?` },
                      ];
                      return [...merged, ...fallback].slice(0, 4);
                    })().map((item) => (
                      <button
                        key={item.title}
                        onClick={() => {
                          setInput(item.prompt);
                          inputRef.current?.focus();
                        }}
                        className="text-left p-3 surface-2 hover:bg-muted/50 hover:border-border transition-all group"
                      >
                        <p className="text-sm font-medium text-foreground group-hover:text-primary transition-colors">{item.title}</p>
                        <p className="text-xs text-muted-foreground mt-0.5 line-clamp-1">{item.prompt}</p>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Message list */}
              {messages.map((msg) => {
                if (msg.role === "user") {
                  return (
                    <div key={msg.id} className="flex justify-end animate-fadeIn">
                      <div className="inline-block text-left rounded-lg bg-secondary p-3 max-w-[80%] text-secondary-foreground border border-border shadow-sm whitespace-pre-wrap">
                        {/* text-sm matches assistant bubble (office is messenger-style,
                            14px reads tighter in dense chat bubbles than the 16px main
                            chat default). */}
                        <div className="text-left text-sm">{msg.text}</div>
                        <div className="text-xs text-muted-foreground mt-1.5 text-right">
                          {new Date(msg.timestamp).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                        </div>
                      </div>
                    </div>
                  );
                }

                if (msg.role === "system") {
                  const isFileMsg = msg.id.startsWith("file-");
                  const isA2uiMsg = msg.id.startsWith("a2ui-");
                  return (
                    <div key={msg.id} className={isFileMsg || isA2uiMsg ? "flex gap-2 items-start animate-fadeIn" : "flex justify-center animate-fadeIn"}>
                      {isA2uiMsg ? (
                        <div className="max-w-[75%] min-w-[200px] cursor-pointer" onClick={() => setA2uiPanelOpen(true)}>
                          <div className="surface-2 bg-card/70 border border-border/40 rounded-2xl px-4 py-3 shadow-sm hover:bg-card/90 transition-colors">
                            <div className="office-chat-md max-w-none text-sm text-foreground">
                              <MessageContent>{msg.text}</MessageContent>
                              <p className="text-xs text-muted-foreground mt-1">Click to view dashboard</p>
                            </div>
                          </div>
                        </div>
                      ) : isFileMsg ? (
                        <div className="max-w-[75%] min-w-[200px]">
                          <div className="surface-2 bg-card/70 border border-border/40 rounded-2xl px-4 py-3 shadow-sm">
                            <div className="office-chat-md max-w-none text-sm text-foreground">
                              <MessageContent>{msg.text}</MessageContent>
                            </div>
                          </div>
                        </div>
                      ) : (
                        <span className="text-xs text-muted-foreground surface-2 px-3 py-1 rounded-full ring-1 ring-inset ring-border/20">
                          {msg.text}
                        </span>
                      )}
                    </div>
                  );
                }

                // Agent message
                return (
                  <div key={msg.id} className="flex gap-2 items-start animate-fadeIn">
                    <div className="size-8 rounded-full flex items-center justify-center text-sm flex-shrink-0"
                      style={{ background: getAgentColor(msg.agentName || "").bg }}>
                      {msg.agentEmoji ? <span>{msg.agentEmoji}</span> : <Bot className="size-4" style={{ color: getAgentColor(msg.agentName || "").text }} />}
                    </div>
                    <div className="max-w-[75%] min-w-[200px]">
                      <p className="text-sm font-medium mb-1" style={{ color: getAgentColor(msg.agentName || "").text }}>
                        {msg.agentName || "Agent"}
                      </p>
                      <div className="surface-2 bg-card/70 border border-border/40 rounded-2xl rounded-tl-sm px-4 py-3 shadow-sm">
                        {msg.text ? (
                          <div className="office-chat-md max-w-none text-sm text-foreground">
                            <MessageContent>{msg.text}</MessageContent>
                          </div>
                        ) : (
                          <p className="text-sm text-muted-foreground italic">Generating response...</p>
                        )}
                        <p className="text-xs text-muted-foreground/60 mt-1.5">
                          {new Date(msg.timestamp).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                        </p>
                      </div>
                    </div>
                  </div>
                );
              })}

              {/* Typing indicator */}
              {isProcessing && !messages.some((m) => m.id.startsWith("typing-")) && (
                <div className="flex gap-2 items-start">
                  <div className="size-8 rounded-full surface-2 flex items-center justify-center ring-1 ring-inset ring-white/10 shadow-sm">
                    <Loader2 className="size-4 animate-spin text-muted-foreground" />
                  </div>
                  <div className="surface-2 bg-card/70 border border-border/40 rounded-2xl rounded-tl-sm px-4 py-2.5 shadow-sm">
                    <div className="flex gap-1.5">
                      <div className="w-2 h-2 bg-muted-foreground/40 rounded-full animate-bounce" />
                      <div className="w-2 h-2 bg-muted-foreground/40 rounded-full animate-bounce" style={{ animationDelay: "0.1s" }} />
                      <div className="w-2 h-2 bg-muted-foreground/40 rounded-full animate-bounce" style={{ animationDelay: "0.2s" }} />
                    </div>
                  </div>
                </div>
              )}

              <div ref={messagesEndRef} />
            </div>
          </div>

          {/* Input */}
          <div className="border-t border-border/40 py-4 flex-shrink-0 px-4 md:px-8 lg:px-8">
            <div className="max-w-4xl mx-auto">
              {/* Pending-attachment chips (above the input row) */}
              {pendingAttachments.length > 0 && (
                <div className="flex flex-wrap gap-1.5 mb-2">
                  {pendingAttachments.map((file, i) => (
                    <div
                      key={`${file.name}-${i}`}
                      className="flex items-center gap-1.5 text-xs px-2 py-1 rounded-md bg-muted/60 border border-border text-foreground"
                      title={`${file.name} (${Math.max(1, Math.round(file.size / 1024))} KB)`}
                    >
                      <Paperclip className="size-3 text-muted-foreground" />
                      <span className="truncate max-w-[200px]">{file.name}</span>
                      <button
                        onClick={() =>
                          setPendingAttachments((prev) =>
                            prev.filter((_, idx) => idx !== i),
                          )
                        }
                        className="text-muted-foreground hover:text-destructive transition-colors"
                        title="Remove"
                        disabled={isUploading || isProcessing}
                      >
                        <X className="size-3" />
                      </button>
                    </div>
                  ))}
                </div>
              )}

              <div className="flex gap-2 items-end">
                {/* Hidden file input â€” opened by paperclip button */}
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  className="hidden"
                  onChange={(e) => {
                    if (!e.target.files) return;
                    const picked = Array.from(e.target.files);
                    setPendingAttachments((prev) => [...prev, ...picked]);
                    // Reset so picking the same file again still fires onChange
                    e.target.value = "";
                  }}
                />
                <Button
                  onClick={() => fileInputRef.current?.click()}
                  variant="ghost"
                  size="icon"
                  className="h-[44px] w-[44px] flex-shrink-0"
                  title="Attach file(s)"
                  disabled={isProcessing || isUploading}
                >
                  <Paperclip className="size-4" />
                </Button>
                <Textarea
                  ref={inputRef}
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={handleKeyDown}
                  placeholder={
                    office.agents.length === 1
                      ? `Message ${getAgentDisplayName(office.agents[0])}...`
                      : "Message the team â€” use @ to address an agent"
                  }
                  className="flex-1 min-h-[44px] max-h-[120px] resize-none surface-2 border-border/40 focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px]"
                  rows={1}
                  disabled={isProcessing}
                />
                <Button
                  onClick={handleSend}
                  disabled={
                    (!input.trim() && pendingAttachments.length === 0) ||
                    isProcessing ||
                    isUploading
                  }
                  className="h-[44px] w-[44px] bg-primary hover:bg-primary/90"
                  size="icon"
                  title={isUploading ? "Uploading..." : "Send"}
                >
                  {isUploading ? (
                    <Loader2 className="size-4 animate-spin" />
                  ) : (
                    <Send className="size-4" />
                  )}
                </Button>
              </div>
            </div>
          </div>

          {/* Thought Stream â€” bottom overlay */}
          <ThoughtStream
            entries={thoughtEntries}
            active={isProcessing}
            maxLines={6}
          />

          {/* â”€â”€ PDF Viewer Overlay â”€â”€ */}
          {pdfUrl && (
            <div className="absolute inset-0 z-modal surface-floating bg-background/90 flex flex-col">
              <div className="flex items-center justify-between px-4 py-2 border-b border-border/40 flex-shrink-0">
                <span className="text-sm font-medium text-foreground flex items-center gap-2">
                  <FileText className="size-4" />
                  PDF Preview
                </span>
                <Button variant="ghost" size="icon" className="size-8" onClick={() => setPdfUrl(null)}>
                  <X className="size-4" />
                </Button>
              </div>
              <div className="flex-1 p-2 min-h-0">
                <PdfViewer url={pdfUrl} />
              </div>
            </div>
          )}

          {/* â”€â”€ A2UI Dashboard Panel â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
              Fully opaque background (was bg-background/90 which let the
              agent-pills row bleed through and overlap the dashboard header).
              Dashboard title is now derived from A2UI createSurface.title /
              theme.agentDisplayName when available, falling back to a clean
              "Agent Dashboard" label â€” never expose raw `surface-mogogm9ti`. */}
          {a2uiPanelOpen && a2uiMessages.length > 0 && (() => {
            // Derive a friendly title from the A2UI message stream.
            let friendlyTitle = "";
            for (const m of a2uiMessages) {
              const msgAny = m as any;
              if (msgAny.createSurface) {
                const cs = msgAny.createSurface;
                if (typeof cs.title === "string" && cs.title.trim()) {
                  friendlyTitle = cs.title.trim();
                  break;
                }
                if (cs.theme?.agentDisplayName) {
                  friendlyTitle = String(cs.theme.agentDisplayName);
                  break;
                }
              }
            }
            const headerLabel = friendlyTitle || "Agent Dashboard";
            return (
              <div className="absolute inset-0 z-modal bg-background flex flex-col">
                <div className="flex items-center justify-between px-4 py-2 border-b border-border/40 flex-shrink-0 bg-background">
                  <span className="text-sm font-medium text-foreground flex items-center gap-2 min-w-0">
                    <Activity className="size-4 flex-shrink-0" />
                    <span className="truncate">{headerLabel}</span>
                    <span className="text-xs text-muted-foreground/50 bg-muted/50 border border-border/50 px-1.5 py-0.5 rounded flex-shrink-0">
                      A2UI v0.9
                    </span>
                  </span>
                  <Button variant="ghost" size="icon" className="size-8" onClick={() => setA2uiPanelOpen(false)}>
                    <X className="size-4" />
                  </Button>
                </div>
                <div className="flex-1 overflow-auto p-4 bg-muted/30">
                  <DirectA2UIForm
                    messages={a2uiMessages}
                    surfaceId={a2uiSurfaceId}
                  />
                </div>
              </div>
            );
          })()}

          {/* â”€â”€ Approval Dialog Overlay â”€â”€ */}
          {pendingApproval && (
            <div className="absolute inset-0 z-notification bg-black/50 flex items-center justify-center">
              <div className="surface-floating bg-card/80 border border-border/40 rounded-2xl shadow-2xl max-w-md w-full mx-4 overflow-hidden ring-1 ring-inset ring-white/10 animate-scaleIn">
                <div className={`px-6 py-4 border-b border-border/20 ${
                  pendingApproval.risk_level === "high" ? "bg-destructive/10" :
                  pendingApproval.risk_level === "medium" ? "bg-[var(--color-warning-light)]/10" :
                  "bg-[var(--color-success-light)]/10"
                }`}>
                  <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
                    {pendingApproval.risk_level === "high" ? <ShieldAlert className="size-4 text-destructive" /> :
                     pendingApproval.risk_level === "medium" ? <ShieldMinus className="size-4 text-[var(--color-warning-light)]" /> : <ShieldCheck className="size-4 text-[var(--color-success-light)]" />}
                    Approval Required
                  </h3>
                  <span className="text-xs text-muted-foreground uppercase tracking-wider font-medium">
                    {pendingApproval.risk_level} risk
                  </span>
                </div>
                <div className="px-6 py-4 space-y-3">
                  <p className="text-sm text-foreground">{pendingApproval.action_description}</p>
                  {pendingApproval.command && (
                    <pre className="text-xs surface-2 px-3 py-2 overflow-x-auto text-muted-foreground font-mono border border-border/20">
                      {pendingApproval.command}
                    </pre>
                  )}
                </div>
                <div className="px-6 py-4 border-t border-border/30 flex gap-3 justify-end">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => handleApprovalResponse("deny")}
                  >
                    Deny
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => handleApprovalResponse("always")}
                    title="Approve and remember for future similar commands"
                  >
                    Always Allow
                  </Button>
                  <Button
                    size="sm"
                    className={
                      pendingApproval.risk_level === "high"
                        ? "bg-destructive hover:bg-destructive/90 text-white"
                        : "bg-primary hover:bg-primary/90"
                    }
                    onClick={() => handleApprovalResponse("allow-once")}
                  >
                    Approve
                  </Button>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* â”€â”€ Workbench slide-over (matches AgentForm modal pattern) â”€â”€
            Was an inline 320px flex column; now a right-anchored full-height
            overlay with backdrop scrim, max-w-2xl (672px). Same UX as
            "Edit Agent" â€” click backdrop or close button to dismiss. */}
        {sidebarOpen && (
          <>
            {/* Backdrop scrim â€” click to close */}
            <div
              className="fixed inset-0 bg-black/40 z-[55] cursor-pointer animate-fadeIn"
              onClick={() => setSidebarOpen(false)}
              aria-hidden="true"
            />
            {/* Slide-over panel */}
            <div
              className="fixed right-0 top-0 h-full w-full max-w-2xl z-[60] flex flex-col overflow-hidden bg-background border-l border-border shadow-[-4px_0_24px_rgba(0,0,0,0.15)] animate-slideInRight"
            >
              {/* Header bar â€” matches AgentForm header */}
              <div className="flex items-center justify-between px-5 py-3 border-b border-border/40 flex-shrink-0">
                <h2 className="text-lg font-semibold text-foreground">
                  Workbench
                  <span className="ml-2 text-xs font-normal text-muted-foreground">
                    {office.name}
                  </span>
                </h2>
                <button
                  onClick={() => setSidebarOpen(false)}
                  className="p-1.5 rounded-md hover:bg-muted/60 transition-colors text-muted-foreground hover:text-foreground"
                  title="Close (Esc)"
                  aria-label="Close workbench"
                >
                  <X className="size-5" />
                </button>
              </div>
            {/* Sidebar tab bar â€” PRIMARY tabs only (single row, no wrap).
                Aesthetic/debug tabs (Audio, Controls, Monitor) live behind
                the gear menu at the panel bottom. */}
            <div className="flex border-b border-border/40 px-1 pt-1 gap-0.5 flex-shrink-0">
              {primarySidebarTabs.map((tab) => (
                <button
                  key={tab.key}
                  onClick={() => setSidebarTab(tab.key)}
                  className={`flex-1 flex items-center justify-center gap-1 px-2 py-1.5 text-xs rounded-t-md transition-colors ${
                    sidebarTab === tab.key
                      ? "surface-2 bg-card/60 text-foreground font-medium border border-b-0 border-border/20"
                      : "text-muted-foreground hover:text-foreground hover:bg-muted/30"
                  }`}
                  title={tab.label}
                >
                  {tab.icon}
                  <span className="truncate">{tab.label}</span>
                </button>
              ))}
            </div>

            {/* Sidebar content */}
            <div className="flex-1 overflow-y-auto">
              {sidebarTab === "monitor" && deviceId && (
                <SystemMonitorPanel officeSlug={slug} deviceId={deviceId} />
              )}

              {sidebarTab === "skills" && deviceId && office && (
                <SkillsBrowserPanel officeAgentIds={office.agents} deviceId={deviceId} />
              )}

              {sidebarTab === "schedule" && deviceId && (
                <SchedulePanel
                  deviceId={deviceId}
                  officeSlug={slug}
                  agentIds={office.agents}
                />
              )}
              {sidebarTab === "checklist" && deviceId && (
                <TaskManagerPanel deviceId={deviceId} officeSlug={slug} />
              )}

              {sidebarTab === "timeline" && deviceId && (
                <MemoryTimelinePanel deviceId={deviceId} officeSlug={slug} />
              )}

              {sidebarTab === "audio" && (
                <div className="p-3 space-y-3">
                  <h3 className="text-xs font-medium uppercase tracking-wider text-muted-foreground">Audio Visualizer</h3>
                  <AudioVisualizer
                    audioLevel={audioLevel}
                    agentActive={orbState !== "idle"}
                    accentColor={accentColor}
                    height={140}
                  />
                </div>
              )}

              {sidebarTab === "controls" && (
                <WorkbenchControls
                  onOrbSettingsChange={setOrbSettings}
                />
              )}

              {sidebarTab === "files" && (
                <div className="p-4 space-y-2">
                  {(() => {
                    // Local helper: collapsible section with chevron header.
                    // Counts/labels render inline so empty sections still
                    // surface the truth ("No files") instead of disappearing.
                    const Section = ({
                      keyName, icon: Icon, label, count, children,
                    }: {
                      keyName: string;
                      icon: any;
                      label: string;
                      count?: number | null;
                      children: React.ReactNode;
                    }) => {
                      const open = !!openSections[keyName];
                      return (
                        <div className="border-b border-border/40 pb-2">
                          <button
                            onClick={() => toggleSection(keyName)}
                            className="w-full flex items-center gap-1.5 py-1.5 text-xs font-medium uppercase tracking-wider text-muted-foreground hover:text-foreground transition-colors"
                          >
                            {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
                            <Icon className="size-3.5" /> {label}
                            {typeof count === "number" && (
                              <span className="ml-auto text-[10px] font-mono text-muted-foreground/60">
                                {count}
                              </span>
                            )}
                          </button>
                          {open && <div className="mt-1.5 pl-1">{children}</div>}
                        </div>
                      );
                    };

                    // Reusable: rendered-markdown card with optional Edit button.
                    const MdSurface = ({
                      content, maxH, onEdit,
                    }: { content: string; maxH: string; onEdit?: () => void }) => (
                      <div className="space-y-1.5">
                        <div className={`bg-muted/20 rounded p-2.5 ${maxH} overflow-y-auto`}>
                          {content ? (
                            <div className="prose prose-xs dark:prose-invert max-w-none text-xs leading-relaxed">
                              <Markdown>{escapeUnknownTags(content)}</Markdown>
                            </div>
                          ) : (
                            <p className="text-xs text-muted-foreground italic">(empty)</p>
                          )}
                        </div>
                        {onEdit && (
                          <button
                            onClick={onEdit}
                            className="flex items-center gap-1 text-[10px] text-muted-foreground hover:text-primary transition-colors px-1"
                          >
                            <Pencil className="size-3" />
                            Edit
                          </button>
                        )}
                      </div>
                    );

                    return (
                      <>
                        {/* Board (formatted markdown + edit) */}
                        <Section keyName="board" icon={Edit3} label="Board"
                                 count={boardContent ? null : 0}>
                          <MdSurface
                            content={boardContent}
                            maxH="max-h-[220px]"
                            onEdit={() => setMdEditTarget("board")}
                          />
                        </Section>

                        {/* Charter (formatted markdown + edit) */}
                        <Section keyName="charter" icon={Scroll} label="Charter"
                                 count={charterContent ? null : 0}>
                          <MdSurface
                            content={charterContent}
                            maxH="max-h-[280px]"
                            onEdit={() => setMdEditTarget("charter")}
                          />
                        </Section>

                        {/* Drops */}
                        <Section keyName="drops" icon={FolderOpen} label="Drops"
                                 count={office.drops?.length ?? 0}>
                          {office.drops && office.drops.length > 0 ? (
                            <div className="space-y-1">
                              {office.drops.map((f) => (
                                <a
                                  key={f.name}
                                  href={`${API_URL}/api/offices/${deviceId}/${slug}/drops/${f.name}`}
                                  className="flex items-center gap-1.5 text-xs hover:text-foreground text-muted-foreground py-1"
                                  download
                                >
                                  <FileText className="size-3.5" />
                                  {f.name}
                                </a>
                              ))}
                            </div>
                          ) : (
                            <p className="text-xs text-muted-foreground italic">No files</p>
                          )}
                        </Section>

                        {/* Activity (log.md, last 10) */}
                        <Section keyName="activity" icon={Clock} label="Activity"
                                 count={office.log_entries?.length ?? 0}>
                          {office.log_entries && office.log_entries.length > 0 ? (
                            <div className="space-y-0.5 max-h-[260px] overflow-y-auto">
                              {office.log_entries.slice(-10).reverse().map((entry, i) => (
                                <p key={i} className="text-xs text-muted-foreground font-mono">{entry}</p>
                              ))}
                            </div>
                          ) : (
                            <p className="text-xs text-muted-foreground italic">No activity</p>
                          )}
                        </Section>

                        {/* Decisions (decisions.md) */}
                        <Section keyName="decisions" icon={Gavel} label="Decisions"
                                 count={office.decisions?.length ?? 0}>
                          {office.decisions && office.decisions.length > 0 ? (
                            <div className="space-y-0.5 max-h-[260px] overflow-y-auto">
                              {office.decisions.slice(-15).reverse().map((entry, i) => (
                                <p key={i} className="text-xs text-muted-foreground font-mono whitespace-pre-wrap">
                                  {entry}
                                </p>
                              ))}
                            </div>
                          ) : (
                            <p className="text-xs text-muted-foreground italic">No decisions logged</p>
                          )}
                        </Section>

                        {/* Handoffs (handoffs/*.json) */}
                        <Section keyName="handoffs" icon={ArrowRightLeft} label="Handoffs"
                                 count={office.handoffs?.length ?? 0}>
                          {office.handoffs && office.handoffs.length > 0 ? (
                            <div className="space-y-1.5 max-h-[280px] overflow-y-auto">
                              {office.handoffs.slice().reverse().map((h, i) => {
                                const d = h.data || {};
                                // Schema is { from, to, task, timestamp, turn } â€”
                                // backward-compat aliases preserved.
                                const from = d.from || d.from_agent || d.sender || "?";
                                const to = d.to || d.to_agent || d.receiver || "?";
                                const ts = d.timestamp || d.created_at || "";
                                const body = d.task || d.message || "";
                                const turn = d.turn;
                                return (
                                  <div key={i} className="text-xs bg-muted/20 rounded p-2">
                                    <div className="flex items-center gap-1.5 text-muted-foreground">
                                      <span className="font-mono font-medium text-foreground/80">{from}</span>
                                      <ArrowRightLeft className="size-3" />
                                      <span className="font-mono font-medium text-foreground/80">{to}</span>
                                      {typeof turn === "number" && (
                                        <span className="text-[10px] text-muted-foreground/60">
                                          Â· turn {turn}
                                        </span>
                                      )}
                                      {ts && (
                                        <span className="ml-auto text-[10px] opacity-60" title={String(ts)}>
                                          {String(ts).slice(11, 19) /* HH:MM:SS */}
                                        </span>
                                      )}
                                    </div>
                                    {body && (
                                      <p className="mt-1 text-muted-foreground/80 line-clamp-2 whitespace-pre-wrap">
                                        {String(body).slice(0, 200)}
                                      </p>
                                    )}
                                    <p className="mt-1 text-[10px] text-muted-foreground/40 font-mono truncate" title={h.name}>
                                      {h.name}
                                    </p>
                                  </div>
                                );
                              })}
                            </div>
                          ) : (
                            <p className="text-xs text-muted-foreground italic">No handoffs</p>
                          )}
                        </Section>
                      </>
                    );
                  })()}
                </div>
              )}
            </div>

            {/* â”€â”€â”€ Gear menu footer â€” secondary tabs (Monitor, Audio, Controls)
                live here so they don't crowd the primary tab strip. */}
            <div className="border-t border-border/40 px-2 py-1.5 flex-shrink-0 relative">
              <button
                onClick={() => setGearMenuOpen((o) => !o)}
                className={`w-full flex items-center justify-between px-2 py-1 rounded-md text-xs transition-colors ${
                  secondarySidebarTabs.some((t) => t.key === sidebarTab)
                    ? "bg-primary/10 text-primary"
                    : "text-muted-foreground hover:text-foreground hover:bg-muted/40"
                }`}
                title="Aesthetic / debug surfaces"
              >
                <span className="flex items-center gap-1.5">
                  <Sliders className="size-3.5" />
                  {(() => {
                    const active = secondarySidebarTabs.find((t) => t.key === sidebarTab);
                    return active ? `${active.label} (active)` : "More";
                  })()}
                </span>
                <ChevronDown className={`size-3 transition-transform ${gearMenuOpen ? "rotate-180" : ""}`} />
              </button>
              {gearMenuOpen && (
                <div
                  className="absolute bottom-full left-2 right-2 mb-1 rounded-md bg-popover border border-border shadow-lg z-50 py-1 animate-in fade-in-0 zoom-in-95 duration-100"
                  role="menu"
                >
                  {secondarySidebarTabs.map((tab) => (
                    <button
                      key={tab.key}
                      onClick={() => {
                        setSidebarTab(tab.key);
                        setGearMenuOpen(false);
                      }}
                      className={`w-full flex items-center gap-2 px-3 py-1.5 text-xs text-left transition-colors ${
                        sidebarTab === tab.key
                          ? "bg-primary/10 text-primary"
                          : "text-foreground hover:bg-muted/60"
                      }`}
                      role="menuitem"
                    >
                      {tab.icon}
                      <span>{tab.label}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
            </div>
          </>
        )}
      </div>

      {/* â”€â”€â”€ Markdown edit modal (Charter / Board) â”€â”€â”€ */}
      <MarkdownEditModal
        isOpen={mdEditTarget !== null}
        onClose={() => setMdEditTarget(null)}
        artifactName={mdEditTarget === "board" ? "Board" : "Charter"}
        filePath={
          mdEditTarget && office
            ? `office/${office.slug}/${mdEditTarget}.md`
            : undefined
        }
        initialContent={
          mdEditTarget === "board"
            ? boardContent
            : mdEditTarget === "charter"
              ? charterContent
              : ""
        }
        onSave={async (newContent) => {
          if (!mdEditTarget || !office || !deviceId) return;
          const endpoint = `${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${office.slug}/${mdEditTarget}`;
          const res = await fetch(endpoint, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ content: newContent }),
          });
          if (!res.ok) throw new Error(`Save failed: HTTP ${res.status}`);
          // Reflect in the local panel state immediately
          if (mdEditTarget === "board") setBoardContent(newContent);
          if (mdEditTarget === "charter") setCharterContent(newContent);
        }}
      />

    </div>
  );
}

/* â”€â”€ Page export â€” wraps inner component with providers â”€â”€ */

export default function OfficeChatPage() {
  return (
    <OfficeThemeProvider>
      <NotificationProvider>
        <OfficeChatInner />
      </NotificationProvider>
    </OfficeThemeProvider>
  );
}
