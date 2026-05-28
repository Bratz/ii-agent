"use client";

/**
 * FilesPanel — Slide-out drawer listing all files in the current solo-agent
 * session's workspace.
 *
 * Mirrors office-panel.tsx structurally (right-edge surface-floating drawer with
 * top/bottom gradient masks). Reads from the Layer 1 backend endpoints:
 *   GET /api/sessions/{session_id}/files?owner_id=<uuid>
 *   GET /api/sessions/{session_id}/files/{filename}?owner_id=<uuid>
 */

import { useState, useEffect, useCallback, useRef } from "react";
import {
  X,
  Folder,
  FileImage,
  FileText,
  FileSpreadsheet,
  FileCode,
  File as FileIcon,
  AlertTriangle,
  Loader2,
} from "lucide-react";
import { Button } from "./ui/button";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:9001";

interface WorkspaceFile {
  name: string;
  size: number;
  modified: string;
  mime_type: string;
  is_image: boolean;
  too_large?: boolean;
}

interface FilesListResponse {
  session_id: string;
  workspace_path: string;
  files: WorkspaceFile[];
}

interface FilesPanelProps {
  isOpen: boolean;
  onClose: () => void;
  sessionId: string | null;
  deviceId: string;
}

/* â”€â”€â”€ helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */

function formatBytes(b: number): string {
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(0)} KB`;
  return `${(b / 1024 / 1024).toFixed(1)} MB`;
}

function formatRelative(iso: string): string {
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return iso;
  const ms = Date.now() - t;
  if (ms < 60_000) return "just now";
  if (ms < 3_600_000) return `${Math.floor(ms / 60_000)} min ago`;
  if (ms < 86_400_000) return `${Math.floor(ms / 3_600_000)} hr ago`;
  return new Date(iso).toLocaleDateString();
}

function truncatePath(p: string, max = 24): string {
  if (!p) return "";
  if (p.length <= max) return p;
  return `...${p.slice(-(max - 3))}`;
}

function pickFileIcon(mime: string, name: string) {
  const ext = name.split(".").pop()?.toLowerCase() || "";
  const cls = "size-5 text-muted-foreground flex-shrink-0";
  if ((mime || "").startsWith("image/")) return <FileImage className={cls} />;
  if (ext === "txt" || ext === "md" || ext === "markdown")
    return <FileText className={cls} />;
  if (ext === "csv" || ext === "tsv" || ext === "xlsx" || ext === "xls")
    return <FileSpreadsheet className={cls} />;
  if (
    ["py", "ts", "tsx", "js", "jsx", "json", "yaml", "yml", "sh", "go", "rs", "java"].includes(
      ext
    )
  )
    return <FileCode className={cls} />;
  return <FileIcon className={cls} />;
}

/* â”€â”€â”€ component â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */

export function FilesPanel({ isOpen, onClose, sessionId, deviceId }: FilesPanelProps) {
  const [files, setFiles] = useState<WorkspaceFile[]>([]);
  const [workspacePath, setWorkspacePath] = useState<string>("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const hasLoadedOnce = useRef(false);

  const loadFiles = useCallback(async () => {
    if (!sessionId || !deviceId) return;
    // Only show the skeleton on the very first load; silent refreshes after.
    if (!hasLoadedOnce.current) setIsLoading(true);
    setError(null);
    try {
      const res = await fetch(
        `${API_URL}/api/sessions/${encodeURIComponent(sessionId)}/files?owner_id=${encodeURIComponent(
          deviceId
        )}`
      );
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: FilesListResponse = await res.json();
      setFiles(data.files || []);
      setWorkspacePath(data.workspace_path || "");
      hasLoadedOnce.current = true;
    } catch {
      setError(
        "Couldn't load files. The backend may be down or the session is invalid."
      );
    } finally {
      setIsLoading(false);
    }
  }, [sessionId, deviceId]);

  // Reset cached state when session changes.
  useEffect(() => {
    hasLoadedOnce.current = false;
    setFiles([]);
    setWorkspacePath("");
  }, [sessionId]);

  // Load on open + on window focus + 5s poll while open + on file_generated.
  useEffect(() => {
    if (!isOpen) return;
    loadFiles();
    const onFocus = () => loadFiles();
    const onFileGenerated = () => loadFiles();
    window.addEventListener("focus", onFocus);
    window.addEventListener("file_generated", onFileGenerated);
    const poll = window.setInterval(loadFiles, 5000);
    return () => {
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("file_generated", onFileGenerated);
      window.clearInterval(poll);
    };
  }, [isOpen, loadFiles]);

  if (!isOpen) return null;

  const fileUrl = (name: string) =>
    `${API_URL}/api/sessions/${encodeURIComponent(sessionId || "")}/files/${encodeURIComponent(
      name
    )}?owner_id=${encodeURIComponent(deviceId)}`;

  return (
    <>
      {/* Backdrop — body scrim with real blur, mirroring office-panel.tsx */}
      <div
        className="fixed inset-0 bg-black/40 z-[55] animate-fadeIn"
        onClick={onClose}
      />

      {/* Panel */}
      <div className="fixed right-0 top-0 h-full w-full max-w-2xl z-[60] surface-floating animate-slideInRight flex flex-col">
        {/* Top gradient mask */}
        {/* Top edge mask — fades content behind the header. Legitimate
            use of gradient (decorative-on-chrome rule is for fill gradients). */}
        {/* eslint-disable-next-line no-restricted-syntax */}
        <div className="pointer-events-none absolute top-0 left-0 right-0 h-20 bg-gradient-to-b from-background/60 to-transparent z-10" />

        {/* Header (sits above the gradient mask) */}
        <div className="relative z-20 flex items-start justify-between px-6 pt-6 pb-4">
          <div className="flex items-start gap-2 min-w-0">
            <Folder className="size-5 text-foreground mt-0.5 flex-shrink-0" />
            <div className="min-w-0">
              <h2 className="text-xl font-semibold text-foreground tracking-tight">
                Workspace Files
              </h2>
              {workspacePath && (
                <p
                  className="text-xs text-muted-foreground font-mono truncate"
                  title={workspacePath}
                >
                  {truncatePath(workspacePath, 36)}
                </p>
              )}
            </div>
          </div>
          <Button
            variant="ghost"
            size="icon"
            onClick={onClose}
            className="rounded-full hover:bg-muted/50 flex-shrink-0"
          >
            <X className="size-4" />
          </Button>
        </div>

        {/* Body — scrollable */}
        <div className="relative flex-1 overflow-y-auto px-6 pb-8">
          {!sessionId ? (
            <div className="text-center py-16 text-muted-foreground surface-2">
              <Folder className="size-12 mx-auto mb-3 opacity-30" />
              <p className="text-base font-medium text-foreground/70">
                No active session
              </p>
              <p className="text-sm mt-1">
                Start a chat to spin up a workspace.
              </p>
            </div>
          ) : isLoading ? (
            <div className="space-y-2">
              {[0, 1, 2, 3].map((i) => (
                <div
                  key={i}
                  className="surface-1 p-4 animate-pulse"
                >
                  <div className="flex items-center gap-3">
                    <div className="size-5 bg-muted/40 rounded" />
                    <div className="flex-1 space-y-2">
                      <div className="h-3 bg-muted/40 rounded w-1/2" />
                      <div className="h-2 bg-muted/30 rounded w-1/3" />
                    </div>
                  </div>
                </div>
              ))}
              <div className="flex justify-center pt-2">
                <Loader2 className="size-4 animate-spin text-muted-foreground" />
              </div>
            </div>
          ) : error ? (
            <div className="text-center py-12 surface-2">
              <AlertTriangle className="size-10 mx-auto mb-3 text-destructive/70" />
              <p className="text-sm text-foreground/80">{error}</p>
              <Button
                variant="outline"
                size="sm"
                className="mt-4"
                onClick={loadFiles}
              >
                Retry
              </Button>
            </div>
          ) : files.length === 0 ? (
            <div className="text-center py-16 text-muted-foreground surface-2">
              <Folder className="size-12 mx-auto mb-3 opacity-30" />
              <p className="text-base font-medium text-foreground/70">
                No files in this session yet
              </p>
              <p className="text-sm mt-1">
                As your agent generates files, they&apos;ll appear here.
              </p>
            </div>
          ) : (
            <div className="space-y-2">
              {files.map((f) => {
                const url = fileUrl(f.name);
                const disabled = !!f.too_large;
                const cardBase =
                  "surface-1 p-4 transition-all";
                const cardClickable =
                  "cursor-pointer hover:bg-card/90 hover:border-white/[0.12]";
                const card = disabled ? cardBase : `${cardBase} ${cardClickable}`;

                const content = (
                  <div className="flex items-start gap-3">
                    {f.is_image && !disabled ? (
                      <img
                        src={url}
                        alt={f.name}
                        className="size-20 rounded object-cover bg-muted/30 flex-shrink-0"
                        loading="lazy"
                      />
                    ) : (
                      <div className="size-10 flex items-center justify-center rounded bg-muted/30 flex-shrink-0">
                        {pickFileIcon(f.mime_type, f.name)}
                      </div>
                    )}
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span
                          className="font-semibold text-sm text-foreground truncate"
                          title={f.name}
                        >
                          {f.name}
                        </span>
                        {disabled && (
                          <span className="inline-flex items-center gap-1 text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-warn/15 text-warn border border-warn/30">
                            <AlertTriangle className="size-3" />
                            Too large to preview ({formatBytes(f.size)})
                          </span>
                        )}
                      </div>
                      <div className="text-xs text-muted-foreground mt-1 font-mono">
                        {formatBytes(f.size)} · {formatRelative(f.modified)}
                      </div>
                    </div>
                  </div>
                );

                if (disabled) {
                  return (
                    <div key={f.name} className={card} aria-disabled>
                      {content}
                    </div>
                  );
                }
                return (
                  <a
                    key={f.name}
                    href={url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className={`block ${card}`}
                  >
                    {content}
                  </a>
                );
              })}
            </div>
          )}
        </div>

        {/* Bottom gradient mask */}
        {/* Bottom edge mask — fades content behind the footer. */}
        {/* eslint-disable-next-line no-restricted-syntax */}
        <div className="pointer-events-none absolute bottom-0 left-0 right-0 h-8 bg-gradient-to-t from-background/60 to-transparent z-10" />
      </div>
    </>
  );
}
