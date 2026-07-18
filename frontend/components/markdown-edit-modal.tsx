"use client";

/**
 * MarkdownEditModal — full-screen modal for editing markdown artifacts
 * (charter.md, board.md, etc.). Sized like AgentForm: centered, large
 * (max-w-5xl), backdrop scrim, Esc to close.
 *
 * Two view modes: Edit (raw textarea) and Preview (formatted markdown).
 * Toggle via tabs at the top. Save persists via the provided callback;
 * dirty state shown next to title; unsaved-changes guard on close.
 */

import { useEffect, useState, useRef } from "react";
import { Eye, Pencil, X, Save, Loader2 } from "lucide-react";
import Markdown from "@/components/markdown";
import { escapeUnknownTags } from "@/utils/content-cleaner";
import { cn } from "@/lib/utils";

interface MarkdownEditModalProps {
  isOpen: boolean;
  onClose: () => void;
  /** What the user is editing — used for the modal title. */
  artifactName: string;          // e.g. "Charter", "Board"
  /** Where the artifact lives — shown as a subtitle for context. */
  filePath?: string;             // e.g. "office/payments-origination/charter.md"
  /** Initial content. */
  initialContent: string;
  /** Save callback. Should resolve when persisted. */
  onSave: (newContent: string) => Promise<void>;
}

export default function MarkdownEditModal({
  isOpen,
  onClose,
  artifactName,
  filePath,
  initialContent,
  onSave,
}: MarkdownEditModalProps) {
  const [content, setContent] = useState(initialContent);
  const [mode, setMode] = useState<"edit" | "preview">("edit");
  const [saving, setSaving] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // Reset content when the modal opens with new initial value
  useEffect(() => {
    if (isOpen) {
      setContent(initialContent);
      setMode("edit");
    }
  }, [isOpen, initialContent]);

  // Esc to close (with unsaved-guard)
  useEffect(() => {
    if (!isOpen) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") attemptClose();
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        if (dirty) handleSave();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, content, initialContent]);

  const dirty = content !== initialContent;

  const attemptClose = () => {
    if (dirty && !confirm("You have unsaved changes. Discard them?")) return;
    onClose();
  };

  const handleSave = async () => {
    if (!dirty || saving) return;
    setSaving(true);
    try {
      await onSave(content);
      onClose();
    } catch (err) {
      console.error("Save failed:", err);
      alert("Save failed. See console for details.");
    } finally {
      setSaving(false);
    }
  };

  if (!isOpen) return null;

  return (
    <>
      {/* Backdrop scrim */}
      <div
        className="fixed inset-0 bg-black/45 z-[55] animate-fadeIn"
        onClick={attemptClose}
      />

      {/* Modal */}
      <div
        className="fixed inset-0 z-[60] flex items-center justify-center p-4 md:p-6 pointer-events-none"
        role="dialog"
        aria-modal="true"
      >
        <div
          className={cn(
            "w-full max-w-5xl h-[90vh] max-h-[90vh] flex flex-col rounded-lg shadow-2xl pointer-events-auto",
            "bg-background border border-border",
          )}
          onClick={(e) => e.stopPropagation()}
        >
          {/* Header */}
          <div className="flex items-center justify-between px-5 py-3 border-b border-border/50">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <h2 className="text-lg font-semibold text-foreground tracking-tight">
                  Edit {artifactName}
                </h2>
                {dirty && (
                  <span className="text-[10px] font-mono uppercase tracking-wider text-warn bg-warn/10 border border-warn/30 px-1.5 py-0.5 rounded">
                    Unsaved
                  </span>
                )}
              </div>
              {filePath && (
                <p className="text-xs text-muted-foreground font-mono mt-0.5 truncate">
                  {filePath}
                </p>
              )}
            </div>
            <button
              onClick={attemptClose}
              className="rounded p-1.5 hover:bg-muted/60 transition-colors text-muted-foreground hover:text-foreground"
              title="Close (Esc)"
              aria-label="Close"
            >
              <X className="size-4" />
            </button>
          </div>

          {/* Mode tabs */}
          <div className="flex border-b border-border/50 px-2 pt-1.5 gap-0.5">
            {[
              { key: "edit" as const, icon: <Pencil className="size-3.5" />, label: "Edit" },
              { key: "preview" as const, icon: <Eye className="size-3.5" />, label: "Preview" },
            ].map((tab) => (
              <button
                key={tab.key}
                onClick={() => setMode(tab.key)}
                className={cn(
                  "flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-t-md transition-colors",
                  mode === tab.key
                    ? "bg-card text-foreground font-medium border border-b-0 border-border/40"
                    : "text-muted-foreground hover:text-foreground hover:bg-muted/30",
                )}
              >
                {tab.icon}
                {tab.label}
              </button>
            ))}
          </div>

          {/* Body */}
          <div className="flex-1 overflow-hidden flex flex-col bg-card">
            {mode === "edit" ? (
              <textarea
                ref={textareaRef}
                value={content}
                onChange={(e) => setContent(e.target.value)}
                spellCheck={false}
                className={cn(
                  "flex-1 w-full p-5 bg-transparent text-sm font-mono leading-relaxed",
                  "resize-none focus:outline-none text-foreground",
                  "placeholder:text-muted-foreground/40",
                )}
                placeholder={`# ${artifactName}\n\nStart writing markdown...`}
              />
            ) : (
              <div className="flex-1 overflow-y-auto p-5">
                <div className="prose prose-sm dark:prose-invert max-w-none">
                  <Markdown>{escapeUnknownTags(content || `*(empty — switch to Edit and write some markdown)*`)}</Markdown>
                </div>
              </div>
            )}
          </div>

          {/* Footer */}
          <div className="flex items-center justify-between px-5 py-3 border-t border-border/50 bg-card/40">
            <div className="text-xs text-muted-foreground">
              <kbd className="px-1.5 py-0.5 rounded bg-muted text-[10px] font-mono mr-1">Esc</kbd>
              close
              <span className="mx-2">·</span>
              <kbd className="px-1.5 py-0.5 rounded bg-muted text-[10px] font-mono mr-1">⌘ S</kbd>
              save
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={attemptClose}
                className="px-3 py-1.5 text-xs rounded border border-border hover:bg-muted/60 transition-colors text-foreground"
              >
                Cancel
              </button>
              <button
                onClick={handleSave}
                disabled={!dirty || saving}
                className={cn(
                  "px-4 py-1.5 text-xs rounded font-medium transition-colors flex items-center gap-1.5",
                  "bg-primary text-primary-foreground hover:bg-primary/90",
                  "disabled:opacity-40 disabled:cursor-not-allowed",
                )}
              >
                {saving ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Save className="size-3.5" />
                )}
                {saving ? "Saving..." : "Save"}
              </button>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
