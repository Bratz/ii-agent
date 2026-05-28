"use client";

/**
 * Office List â€” full-width main-content view.
 *
 * Replaces the right-side <OfficePanel> slide-in for the list path. Mounted
 * by <HomeContent> when `mainView === "offices"`. Click an office â†’ navigate
 * to /office/{slug} (the office chat). New Office â†’ reuse the existing
 * OfficePanel create flow via onCreate.
 */

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Building2, Plus, ArrowLeft, Loader2, Users, FileText, MessageCircle, Trash2, Pencil } from "lucide-react";
import Cookies from "js-cookie";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

// 16-colour accent palette. Doubled from 8 to lower the
// birthday-paradox collision rate when many offices share a slug-hash.
// Each row is roughly a hue family for visual variety:
//   row 1: purples/blues   row 2: pinks/reds
//   row 3: warms (amber/orange/lime)  row 4: cools (cyan/teal/emerald)
const ACCENTS = [
  "#6366f1", "#8b5cf6", "#a855f7", "#3b82f6",
  "#ec4899", "#f43f5e", "#ef4444", "#d946ef",
  "#f59e0b", "#f97316", "#eab308", "#84cc16",
  "#06b6d4", "#14b8a6", "#10b981", "#22c55e",
];

function hashString(str: string): number {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = ((hash << 5) - hash) + str.charCodeAt(i);
    hash |= 0;
  }
  return Math.abs(hash);
}

function accentFor(key: string): string {
  return ACCENTS[hashString(key) % ACCENTS.length];
}

interface OfficeSummary {
  name: string;
  slug: string;
  description?: string;
  agents?: string[];
  drops_count?: number;
  created_at?: string;
}

interface OfficeListViewProps {
  onCreate: () => void;
  onBack: () => void;
  /**
   * View/edit an office's details (charter / board / decisions / handoffs /
   * drops). Opens the OfficePanel in detail mode for the given slug.
   */
  onView: (slug: string) => void;
}

export default function OfficeListView({ onCreate, onBack, onView }: OfficeListViewProps) {
  const router = useRouter();
  const [offices, setOffices] = useState<OfficeSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const deviceId = Cookies.get("device_id") || "";

  const fetchOffices = useCallback(async () => {
    if (!deviceId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const res = await fetch(
        `${API_URL}/api/offices?device_id=${encodeURIComponent(deviceId)}`,
      );
      if (res.ok) {
        const data = await res.json();
        setOffices(data.offices || []);
      }
    } catch (err) {
      console.error("Failed to fetch offices:", err);
    } finally {
      setLoading(false);
    }
  }, [deviceId]);

  useEffect(() => {
    fetchOffices();
  }, [fetchOffices]);

  const handleDelete = async (office: OfficeSummary) => {
    if (!confirm(`Delete office "${office.name}"? This deletes the office folder, charter, and decisions log. Cannot be undone.`)) return;
    try {
      const res = await fetch(
        `${API_URL}/api/offices/${encodeURIComponent(deviceId)}/${office.slug}`,
        { method: "DELETE" },
      );
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      await fetchOffices();
    } catch (err) {
      console.error("Failed to delete office:", err);
      alert("Failed to delete office. See console for details.");
    }
  };

  return (
    <div className="w-full max-w-6xl px-6 pt-20 pb-8 mx-auto">
      {/* Header */}
      <div className="flex items-center justify-between mb-6">
        <div className="flex items-center gap-3">
          <Button variant="ghost" size="icon" onClick={onBack} title="Back to chat">
            <ArrowLeft className="size-5" />
          </Button>
          <Building2 className="size-6 text-foreground" aria-hidden="true" />
          <h1 className="text-2xl font-semibold text-foreground tracking-tight">
            Offices
          </h1>
          <span className="text-sm text-muted-foreground ml-2">
            {offices.length} {offices.length === 1 ? "office" : "offices"}
          </span>
        </div>
        <Button onClick={onCreate} className="gap-1.5">
          <Plus className="size-4" />
          New Office
        </Button>
      </div>

      {/* Body */}
      {loading ? (
        <div className="flex justify-center py-16">
          <Loader2 className="size-8 text-muted-foreground animate-spin" />
        </div>
      ) : offices.length === 0 ? (
        <div className="text-center py-20 text-muted-foreground">
          <Building2 className="size-12 mx-auto mb-3 opacity-30" />
          <p className="text-lg font-medium mb-1">No offices yet</p>
          <p className="text-sm mb-4">
            Create an office to bring agents together for team workflows.
          </p>
          <Button onClick={onCreate} className="gap-1.5">
            <Plus className="size-4" />
            Create Office
          </Button>
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {offices.map((office) => {
            const accent = accentFor(office.slug || office.name || "");
            const agentCount = office.agents?.length || 0;
            const fileCount = office.drops_count || 0;
            return (
              <div
                key={office.slug}
                className={cn(
                  // flex-col so the action row pins to the bottom of every
                  // card regardless of description length â€” keeps the row's
                  // CTAs horizontally aligned across the grid.
                  "p-4 rounded-lg transition-all group flex flex-col",
                  "bg-card border border-border",
                  "hover:border-foreground/60 hover:ring-2 hover:ring-foreground/15 hover:shadow-lg",
                )}
              >
                <div className="flex items-start gap-3 mb-3">
                  <div
                    className="w-12 h-12 rounded-full flex items-center justify-center flex-shrink-0"
                    style={{
                      borderColor: `${accent}55`,
                      borderWidth: 1,
                      background: `linear-gradient(135deg, ${accent}26, ${accent}0A)`,
                    }}
                  >
                    <Building2 className="size-5" style={{ color: accent }} />
                  </div>
                  <div className="min-w-0 flex-1">
                    <h3 className="text-base font-semibold text-foreground truncate">
                      {office.name}
                    </h3>
                    {office.description ? (
                      <p className="text-xs text-muted-foreground line-clamp-3 leading-snug mt-0.5 min-h-[3rem]">
                        {office.description}
                      </p>
                    ) : (
                      // Reserve the same vertical space when description is
                      // empty so cards in the same row align.
                      <div className="min-h-[3rem]" aria-hidden="true" />
                    )}
                  </div>
                </div>

                {/* Spacer that grows to push the action row to the bottom */}
                <div className="flex-1" />

                {/* Stats badges (matches Agent card badge style) */}
                <div className="flex items-center gap-1.5 mb-3 flex-wrap">
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-muted/50 text-muted-foreground border border-border flex items-center gap-1">
                    <Users className="size-3" />
                    {agentCount} {agentCount === 1 ? "agent" : "agents"}
                  </span>
                  {fileCount > 0 && (
                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-primary/10 text-primary border border-primary/15 flex items-center gap-1">
                      <FileText className="size-3" />
                      {fileCount} {fileCount === 1 ? "file" : "files"}
                    </span>
                  )}
                </div>

                {/* Actions (matches Agent card action row: primary CTA +
                    view/edit + delete) */}
                <div className="flex gap-1.5">
                  <button
                    onClick={() => router.push(`/office/${office.slug}`)}
                    className={cn(
                      "flex-1 flex items-center justify-center gap-1.5 px-3 py-1.5 text-xs rounded",
                      "bg-primary/90 text-primary-foreground hover:bg-primary",
                      "border border-primary/30 transition-all cursor-pointer font-medium",
                    )}
                  >
                    <MessageCircle className="size-3.5" />
                    Open Chat
                  </button>
                  <button
                    onClick={() => onView(office.slug)}
                    className={cn(
                      "px-2 py-1.5 rounded transition-all cursor-pointer",
                      "bg-muted/30 border border-border/50",
                      "hover:bg-muted hover:border-primary/40 hover:text-primary",
                    )}
                    title="View / edit office (charter, board, decisions, handoffs)"
                  >
                    <Pencil className="size-3.5" />
                  </button>
                  <button
                    onClick={() => handleDelete(office)}
                    className={cn(
                      "px-2 py-1.5 rounded transition-all cursor-pointer",
                      "bg-muted/30 border border-border/50",
                      "hover:bg-destructive/10 hover:border-destructive/40 hover:text-destructive",
                    )}
                    title="Delete office"
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
