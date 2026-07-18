"use client";

import { Copy, Check } from "lucide-react";
import { useState, useCallback } from "react";

export interface ResponseHeaderProps {
  model?: string;
  thinkingLevel?: string;
  onCopy?: () => void;
}

/**
 * Format a raw model identifier into a short display name.
 * - Strips provider prefix: "anthropic/claude-sonnet-4-20250514" -> "claude-sonnet-4"
 * - Strips date suffix: "claude-sonnet-4-20250514" -> "claude-sonnet-4"
 * - Strips @date suffix: "claude-sonnet-4@20250514" -> "claude-sonnet-4"
 */
export function formatModelName(raw: string): string {
  // Remove provider prefix (everything up to and including the last "/")
  let name = raw.includes("/") ? raw.split("/").pop()! : raw;
  // Remove @date suffix (e.g. "@20250514")
  name = name.replace(/@\d{8,}$/, "");
  // Remove -date suffix (8+ digit suffix after a dash, e.g. "-20250514")
  name = name.replace(/-\d{8,}$/, "");
  return name;
}

/**
 * Copy the assistant response as markdown, optionally prefixed with the model name.
 */
export function copyAsMarkdown(text: string, model?: string): void {
  const header = model ? `[${model}]\n\n` : "";
  const content = `${header}${text}`;
  navigator.clipboard.writeText(content).catch(console.error);
}

export default function ResponseHeader({ model, thinkingLevel, onCopy }: ResponseHeaderProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = useCallback(() => {
    onCopy?.();
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }, [onCopy]);

  if (!model) return null;

  const displayName = formatModelName(model);
  const label = thinkingLevel
    ? `${displayName} | think:${thinkingLevel}`
    : displayName;

  return (
    <div className="flex items-center justify-between mb-1 ml-1">
      <span className="text-xs text-muted-foreground/60 select-none">
        [{label}]
      </span>
      <button
        onClick={handleCopy}
        className="p-1 rounded hover:bg-muted/50 transition-colors text-muted-foreground/60 hover:text-muted-foreground"
        title="Copy as Markdown"
      >
        {copied ? (
          <Check className="size-3" />
        ) : (
          <Copy className="size-3" />
        )}
      </button>
    </div>
  );
}
