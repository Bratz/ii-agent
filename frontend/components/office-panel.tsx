"use client";

/**
 * OfficePanel — Shared workspace management for multi-agent collaboration.
 *
 * Slide-out panel for creating/managing offices, viewing shared files,
 * editing the board, and monitoring agent activity within an office.
 */

import { useState, useEffect, useCallback } from "react";
import { useRouter } from "next/navigation";
import {
  X, Building2, Plus, FileText, FolderOpen, Clock, ArrowRightLeft,
  Download, Trash2, Save, ChevronRight, Users, Edit3, MessageCircle,
  Scale, ClipboardList, Loader2,
} from "lucide-react";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Textarea } from "./ui/textarea";
import { Label } from "./ui/label";
import { AgentPill } from "@/components/agent-pill";
import { AgentAvatar } from "@/components/inter-agent-thread";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter,
  DialogHeader, DialogTitle,
} from "./ui/dialog";
import { useDeviceId } from "@/hooks/use-device-id";
import { toast } from "sonner";
import Markdown from "@/components/markdown";
import { Eye, Pencil } from "lucide-react";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

interface Office {
  name: string;
  slug: string;
  created_at: string;
  owner_device_id: string;
  agents: string[];
  description: string;
  drops_count?: number;
  log_entries?: number;
  drops?: { name: string; size: number; modified: number }[];
  handoffs?: { name: string; data: any }[];
  log_entry_list?: string[];
}

interface AgentInfo {
  id: string;
  name: string;
  identity?: { emoji?: string };
}

interface OfficePanelProps {
  isOpen: boolean;
  onClose: () => void;
  /**
   * Initial panel mode:
   *   - "list"   (default) shows the office list inside the panel
   *   - "create" jumps straight to the new-office form
   *   - "detail" opens the office identified by `initialOfficeSlug`
   *              directly to its detail view (charter/board/decisions/etc.)
   * The "create" and "detail" modes exist because the new full-page
   * Office List view in main owns the list-browse UX; the panel is now
   * used only for the create form and the office-detail editor.
   */
  initialMode?: "list" | "create" | "detail";
  /** Required when initialMode="detail". Slug of the office to open. */
  initialOfficeSlug?: string;
}

export function OfficePanel({
  isOpen,
  onClose,
  initialMode = "list",
  initialOfficeSlug,
}: OfficePanelProps) {
  const router = useRouter();
  const { deviceId } = useDeviceId();
  const [offices, setOffices] = useState<Office[]>([]);
  const [agents, setAgents] = useState<AgentInfo[]>([]);
  const [selectedOffice, setSelectedOffice] = useState<Office | null>(null);
  const [isCreating, setIsCreating] = useState(initialMode === "create");

  // Sync `isCreating` with `initialMode` when the panel is (re)opened.
  // Without this, opening with `initialMode="create"` after a previous
  // close-then-reopen would keep the stale internal state.
  useEffect(() => {
    if (isOpen) setIsCreating(initialMode === "create");
  }, [isOpen, initialMode]);

  // Auto-open the targeted office when initialMode="detail". Waits for
  // the offices list to load (so we can find the office by slug), then
  // calls openOffice() which fetches the full detail payload and
  // populates charter/board/decisions/etc.
  useEffect(() => {
    if (!isOpen || initialMode !== "detail" || !initialOfficeSlug) return;
    if (selectedOffice && selectedOffice.slug === initialOfficeSlug) return;
    const target = offices.find((o) => o.slug === initialOfficeSlug);
    if (target) {
      openOffice(target);
    }
    // openOffice is defined later in the component; intentionally not in
    // the dep array to avoid re-firing when its identity changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, initialMode, initialOfficeSlug, offices]);
  const [isLoading, setIsLoading] = useState(false);

  // Create office form
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newAgents, setNewAgents] = useState<Set<string>>(new Set());

  // Board editing
  const [boardContent, setBoardContent] = useState("");
  const [boardDirty, setBoardDirty] = useState(false);

  // Charter editing
  const [charterContent, setCharterContent] = useState("");
  const [charterDirty, setCharterDirty] = useState(false);

  // Decisions
  const [decisions, setDecisions] = useState<string[]>([]);

  // Edit vs Preview toggle for board and charter
  const [charterEditMode, setCharterEditMode] = useState(false);
  const [boardEditMode, setBoardEditMode] = useState(false);

  // Active tab in office detail view
  const [activeTab, setActiveTab] = useState<"charter" | "board" | "decisions" | "handoffs" | "drops">("charter");
  const [deleteConfirmSlug, setDeleteConfirmSlug] = useState<string | null>(null);
  const [isDetailLoading, setIsDetailLoading] = useState(false);

  const loadOffices = useCallback(async () => {
    if (!deviceId) return;
    setIsLoading(true);
    try {
      const res = await fetch(`${API_URL}/api/offices?device_id=${encodeURIComponent(deviceId)}`);
      if (res.ok) {
        const data = await res.json();
        setOffices(data.offices || []);
      }
    } catch { /* ignore */ } finally { setIsLoading(false); }
  }, [deviceId]);

  const loadAgents = useCallback(async () => {
    if (!deviceId) return;
    try {
      const res = await fetch(`${API_URL}/api/agents?owner_id=${encodeURIComponent(deviceId)}`);
      if (res.ok) {
        const data = await res.json();
        const list = data.agents || data || [];
        setAgents(list.map((a: any) => ({ id: a.id, name: a.name, identity: a.identity })));
      }
    } catch { /* ignore */ }
  }, [deviceId]);

  useEffect(() => {
    if (isOpen) {
      loadOffices();
      loadAgents();
    }
  }, [isOpen, loadOffices, loadAgents]);

  // Refresh office data (drops, handoffs, decisions, log)
  const refreshOfficeData = useCallback(() => {
    if (!selectedOffice || !deviceId) return;
    fetch(`${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${selectedOffice.slug}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((detail) => {
        if (detail) {
          setSelectedOffice((prev) =>
            prev ? {
              ...prev,
              drops: detail.drops || [],
              handoffs: detail.handoffs || [],
              log_entry_list: detail.log_entries || [],
            } : prev
          );
          if (detail.decisions) setDecisions(detail.decisions);
        }
      })
      .catch(() => {});
  }, [selectedOffice, deviceId]);

  // Auto-refresh when file_generated event fires (from office chat SSE)
  useEffect(() => {
    window.addEventListener("file_generated", refreshOfficeData);
    return () => window.removeEventListener("file_generated", refreshOfficeData);
  }, [refreshOfficeData]);

  const openOffice = async (office: Office) => {
    if (!deviceId) return;
    setIsDetailLoading(true);
    try {
      const res = await fetch(`${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${office.slug}`);
      if (res.ok) {
        const detail = await res.json();
        setSelectedOffice({
          ...office,
          drops: detail.drops || [],
          handoffs: detail.handoffs || [],
          log_entry_list: detail.log_entries || [],
        });
        // Load board
        const boardRes = await fetch(`${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${office.slug}/board`);
        if (boardRes.ok) {
          const boardData = await boardRes.json();
          setBoardContent(boardData.content || "");
          setBoardDirty(false);
        }
        // Load charter
        const charterRes = await fetch(`${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${office.slug}/charter`);
        if (charterRes.ok) {
          const charterData = await charterRes.json();
          setCharterContent(charterData.content || "");
          setCharterDirty(false);
        }
        // Load decisions
        const decisionsRes = await fetch(`${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${office.slug}/decisions`);
        if (decisionsRes.ok) {
          const decisionsData = await decisionsRes.json();
          setDecisions(decisionsData.entries || []);
        }
      }
    } catch {
      toast.error("Failed to load office");
    } finally {
      setIsDetailLoading(false);
    }
  };

  const createOffice = async () => {
    if (!deviceId || !newName.trim()) return;
    try {
      const res = await fetch(`${API_URL}/api/offices`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: newName.trim(),
          device_id: deviceId,
          agents: Array.from(newAgents),
          description: newDesc.trim(),
        }),
      });
      if (res.ok) {
        toast.success(`Office "${newName}" created`);
        setIsCreating(false);
        setNewName("");
        setNewDesc("");
        setNewAgents(new Set());
        loadOffices();
      } else {
        const err = await res.json();
        toast.error(err.detail || "Failed to create office");
      }
    } catch {
      toast.error("Failed to create office");
    }
  };

  const deleteOffice = async (slug: string) => {
    if (!deviceId) return;
    try {
      await fetch(`${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${slug}`, { method: "DELETE" });
      toast.success("Office deleted");
      setSelectedOffice(null);
      setDeleteConfirmSlug(null);
      loadOffices();
    } catch {
      toast.error("Failed to delete");
    }
  };

  const saveBoard = async () => {
    if (!deviceId || !selectedOffice) return;
    try {
      await fetch(`${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${selectedOffice.slug}/board`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content: boardContent }),
      });
      setBoardDirty(false);
      toast.success("Board saved");
    } catch {
      toast.error("Failed to save board");
    }
  };

  const saveCharter = async () => {
    if (!deviceId || !selectedOffice) return;
    try {
      await fetch(`${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${selectedOffice.slug}/charter`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content: charterContent }),
      });
      setCharterDirty(false);
      toast.success("Charter saved");
    } catch {
      toast.error("Failed to save charter");
    }
  };

  const toggleAgent = (agentId: string) => {
    setNewAgents((prev) => {
      const next = new Set(prev);
      if (next.has(agentId)) next.delete(agentId);
      else next.add(agentId);
      return next;
    });
  };

  // Office panel pills already render a colored avatar circle per agent — the
  // role emoji becomes redundant visual noise, so omit it from the displayed
  // pill label here. (Other surfaces that want the emoji can compose it
  // themselves.)
  const getAgentName = (agentId: string) => {
    const a = agents.find((ag) => ag.id === agentId);
    return a ? a.name : agentId.slice(0, 8);
  };

  if (!isOpen) return null;

  return (
    <>
      {/* Backdrop — body scrim. Heavier opacity (55%) so the page behind
          recedes properly while the panel is open. The previous 30% scrim
          let the office grid + top toolbar bleed through and competed
          with the panel content for attention. */}
      <div className="fixed inset-0 bg-black/45 z-[55] animate-fadeIn" onClick={onClose} />

      {/* Panel — opaque surface-floating with hairline border. The previous
          translucent glass fill caused readability issues on dense Board
          markdown / decisions log content; flat surfaces with a dim
          backdrop work better for bank-staff density. */}
      <div
        className="fixed right-0 top-0 h-full w-full max-w-2xl z-[60] overflow-y-auto surface-floating border-l border-border-2 shadow-2xl animate-slideInRight"
      >
        <div className="p-6">
          {/* Header */}
          <div className="flex items-center justify-between mb-6">
            <div className="flex items-center gap-2">
              <Building2 className="size-5 text-foreground" />
              <h2 className="text-xl font-semibold text-foreground tracking-tight">
                {selectedOffice ? selectedOffice.name : "Offices"}
              </h2>
            </div>
            <div className="flex items-center gap-1">
              {selectedOffice && (
                <Button variant="ghost" size="icon" onClick={() => setSelectedOffice(null)} className="rounded-full hover:bg-muted/50">
                  <ChevronRight className="size-4 rotate-180" />
                </Button>
              )}
              <Button variant="ghost" size="icon" onClick={onClose} className="rounded-full hover:bg-muted/50">
                <X className="size-4" />
              </Button>
            </div>
          </div>

          {/* ── Office Detail View ── */}
          {selectedOffice ? (
            <div className="space-y-4">
              {isDetailLoading && (
                <div className="flex items-center justify-center py-8">
                  <Loader2 className="size-5 animate-spin text-muted-foreground" />
                </div>
              )}
              {/* Agent Pills */}
              <div className="flex flex-wrap gap-1.5">
                {selectedOffice.agents.map((aid) => (
                  <AgentPill key={aid} name={getAgentName(aid)} size="sm" />
                ))}
              </div>

              {/* Tab Bar */}
              <div className="flex gap-0.5 border-b border-border/40 pb-0.5 overflow-x-auto">
                {[
                  { key: "charter" as const, icon: <FileText className="size-3.5" />, label: "Charter" },
                  { key: "board" as const, icon: <ClipboardList className="size-3.5" />, label: "Board" },
                  { key: "decisions" as const, icon: <Scale className="size-3.5" />, label: "Decisions" },
                  { key: "handoffs" as const, icon: <ArrowRightLeft className="size-3.5" />, label: "Handoffs" },
                  { key: "drops" as const, icon: <FolderOpen className="size-3.5" />, label: selectedOffice.agents.length === 1 ? "Outbox" : "Drops" },
                ].map((tab) => (
                  <button
                    key={tab.key}
                    onClick={() => {
                      setActiveTab(tab.key);
                      // Refresh data when switching to dynamic tabs
                      if (["drops", "handoffs", "decisions"].includes(tab.key)) refreshOfficeData();
                    }}
                    className={`flex items-center gap-1 px-2.5 py-1.5 text-xs rounded-t-md transition-colors whitespace-nowrap ${
                      activeTab === tab.key
                        ? "surface-2 bg-card/60 text-foreground font-medium border-b-2 border-foreground/30"
                        : "text-muted-foreground hover:text-foreground hover:bg-muted/20"
                    }`}
                  >
                    {tab.icon}
                    <span>{tab.label}</span>
                  </button>
                ))}
              </div>

              {/* Tab Content */}

              {/* 📜 Charter — Team operating document */}
              {activeTab === "charter" && (
                <div className="animate-fadeIn">
                  <div className="flex items-center justify-between mb-2">
                    <p className="text-xs text-muted-foreground leading-relaxed">Team roster, roles, norms, and cadence. Agents read this before every task.</p>
                    <div className="flex items-center gap-1.5 flex-shrink-0 ml-3">
                      <Button
                        size="sm" variant={charterEditMode ? "ghost" : "outline"}
                        onClick={() => setCharterEditMode(!charterEditMode)}
                        className="h-7 text-xs"
                        title={charterEditMode ? "Preview" : "Edit"}
                      >
                        {charterEditMode ? <><Eye className="size-3 mr-1" /> Preview</> : <><Pencil className="size-3 mr-1" /> Edit</>}
                      </Button>
                      {charterDirty && (
                        <Button size="sm" variant="outline" onClick={saveCharter} className="h-7 text-xs">
                          <Save className="size-3 mr-1" /> Save
                        </Button>
                      )}
                    </div>
                  </div>
                  {charterEditMode ? (
                    <Textarea
                      value={charterContent}
                      onChange={(e) => { setCharterContent(e.target.value); setCharterDirty(true); }}
                      className="surface-2 min-h-[250px] resize-y font-mono text-sm leading-relaxed"
                      rows={12}
                    />
                  ) : (
                    <div className="surface-2 rounded p-4 min-h-[250px] max-h-[400px] overflow-y-auto">
                      <div className="office-chat-md text-sm">
                        <Markdown>{charterContent || "*No charter yet — click Edit to add one.*"}</Markdown>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* 📋 Board — Current priorities (whiteboard) */}
              {activeTab === "board" && (
                <div className="animate-fadeIn">
                  <div className="flex items-center justify-between mb-2">
                    <p className="text-xs text-muted-foreground leading-relaxed">Current priorities and status. Changes frequently.</p>
                    <div className="flex items-center gap-1.5 flex-shrink-0 ml-3">
                      <Button
                        size="sm" variant={boardEditMode ? "ghost" : "outline"}
                        onClick={() => setBoardEditMode(!boardEditMode)}
                        className="h-7 text-xs"
                        title={boardEditMode ? "Preview" : "Edit"}
                      >
                        {boardEditMode ? <><Eye className="size-3 mr-1" /> Preview</> : <><Pencil className="size-3 mr-1" /> Edit</>}
                      </Button>
                      {boardDirty && (
                        <Button size="sm" variant="outline" onClick={saveBoard} className="h-7 text-xs">
                          <Save className="size-3 mr-1" /> Save
                        </Button>
                      )}
                    </div>
                  </div>
                  {boardEditMode ? (
                    <Textarea
                      value={boardContent}
                      onChange={(e) => { setBoardContent(e.target.value); setBoardDirty(true); }}
                      className="surface-2 min-h-[200px] resize-y font-mono text-sm leading-relaxed"
                      rows={8}
                    />
                  ) : (
                    <div className="surface-2 rounded p-4 min-h-[200px] max-h-[400px] overflow-y-auto">
                      <div className="office-chat-md text-sm">
                        <Markdown>{boardContent || "*No board content yet — click Edit to add priorities.*"}</Markdown>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* ⚖️ Decisions — Append-only decision journal */}
              {activeTab === "decisions" && (
                <div className="animate-fadeIn">
                  <p className="text-xs text-muted-foreground mb-2 leading-relaxed">Permanent record of team decisions. Append-only — never delete.</p>
                  {decisions.length > 0 ? (
                    <div className="space-y-1.5 max-h-[300px] overflow-y-auto scrollbar-thin">
                      {decisions.slice().reverse().map((entry, i) => (
                        <div key={i} className="text-xs text-muted-foreground py-1.5 px-2.5 rounded surface-2 font-mono leading-relaxed">{entry}</div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-sm text-muted-foreground italic py-8 text-center">No decisions recorded yet</p>
                  )}
                </div>
              )}

              {/* 🤝 Handoffs — Pickup counter */}
              {activeTab === "handoffs" && (
                <div className="animate-fadeIn">
                  <p className="text-xs text-muted-foreground mb-2 leading-relaxed">Structured work items passed between agents.</p>
                  {selectedOffice.handoffs && selectedOffice.handoffs.length > 0 ? (
                    <div className="space-y-2">
                      {selectedOffice.handoffs.map((h, i) => (
                        <div key={i} className="py-2.5 px-3  surface-2">
                          <div className="text-sm font-medium">{h.name}</div>
                          {h.data && (
                            <div className="mt-1.5 text-xs text-muted-foreground leading-relaxed">
                              {h.data.from && <span>From: <strong>{h.data.from}</strong></span>}
                              {h.data.to && <span> → To: <strong>{h.data.to}</strong></span>}
                              {h.data.task && <div className="mt-1">{h.data.task}</div>}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-sm text-muted-foreground italic py-8 text-center">No handoffs pending</p>
                  )}
                </div>
              )}

              {/* 📁 Drops — Filing cabinet */}
              {activeTab === "drops" && (
                <div className="animate-fadeIn">
                  <p className="text-xs text-muted-foreground mb-2 leading-relaxed">Shared reports, PDFs, and artifacts accessible to all agents.</p>
                  {selectedOffice.drops && selectedOffice.drops.length > 0 ? (
                    <div className="space-y-1.5">
                      {selectedOffice.drops.map((f) => (
                        <div key={f.name} className="flex items-center justify-between py-2 px-3 rounded surface-2 text-sm">
                          <span className="flex items-center gap-2 min-w-0">
                            <FileText className="size-3.5 text-muted-foreground flex-shrink-0" />
                            <span className="truncate">{f.name}</span>
                            <span className="text-xs text-muted-foreground flex-shrink-0">({Math.round(f.size / 1024)}KB)</span>
                          </span>
                          <a
                            href={`${API_URL}/api/offices/${deviceId}/${selectedOffice.slug}/drops/${f.name}`}
                            className="text-muted-foreground hover:text-foreground transition-colors ml-2 flex-shrink-0"
                            download
                          >
                            <Download className="size-3.5" />
                          </a>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-sm text-muted-foreground italic py-8 text-center">No files yet</p>
                  )}
                </div>
              )}

              {/* Activity Log (always visible at bottom) */}
              <div className="border-t border-border/40 pt-4 mt-4">
                <Label className="flex items-center gap-1.5 text-xs uppercase tracking-wider text-muted-foreground mb-2">
                  <Clock className="size-3.5" /> Recent Activity
                </Label>
                {selectedOffice.log_entry_list && selectedOffice.log_entry_list.length > 0 ? (
                  <div className="space-y-0.5 max-h-[140px] overflow-y-auto scrollbar-thin">
                    {selectedOffice.log_entry_list.slice().reverse().map((entry, i) => (
                      <div key={i} className="text-xs text-muted-foreground py-0.5 font-mono leading-relaxed">{entry}</div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-muted-foreground italic">No activity yet</p>
                )}
              </div>

              {/* Actions */}
              <div className="flex items-center gap-2 mt-4 pt-4 border-t border-border/40">
                <Button
                  onClick={() => { router.push(`/office/${selectedOffice.slug}`); onClose(); }}
                  className="flex-1 bg-primary hover:bg-primary/90 font-medium"
                >
                  <MessageCircle className="size-4 mr-1.5" /> Open Chat
                </Button>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => setDeleteConfirmSlug(selectedOffice.slug)}
                  className="text-destructive-foreground hover:text-destructive hover:bg-destructive/10 flex-shrink-0"
                  title="Delete Office"
                >
                  <Trash2 className="size-4" />
                </Button>
              </div>
            </div>
          ) : isCreating ? (
            /* ── Create Office Form ── */
            <div className="space-y-5 animate-fadeIn">
              <div className="space-y-2">
                <Label className="text-sm font-medium">Office Name</Label>
                <Input
                  placeholder="e.g. Banking Ops, DevOps Hub"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  className="surface-2"
                />
              </div>
              <div className="space-y-2">
                <Label className="text-sm font-medium">Description</Label>
                <Input
                  placeholder="What this office is for..."
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  className="surface-2"
                />
              </div>
              <div className="space-y-2">
                <Label className="text-sm font-medium">Agents</Label>
                <div className="space-y-1 surface-2 p-2">
                  {agents.map((a) => (
                    <label key={a.id} className="flex items-center gap-2.5 text-sm cursor-pointer hover:bg-muted/20 px-2 py-1.5 rounded transition-colors">
                      <input
                        type="checkbox"
                        checked={newAgents.has(a.id)}
                        onChange={() => toggleAgent(a.id)}
                        className="rounded border-border"
                      />
                      <span className="inline-flex items-center gap-1.5">
                        <AgentAvatar name={a.name} emoji={a.identity?.emoji} size="sm" />
                        {a.name}
                      </span>
                    </label>
                  ))}
                </div>
              </div>
              <div className="flex gap-2 pt-2">
                <Button variant="ghost" onClick={() => setIsCreating(false)} className="flex-1">Cancel</Button>
                <Button onClick={createOffice} disabled={!newName.trim()} className="flex-1 bg-primary hover:bg-primary/90 font-medium">
                  Create Office
                </Button>
              </div>
            </div>
          ) : (
            /* ── Office List ── */
            <div className="space-y-3">
              <p className="text-sm text-muted-foreground leading-relaxed">
                Offices are shared workspaces where agents collaborate through shared files and direct messaging.
              </p>

              {offices.length > 0 ? (
                offices.map((o) => (
                  <div
                    key={o.slug}
                    className="surface-2 p-3.5 cursor-pointer hover:bg-muted/20 transition-all group"
                    onClick={() => openOffice(o)}
                  >
                    <div className="flex items-center justify-between mb-1.5">
                      <span className="font-medium text-sm tracking-tight">{o.name}</span>
                      <ChevronRight className="size-4 text-muted-foreground group-hover:translate-x-0.5 transition-transform" />
                    </div>
                    <div className="flex flex-wrap gap-1.5 mb-2">
                      {o.agents.map((aid) => (
                        <AgentPill key={aid} name={getAgentName(aid)} size="sm" />
                      ))}
                    </div>
                    <div className="flex items-center justify-between mt-1.5">
                      {/* Lift contrast vs muted-foreground so card metadata is readable on the glass surface */}
                      <div className="flex gap-3 text-xs text-foreground/60">
                        <span className="flex items-center gap-1"><FolderOpen className="size-3" /> {o.drops_count || 0} drops</span>
                        <span className="flex items-center gap-1"><Clock className="size-3" /> {o.log_entries || 0} log entries</span>
                      </div>
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-7 text-xs px-2.5"
                        onClick={(e) => {
                          e.stopPropagation();
                          router.push(`/office/${o.slug}`);
                          onClose();
                        }}
                      >
                        <MessageCircle className="size-3 mr-1" />
                        Chat
                      </Button>
                    </div>
                  </div>
                ))
              ) : (
                <div className="text-center py-12 text-muted-foreground surface-2">
                  <Building2 className="size-12 mx-auto mb-3 opacity-30" />
                  <p className="text-base font-medium text-foreground/70">No offices yet</p>
                  <p className="text-sm mt-1">Create one to start collaborating</p>
                </div>
              )}

              <Button
                onClick={() => setIsCreating(true)}
                className="w-full bg-primary hover:bg-primary/90 font-medium"
              >
                <Plus className="size-4 mr-1.5" /> Create New Office
              </Button>
            </div>
          )}
        </div>
      </div>

      <Dialog open={!!deleteConfirmSlug} onOpenChange={(open) => !open && setDeleteConfirmSlug(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Delete this office?</DialogTitle>
            <DialogDescription>
              This will permanently delete the office and all its shared files, decisions, and activity logs.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter className="flex gap-2 sm:justify-end">
            <Button variant="outline" onClick={() => setDeleteConfirmSlug(null)}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={() => deleteConfirmSlug && deleteOffice(deleteConfirmSlug)}>
              Delete Office
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
