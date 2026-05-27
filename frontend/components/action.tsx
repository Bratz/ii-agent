"use client";

import { ActionStep, TOOL } from "@/typings/agent";
import {
  AudioLines,
  Check,
  ChevronDown,
  ChevronUp,
  Code,
  FileAudio,
  FileText,
  Globe,
  ImageIcon,
  Lightbulb,
  LoaderCircle,
  MousePointerClick,
  Rocket,
  RotateCcw,
  Search,
  Sparkle,
  Terminal,
  Video,
  Presentation,
  Building,
  BookOpen,
  FolderSearch,
  GitBranch,
  Users,
  MessageSquare,
} from "lucide-react";
import { useEffect, useMemo, useRef } from "react";

/* â”€â”€ Constants (matching OpenClaw) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
const TOOL_INLINE_THRESHOLD = 80;
const PREVIEW_MAX_LINES = 2;
const PREVIEW_MAX_CHARS = 100;

function getTruncatedPreview(text: string): string {
  const allLines = text.split("\n");
  const lines = allLines.slice(0, PREVIEW_MAX_LINES);
  const preview = lines.join("\n");
  if (preview.length > PREVIEW_MAX_CHARS) {
    return preview.slice(0, PREVIEW_MAX_CHARS) + "\u2026";
  }
  return lines.length < allLines.length ? preview + "\u2026" : preview;
}

interface ActionProps {
  workspaceInfo: string;
  type: TOOL;
  value: ActionStep["data"];
  onClick: () => void;
}

const Action = ({ workspaceInfo, type, value, onClick }: ActionProps) => {
  const hasAnimated = useRef(false);
  useEffect(() => {
    hasAnimated.current = true;
  }, []);

  const isCompleted = !!value?.isResult;
  const resultText = typeof value?.result === "string" ? value.result.trim() : "";
  const hasText = resultText.length > 0;
  const isShort = hasText && resultText.length <= TOOL_INLINE_THRESHOLD;
  const showCollapsed = hasText && !isShort;
  const isEmpty = isCompleted && !hasText;

  /* â”€â”€ Icon â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
  const icon = useMemo(() => {
    const cn = "w-[14px] h-[14px] flex-shrink-0 stroke-current fill-none";
    switch (type) {
      case TOOL.SEQUENTIAL_THINKING:
      case TOOL.MESSAGE_USER:
        return <Lightbulb className={cn} />;
      case TOOL.WEB_SEARCH:
        return <Search className={cn} />;
      case TOOL.IMAGE_SEARCH:
        return <ImageIcon className={cn} />;
      case TOOL.VISIT:
      case TOOL.BROWSER_USE:
        return <Globe className={cn} />;
      case TOOL.BASH:
        return <Terminal className={cn} />;
      case TOOL.STR_REPLACE_EDITOR:
        return <Code className={cn} />;
      case TOOL.STATIC_DEPLOY:
        return <Rocket className={cn} />;
      case TOOL.PDF_TEXT_EXTRACT:
        return <FileText className={cn} />;
      case TOOL.AUDIO_TRANSCRIBE:
        return <FileAudio className={cn} />;
      case TOOL.GENERATE_AUDIO_RESPONSE:
        return <AudioLines className={cn} />;
      case TOOL.VIDEO_GENERATE:
        return <Video className={cn} />;
      case TOOL.IMAGE_GENERATE:
        return <ImageIcon className={cn} />;
      case TOOL.DEEP_RESEARCH:
        return <Sparkle className={cn} />;
      case TOOL.PRESENTATION:
        return <Presentation className={cn} />;
      case TOOL.BROWSER_WAIT:
        return <LoaderCircle className={cn} />;
      case TOOL.BROWSER_VIEW:
      case TOOL.BROWSER_NAVIGATION:
      case TOOL.BROWSER_ENTER_TEXT:
      case TOOL.BROWSER_PRESS_KEY:
      case TOOL.BROWSER_GET_SELECT_OPTIONS:
      case TOOL.BROWSER_SELECT_DROPDOWN_OPTION:
      case TOOL.BROWSER_SWITCH_TAB:
      case TOOL.BROWSER_OPEN_NEW_TAB:
        return <Globe className={cn} />;
      case TOOL.BROWSER_RESTART:
        return <RotateCcw className={cn} />;
      case TOOL.BROWSER_SCROLL_DOWN:
        return <ChevronDown className={cn} />;
      case TOOL.BROWSER_SCROLL_UP:
        return <ChevronUp className={cn} />;
      case TOOL.BROWSER_CLICK:
        return <MousePointerClick className={cn} />;
      case TOOL.LIST_BANKING_APIS:
      case TOOL.GET_API_STRUCTURE:
      case TOOL.INVOKE_BANKING_API:
        return <Building className={cn} />;
      case TOOL.SPAWN_SUBAGENT:
        return <GitBranch className={cn} />;
      case TOOL.MANAGE_SUBAGENTS:
        return <Users className={cn} />;
      case TOOL.SESSIONS_SEND:
        return <MessageSquare className={cn} />;
      case TOOL.SESSIONS_HISTORY:
        return <BookOpen className={cn} />;
      default:
        if (typeof type === "string") {
          if (type === "pi:Read") return <BookOpen className={cn} />;
          if (type === "pi:Grep") return <Search className={cn} />;
          if (type === "pi:Find") return <FolderSearch className={cn} />;
        }
        return <Code className={cn} />;
    }
  }, [type]);

  /* â”€â”€ Label â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
  const label = useMemo(() => {
    switch (type) {
      case TOOL.SEQUENTIAL_THINKING:
      case TOOL.MESSAGE_USER:
        return "Thinking";
      case TOOL.WEB_SEARCH:
        return "Search";
      case TOOL.IMAGE_SEARCH:
        return "Image Search";
      case TOOL.VISIT:
      case TOOL.BROWSER_USE:
        return "Browse";
      case TOOL.BASH:
        return "Bash";
      case TOOL.STR_REPLACE_EDITOR:
        return value?.tool_input?.command === "create"
          ? "Write"
          : value?.tool_input?.command === "view"
          ? "Read"
          : "Edit";
      case TOOL.STATIC_DEPLOY:
        return "Deploy";
      case TOOL.PDF_TEXT_EXTRACT:
        return "Extract PDF";
      case TOOL.AUDIO_TRANSCRIBE:
        return "Transcribe";
      case TOOL.GENERATE_AUDIO_RESPONSE:
        return "Audio";
      case TOOL.VIDEO_GENERATE:
        return "Video";
      case TOOL.IMAGE_GENERATE:
        return "Image";
      case TOOL.DEEP_RESEARCH:
        return "Research";
      case TOOL.PRESENTATION:
        return "Presentation";
      case TOOL.BROWSER_WAIT:        return "Wait";
      case TOOL.BROWSER_VIEW:        return "View";
      case TOOL.BROWSER_NAVIGATION:  return "Navigate";
      case TOOL.BROWSER_RESTART:     return "Restart";
      case TOOL.BROWSER_SCROLL_DOWN: return "Scroll Down";
      case TOOL.BROWSER_SCROLL_UP:   return "Scroll Up";
      case TOOL.BROWSER_CLICK:       return "Click";
      case TOOL.BROWSER_ENTER_TEXT:   return "Type";
      case TOOL.BROWSER_PRESS_KEY:   return "Key Press";
      case TOOL.BROWSER_GET_SELECT_OPTIONS: return "Get Options";
      case TOOL.BROWSER_SELECT_DROPDOWN_OPTION: return "Select";
      case TOOL.BROWSER_SWITCH_TAB:  return "Switch Tab";
      case TOOL.BROWSER_OPEN_NEW_TAB: return "New Tab";
      case TOOL.LIST_BANKING_APIS:   return "List APIs";
      case TOOL.GET_API_STRUCTURE:   return "API Schema";
      case TOOL.INVOKE_BANKING_API:  return "Invoke API";
      case TOOL.SPAWN_SUBAGENT:      return "Sub-Agent";
      case TOOL.MANAGE_SUBAGENTS:    return "Manage Agents";
      case TOOL.SESSIONS_SEND:       return "Send Message";
      case TOOL.SESSIONS_HISTORY:    return "View History";
      default:
        if (typeof type === "string" && type.startsWith("pi:"))
          return type.slice(3);
        return String(type);
    }
  }, [type, value?.tool_input?.command]);

  /* â”€â”€ Detail (file path, command, query â€” below header) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
  const detail = useMemo(() => {
    const shorten = (p: string | undefined) =>
      p ? p.replace(workspaceInfo, "~").replace(/^~\//, "~/") : undefined;

    const ti = value?.tool_input as Record<string, any> | undefined;
    if (!ti) return undefined;

    switch (type) {
      case TOOL.BASH:
        return ti.command;
      case TOOL.STR_REPLACE_EDITOR:
        return shorten(ti.path || ti.file);
      case TOOL.WEB_SEARCH:
      case TOOL.IMAGE_SEARCH:
      case TOOL.DEEP_RESEARCH:
        return ti.query;
      case TOOL.VISIT:
      case TOOL.BROWSER_USE:
      case TOOL.BROWSER_NAVIGATION:
        return ti.url;
      case TOOL.STATIC_DEPLOY:
      case TOOL.PDF_TEXT_EXTRACT:
      case TOOL.AUDIO_TRANSCRIBE:
        return shorten(ti.file_path);
      case TOOL.GENERATE_AUDIO_RESPONSE:
      case TOOL.VIDEO_GENERATE:
      case TOOL.IMAGE_GENERATE:
        return shorten(ti.output_filename);
      case TOOL.LIST_BANKING_APIS:
        return ti.category || "All APIs";
      case TOOL.GET_API_STRUCTURE:
      case TOOL.INVOKE_BANKING_API:
        return ti.api_name;
      case TOOL.PRESENTATION:
        return ti.action ? `${ti.action}: ${ti.description || ""}` : undefined;
      case TOOL.SPAWN_SUBAGENT:
        return ti.label ? `[${ti.label}] ${(ti.task || "").slice(0, 60)}` : (ti.task || "").slice(0, 80);
      case TOOL.MANAGE_SUBAGENTS:
        return ti.action ? `${ti.action}${ti.run_id ? ` ${ti.run_id.slice(0, 8)}...` : ""}` : undefined;
      case TOOL.SESSIONS_SEND:
        return ti.action === 'list' ? 'Listing active sessions' : `â†’ ${ti.agent_name || ti.target_session_id?.slice(0,8) || '?'}: ${(ti.message || '').slice(0, 60)}`;
      case TOOL.SESSIONS_HISTORY:
        return `Viewing: ${ti.agent_name || ti.target_session_id?.slice(0,8) || '?'}`;
      default:
        if (typeof type === "string" && type.startsWith("pi:")) {
          const first = Object.values(ti).find((v) => typeof v === "string");
          return typeof first === "string" ? shorten(first) : undefined;
        }
        return shorten(ti.path || ti.file_path || ti.command);
    }
  }, [type, value, workspaceInfo]);

  /* â”€â”€ Filter hidden tools â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
  if (
    !type ||
    type === TOOL.COMPLETE ||
    type === TOOL.BROWSER_VIEW ||
    type === TOOL.LIST_HTML_LINKS ||
    type === TOOL.RETURN_CONTROL_TO_USER ||
    type === TOOL.SLIDE_DECK_INIT ||
    type === TOOL.SLIDE_DECK_COMPLETE
  )
    return null;

  /* â”€â”€ Render (OpenClaw structure) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
  return (
    <div
      onClick={onClick}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onClick();
        }
      }}
      className={`
        cursor-pointer rounded-lg border border-border/60
        bg-card p-3 mt-2 first:mt-0
        max-h-[120px] overflow-hidden
        transition-[border-color,background] duration-150 ease-out
        hover:border-border hover:bg-accent/10
        focus:outline-2 focus:outline-offset-2 focus:outline-ring
        ${hasAnimated.current ? "" : "animate-fadeIn"}
      `}
    >
      {/* â”€â”€ Header: icon + label â€¦ action/status â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      <div className="flex justify-between items-center gap-2">
        {/* Title (icon + label) */}
        <div className="inline-flex items-center gap-1.5 font-semibold text-[13px] leading-tight">
          <span className="inline-flex items-center justify-center w-4 h-4 flex-shrink-0 text-foreground/70">
            {icon}
          </span>
          <span>{label}</span>
        </div>

        {/* Right side: "View" + checkmark (OpenClaw style) */}
        {isCompleted && (
          <span className="inline-flex items-center gap-1 text-xs text-success opacity-80 transition-opacity group-hover:opacity-100">
            {hasText && <span>View</span>}
            <Check className="w-3.5 h-3.5 stroke-current fill-none stroke-[2px]" />
          </span>
        )}

        {/* Status when not yet completed â€” no checkmark (OpenClaw shows nothing) */}
      </div>

      {/* â”€â”€ Detail line (file path, command) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      {detail && (
        <div className="text-xs text-muted-foreground mt-1 truncate font-mono">
          {detail}
        </div>
      )}

      {/* â”€â”€ "Completed" status text (no output) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      {isEmpty && (
        <div className="text-[11px] text-muted-foreground mt-1">Completed</div>
      )}

      {/* â”€â”€ Collapsed preview (long output) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      {showCollapsed && (
        <div
          className="text-[11px] font-mono text-muted-foreground mt-2
            px-2.5 py-2 bg-secondary rounded-md
            border border-border/50
            whitespace-pre-wrap overflow-hidden max-h-[44px] leading-[1.4]"
        >
          {getTruncatedPreview(resultText)}
        </div>
      )}

      {/* â”€â”€ Short inline output â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
      {isShort && (
        <div
          className="text-[11px] font-mono text-foreground mt-1.5
            px-2 py-1.5 bg-secondary rounded-sm
            whitespace-pre-wrap break-words"
        >
          {resultText}
        </div>
      )}
    </div>
  );
};

export default Action;
