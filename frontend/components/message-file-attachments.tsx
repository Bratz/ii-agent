"use client";

import { useEffect, useMemo, useState } from "react";
import { ImageOff } from "lucide-react";
import { getFileIconAndColor } from "@/utils/file-utils";

// File-extension regex: tightened with word-boundary + must include a dot.
// Case-insensitive. Captured at index 1.
const FILENAME_RE =
  /\b([A-Za-z0-9][\w\-]*\.(?:png|jpg|jpeg|gif|svg|webp|pdf|csv|json|md|txt|html|py|tsx|ts|js|sql))\b/gi;

// Conservative blocklist for very common false-positive filenames that
// frequently appear in agent prose but rarely refer to real workspace files.
// Tightening per spec note: "if too many false positives, tighten boundaries".
const FALSE_POSITIVE_NAMES = new Set([
  "setup.py",
  "index.html",
  "index.js",
  "index.ts",
  "index.tsx",
  "package.json",
  "tsconfig.json",
  "readme.md",
  "license.md",
]);

interface FileMeta {
  name: string;
  mime: string;
  size: number;
}

// Module-level cache: (sessionId|filename) -> resolution result
// `null` means we resolved and the file does not exist (404). Caches both hits
// and misses to avoid repeat fetches across re-renders / multiple messages.
const resolutionCache = new Map<string, FileMeta | null>();

// Tracks which filenames we've already RENDERED in the current chat session,
// to avoid showing the same image twice if mentioned in multiple messages.
// Keyed by sessionId; reset whenever sessionId changes.
const renderedBySession = new Map<string, Set<string>>();

function extractFilenames(text: string): string[] {
  if (!text) return [];

  // Strip fenced code blocks first, then inline code spans.
  const stripped = text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`[^`]*`/g, " ");

  const seen = new Set<string>();
  const out: string[] = [];
  let m: RegExpExecArray | null;
  FILENAME_RE.lastIndex = 0;
  while ((m = FILENAME_RE.exec(stripped)) !== null) {
    const name = m[1];
    const lc = name.toLowerCase();
    if (FALSE_POSITIVE_NAMES.has(lc)) continue;
    if (seen.has(lc)) continue;
    seen.add(lc);
    out.push(name);
  }
  return out;
}

function formatBytes(n: number): string {
  if (!n || n <= 0) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

interface Props {
  messageText: string;
  sessionId: string;
  deviceId: string;
  /** Stable id for the message — used to gate "already-rendered" set */
  messageId: string;
}

export function MessageFileAttachments({
  messageText,
  sessionId,
  deviceId,
  messageId,
}: Props) {
  const apiUrl = process.env.NEXT_PUBLIC_API_URL;
  const [resolved, setResolved] = useState<Map<string, FileMeta>>(new Map());

  const candidates = useMemo(() => extractFilenames(messageText), [messageText]);
  const candidatesKey = candidates.join(",");

  useEffect(() => {
    if (!apiUrl || !sessionId || !deviceId || candidates.length === 0) {
      setResolved(new Map());
      return;
    }

    let cancelled = false;

    const resolveOne = async (name: string): Promise<FileMeta | null> => {
      const cacheKey = `${sessionId}|${name}`;
      if (resolutionCache.has(cacheKey)) {
        return resolutionCache.get(cacheKey) ?? null;
      }
      const url = `${apiUrl}/api/sessions/${encodeURIComponent(
        sessionId
      )}/files/${encodeURIComponent(name)}?owner_id=${encodeURIComponent(
        deviceId
      )}`;
      try {
        // Try HEAD first — cheapest path
        let res = await fetch(url, { method: "HEAD" });
        // Some backends / proxies don't support HEAD. Fall back to a 1-byte
        // ranged GET, which still gives us Content-Type without downloading
        // the whole file.
        if (res.status === 405 || res.status === 501) {
          res = await fetch(url, {
            method: "GET",
            headers: { Range: "bytes=0-0" },
          });
        }
        if (!res.ok && res.status !== 206) {
          resolutionCache.set(cacheKey, null);
          return null;
        }
        // Content-Range gives full size on 206 responses; otherwise use Content-Length
        let size = Number(res.headers.get("content-length") || 0);
        const cr = res.headers.get("content-range");
        if (cr) {
          const total = cr.split("/")[1];
          if (total && total !== "*") size = Number(total) || size;
        }
        const meta: FileMeta = {
          name,
          mime:
            res.headers.get("content-type") || "application/octet-stream",
          size,
        };
        resolutionCache.set(cacheKey, meta);
        return meta;
      } catch {
        // Network error — don't cache; transient
        return null;
      }
    };

    (async () => {
      const results = await Promise.all(candidates.map(resolveOne));
      if (cancelled) return;
      const m = new Map<string, FileMeta>();
      results.forEach((r) => {
        if (r) m.set(r.name, r);
      });
      setResolved(m);
    })();

    return () => {
      cancelled = true;
    };
  }, [candidatesKey, sessionId, deviceId, apiUrl, candidates]);

  if (!apiUrl || !sessionId || !deviceId) return null;
  if (resolved.size === 0) return null;

  // De-dupe across messages in the same session: only render filenames that
  // haven't been rendered higher up. We claim them on first render of THIS
  // message (keyed by messageId).
  let renderedSet = renderedBySession.get(sessionId);
  if (!renderedSet) {
    renderedSet = new Set<string>();
    renderedBySession.set(sessionId, renderedSet);
  }

  const toRender: FileMeta[] = [];
  for (const f of resolved.values()) {
    const key = `${messageId}::${f.name}`;
    if (renderedSet.has(f.name) && !renderedSet.has(key)) continue;
    renderedSet.add(f.name);
    renderedSet.add(key);
    toRender.push(f);
  }

  if (toRender.length === 0) return null;

  return (
    <div className="mt-3 flex flex-col gap-2">
      {toRender.map((f) =>
        f.mime.startsWith("image/") ? (
          <InlineImage
            key={f.name}
            file={f}
            sessionId={sessionId}
            deviceId={deviceId}
            apiUrl={apiUrl}
          />
        ) : (
          <FileChip
            key={f.name}
            file={f}
            sessionId={sessionId}
            deviceId={deviceId}
            apiUrl={apiUrl}
          />
        )
      )}
    </div>
  );
}

function buildFileUrl(
  apiUrl: string,
  sessionId: string,
  deviceId: string,
  name: string
) {
  return `${apiUrl}/api/sessions/${encodeURIComponent(
    sessionId
  )}/files/${encodeURIComponent(name)}?owner_id=${encodeURIComponent(deviceId)}`;
}

function InlineImage({
  file,
  sessionId,
  deviceId,
  apiUrl,
}: {
  file: FileMeta;
  sessionId: string;
  deviceId: string;
  apiUrl: string;
}) {
  const [loaded, setLoaded] = useState(false);
  const [errored, setErrored] = useState(false);
  const url = buildFileUrl(apiUrl, sessionId, deviceId, file.name);

  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-block rounded-lg overflow-hidden border border-border bg-card shadow-sm max-w-full hover:border-foreground/30 transition-colors"
      style={{ maxWidth: "100%" }}
    >
      <div className="relative">
        {!loaded && !errored && (
          <div className="w-full h-48 bg-muted animate-pulse" />
        )}
        {errored ? (
          <div className="flex items-center gap-2 px-4 py-6 text-muted-foreground text-sm">
            <ImageOff className="size-4" />
            <span>Couldn&apos;t load {file.name}</span>
          </div>
        ) : (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={url}
            alt={file.name}
            onLoad={() => setLoaded(true)}
            onError={() => setErrored(true)}
            className={`block max-w-full object-contain ${
              loaded ? "" : "hidden"
            }`}
            style={{ maxHeight: 400 }}
          />
        )}
      </div>
      <div className="px-3 py-2 text-xs text-muted-foreground border-t border-border flex items-center justify-between">
        <span className="truncate">{file.name}</span>
        {file.size > 0 && (
          <span className="ml-2 shrink-0">{formatBytes(file.size)}</span>
        )}
      </div>
    </a>
  );
}

function FileChip({
  file,
  sessionId,
  deviceId,
  apiUrl,
}: {
  file: FileMeta;
  sessionId: string;
  deviceId: string;
  apiUrl: string;
}) {
  const url = buildFileUrl(apiUrl, sessionId, deviceId, file.name);
  const { IconComponent, bgColor, label } = getFileIconAndColor(file.name);

  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-3 bg-card text-foreground rounded-lg px-4 py-3 border border-border shadow-sm hover:border-foreground/30 transition-colors max-w-full w-fit"
    >
      <div
        className={`flex items-center justify-center w-12 h-12 ${bgColor} rounded-lg shrink-0`}
      >
        <IconComponent className="size-6 text-foreground" />
      </div>
      <div className="flex flex-col min-w-0">
        <span className="text-base font-medium truncate">{file.name}</span>
        <span className="text-left text-sm text-muted-foreground">
          {label}
          {file.size > 0 ? ` · ${formatBytes(file.size)}` : ""}
        </span>
      </div>
    </a>
  );
}
