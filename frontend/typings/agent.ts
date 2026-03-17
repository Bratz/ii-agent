export enum TAB {
  BROWSER = "browser",
  CODE = "code",
  TERMINAL = "terminal",
  PDF = "pdf",
  FORM = "form",           // ← A2UI v0.9 surface tab
}

export const AVAILABLE_MODELS = [
  "deepseek-ai/DeepSeek-V3-0324",
  "deepseek-ai/DeepSeek-V3-Chat",
  "deepseek-ai/DeepSeek-R1-0528",
  "NVIDIA/Nemotron-4-340B-Chat",
  "RekaAI/reka-flash-3",
  "chutesai/Mistral-Small-3.1-24B-Instruct-2503",
  "Qwen/Qwen3-72B-Instruct",
  "chutesai/Llama-4-Maverick-17B-128E-Instruct-FP8",
  "Qwen/Qwen2.5-VL-32B-Instruct",
  "claude-opus-4@20250514",
  "claude-sonnet-4@20250514",
  "claude-3-7-sonnet@20250219",
  "gemini-2.5-pro-preview-05-06",
  "gpt-4.1",
  "llama3.1:8b",
  "mistral:latest",
  "phi3:latest",
  "google/gemini-2.5-pro-preview",
  "google/gemini-2.5-flash-preview-05-20:thinking"
];

export enum WebSocketConnectionState {
  CONNECTING = "connecting",
  CONNECTED = "connected",
  DISCONNECTED = "disconnected",
}

export type Source = {
  title: string;
  url: string;
};

export enum AgentEvent {
  USER_MESSAGE = "user_message",
  CONNECTION_ESTABLISHED = "connection_established",
  WORKSPACE_INFO = "workspace_info",
  PROCESSING = "processing",
  AGENT_THINKING = "agent_thinking",
  TOOL_CALL = "tool_call",
  TOOL_RESULT = "tool_result",
  AGENT_RESPONSE = "agent_response",
  STREAM_COMPLETE = "stream_complete",
  ERROR = "error",
  SYSTEM = "system",
  PONG = "pong",
  UPLOAD_SUCCESS = "upload_success",
  BROWSER_USE = "browser_use",
  FILE_EDIT = "file_edit",
  PROMPT_GENERATED = "prompt_generated",
  AGENT_INITIALIZED = "agent_initialized",
  ROUTING_DECISION = "routing_decision",
  // ── A2UI v0.9 ──────────────────────────────────────────────────────────
  A2UI_SURFACE = "a2ui_surface",   // server→client: render a new surface
  A2UI_ACTION  = "a2ui_action",    // client→server: user interacted
  A2UI_EVAL = "a2ui_eval",
  A2UI_SNAPSHOT_REQUEST = "a2ui_snapshot_request",
  A2UI_SNAPSHOT_RESPONSE = "a2ui_snapshot_response",
  // ── Command Approval (OpenClaw Gap 2) ──────────────────────────────
  APPROVAL_REQUIRED = "approval_required",
  APPROVAL_RESPONSE = "approval_response",
  // ── Sub-Agent Spawning (OpenClaw sessions_spawn) ─────────────────
  SUBAGENT_SPAWNED = "subagent_spawned",
  SUBAGENT_COMPLETED = "subagent_completed",
  // ── Inter-Agent Communication ───────────────────────────────────
  INTER_AGENT_MESSAGE = "inter_agent_message",
  // ── @mention agent discovery ───────────────────────────────────
  ACTIVE_SESSIONS = "active_sessions",
}

export enum TOOL {
  SEQUENTIAL_THINKING = "sequential_thinking",
  MESSAGE_USER = "message_user",
  STR_REPLACE_EDITOR = "str_replace_editor",
  BROWSER_USE = "browser_use",
  PRESENTATION = "presentation",
  WEB_SEARCH = "web_search",
  IMAGE_SEARCH = "image_search",
  VISIT = "visit_webpage",
  BASH = "bash",
  COMPLETE = "complete",
  STATIC_DEPLOY = "static_deploy",
  PDF_TEXT_EXTRACT = "pdf_text_extract",
  AUDIO_TRANSCRIBE = "audio_transcribe",
  GENERATE_AUDIO_RESPONSE = "generate_audio_response",
  VIDEO_GENERATE = "generate_video_from_text",
  IMAGE_GENERATE = "generate_image_from_text",
  DEEP_RESEARCH = "deep_research",
  LIST_HTML_LINKS = "list_html_links",
  RETURN_CONTROL_TO_USER = "return_control_to_user",
  RETURN_A2UI_TO_USER = "return_a2ui_to_user",    // ← new A2UI tool
  SLIDE_DECK_INIT = "slide_deck_init",
  SLIDE_DECK_COMPLETE = "slide_deck_complete",

  // browser tools
  BROWSER_VIEW = "browser_view",
  BROWSER_NAVIGATION = "browser_navigation",
  BROWSER_RESTART = "browser_restart",
  BROWSER_WAIT = "browser_wait",
  BROWSER_SCROLL_DOWN = "browser_scroll_down",
  BROWSER_SCROLL_UP = "browser_scroll_up",
  BROWSER_CLICK = "browser_click",
  BROWSER_ENTER_TEXT = "browser_enter_text",
  BROWSER_PRESS_KEY = "browser_press_key",
  BROWSER_GET_SELECT_OPTIONS = "browser_get_select_options",
  BROWSER_SELECT_DROPDOWN_OPTION = "browser_select_dropdown_option",
  BROWSER_SWITCH_TAB = "browser_switch_tab",
  BROWSER_OPEN_NEW_TAB = "browser_open_new_tab",

  // Banking tools
  LIST_BANKING_APIS = "list_banking_apis",
  GET_API_STRUCTURE = "get_api_structure",
  INVOKE_BANKING_API = "invoke_banking_api",
  GENERATE_CHART = "generate_chart",
  PREPARE_REPORT = "prepare_report",
  GENERATE_PDF_REPORT = "generate_pdf_report",

  // Pi coding agent
  PI_CODE_EXECUTION = "pi_code_execution",

  // Canvas tool
  CANVAS = "canvas",

  // Sub-agent spawning (OpenClaw sessions_spawn)
  SPAWN_SUBAGENT = "spawn_subagent",
  MANAGE_SUBAGENTS = "manage_subagents",

  // Inter-agent messaging
  SESSIONS_SEND = "sessions_send",
  SESSIONS_HISTORY = "sessions_history",
}

// ── A2UI v0.9 types ─────────────────────────────────────────────────────────

/** One A2UI v0.9 server→client message (createSurface | updateComponents | updateDataModel | deleteSurface) */
export type A2UIMessage = Record<string, unknown>;

/** Payload carried by the a2ui_surface WebSocket event */
export interface A2UISurfacePayload {
  messages:   A2UIMessage[];  // A2UI v0.9 JSONL messages as parsed objects
  surface_id: string;
  summary?:   string;         // Optional plain-text summary for the chat panel
}

/** Client→server action (button click, form submit) */
export interface A2UIAction {
  action_name:        string;
  surface_id:         string;
  source_component_id: string;
  timestamp:          number;
  context:            Record<string, unknown>;
}

/** Canvas eval request from agent */
export interface A2UIEvalRequest {
  eval_id: string;
  surface_id: string;
  code: string;
}

/** Canvas snapshot request from agent */
export interface A2UISnapshotRequest {
  snapshot_id: string;
  surface_id: string;
}

export type ActionStep = {
  type: TOOL;
  data: {
    isResult?: boolean;
    tool_name?: string;
    tool_input?: {
      description?: string;
      action?: string;
      text?: string;
      thought?: string;
      path?: string;
      file_text?: string;
      file_path?: string;
      command?: string;
      url?: string;
      query?: string;
      file?: string;
      instruction?: string;
      output_filename?: string;
      key?: string;
      category?: string;  // Added for banking tools
      api_name?: string;  // Added for banking tools
    };
    result?: string | Record<string, unknown>;
    query?: string;
    content?: string;
    path?: string;
  };
};

export interface Message {
  id: string;
  role: "user" | "assistant" | "inter_agent" | "system_notification";
  content?: string;
  timestamp: number;
  action?: ActionStep;
  files?: string[]; // File names
  fileContents?: { [filename: string]: string }; // Base64 content of files
  plan?: StepPlan; // Add this
  metadata?: {
    model_used?: string;
    complexity_score?: number;
    routing_info?: any;
    // Inter-agent metadata
    sender_label?: string;
    sender_session_id?: string;
    target_label?: string;
    target_session_id?: string;
    direction?: "inbound" | "outbound";  // Message direction for inter-agent chat UI
    provenance?: string;  // "inter_session" | "subagent_completion" | "subagent_spawned"
    subagent_id?: string;
    subagent_task?: string;
    subagent_status?: string;
    subagent_depth?: number;
    reply_text?: string;  // Reply from synchronous sessions_send (timeoutSeconds > 0)
  };
}

export interface StepPlan {
  steps: PlanStep[];
  currentStep?: number;
}



export interface PlanStep {
  id: string;
  step: number;
  description: string;
  status: 'pending' | 'in-progress' | 'completed' | 'failed';
  timestamp: number;
  tool?: string; // Optional tool association
}

export interface ISession {
  id: string;
  workspace_dir: string;
  created_at: string;
  device_id: string;
  first_message: string;
}

export interface IEvent {
  id: string;
  event_type: AgentEvent;
  event_payload: {
    type: AgentEvent;
    content: Record<string, unknown>;
  };
  timestamp: string;
  workspace_dir: string;
}

export interface ToolSettings {
  deep_research: boolean;
  pdf: boolean;
  media_generation: boolean;
  audio_generation: boolean;
  browser: boolean;
  thinking_tokens: number;
  banking_mode?: boolean;  // Add this
  user_role?: string;  // Add this
  mcp_tools_only?: boolean;  // Add this
  enable_mcp?: boolean;  // Add this
  customer_context?: Record<string, any>;  // Optional
  banking_config?: Record<string, any>;    // Optional
  // Add routing configuration
  use_routing?: boolean;
  simple_model?: string;
  complex_model?: string;
  complexity_threshold?: number;
  ui_mode?: 'traditional' | 'agentic';
}


export interface MCPConfig {
  base_url?: string;
  sse_endpoint?: string;
  api_key?: string;
}
export interface GooglePickerResponse {
  action: string;
  docs?: Array<GoogleDocument>;
}

export interface GoogleDocument {
  id: string;
  name: string;
  thumbnailUrl: string;
  mimeType: string;
}

// ======================================================================
// Agent Definition Types (OpenClaw-inspired, PostgreSQL-persisted)
// ======================================================================

/** Tool categories — boolean toggles for enabling tool groups */
export type ToolCategory =
  | "deep_research"
  | "pdf"
  | "browser"
  | "media_generation"
  | "audio_generation"
  | "banking"
  | "exec"
  | "pi_coding"
  | "subagent"
  | "cron";

/** Skill = instruction playbook (matches OpenClaw's SKILL.md) */
export interface SkillDefinition {
  id: string;
  agent_id: string;
  name: string;
  description?: string;
  skill_text: string;
  is_enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface CreateSkillRequest {
  name: string;
  description?: string;
  skill_text: string;
}

export interface RoutingConfig {
  enabled: boolean;
  simple_model: string;
  complex_model: string;
  threshold: number;
}

/** Identity metadata (ported from OpenClaw's IDENTITY.md concept) */
export interface AgentIdentity {
  name?: string;       // Display name (may differ from agent.name)
  emoji?: string;      // Signature emoji (e.g. 🏦, 🔬)
  avatar?: string;     // URL or data URI for avatar image
  creature?: string;   // What kind of entity (e.g. "Banking Specialist")
  vibe?: string;       // Communication style (e.g. "Professional", "Warm")
}

/** Full agent definition (loaded from spinedb.agent + spinedb.skill) */
export interface AgentDefinition {
  id: string;
  name: string;
  description?: string;
  soul_text: string;
  model_name: string;
  thinking_tokens: number;
  routing_config?: RoutingConfig;
  tool_config: Record<ToolCategory, boolean>;
  skills: SkillDefinition[];
  mcp_config?: MCPConfig;
  // Identity metadata (from OpenClaw IDENTITY.md)
  identity?: AgentIdentity;
  // Bootstrap context files
  bootstrap_prompt_md?: string;  // BOOTSTRAP.md (ephemeral first-run onboarding)
  bootstrap_user_md?: string;    // USER.md (human user info)
  onboarding_completed?: boolean;
  // Ownership / lifecycle
  owner_id: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  /** Only in list view */
  skill_count?: number;
}

export interface CreateAgentRequest {
  name: string;
  description?: string;
  soul_text: string;
  model_name: string;
  thinking_tokens?: number;
  routing_config?: RoutingConfig;
  tool_config: Record<ToolCategory, boolean>;
  mcp_config?: MCPConfig;
  // Identity metadata
  identity?: AgentIdentity;
  // Bootstrap context files
  bootstrap_prompt_md?: string;
  bootstrap_user_md?: string;
  // Ownership
  owner_id: string;
}

// ======================================================================
// Scheduled Task Types (P1 — OpenClaw CronJob-inspired)
// ======================================================================

/** Scheduled task definition (stored in spinedb.scheduled_task) */
export interface ScheduledTaskDefinition {
  id: string;
  agent_id: string;
  name: string;
  description?: string;
  cron_expression: string;
  timezone: string;
  instruction: string;
  is_enabled: boolean;
  delete_after_run: boolean;
  next_run_at?: string;
  last_run_at?: string;
  last_run_status?: "ok" | "error" | "skipped";
  last_error?: string;
  last_duration_ms?: number;
  consecutive_errors: number;
  running_since?: string;
  created_at: string;
  updated_at: string;
}

/** Request body for creating a scheduled task */
export interface CreateScheduledTaskRequest {
  name: string;
  description?: string;
  cron_expression: string;
  timezone?: string;
  instruction: string;
  is_enabled?: boolean;
  delete_after_run?: boolean;
}

/** Individual execution record for a scheduled task */
export interface ScheduledTaskRun {
  id: string;
  task_id: string;
  started_at: string;
  completed_at?: string;
  duration_ms?: number;
  status: "ok" | "error" | "skipped";
  error_message?: string;
  result_summary?: string;
  agent_session_id?: string;
}

/** Common cron presets for the UI */
export const CRON_PRESETS: { label: string; expression: string }[] = [
  { label: "Every minute", expression: "* * * * *" },
  { label: "Every 5 minutes", expression: "*/5 * * * *" },
  { label: "Every hour", expression: "0 * * * *" },
  { label: "Daily at 9 AM", expression: "0 9 * * *" },
  { label: "Weekdays at 9 AM", expression: "0 9 * * 1-5" },
  { label: "Weekly (Monday 9 AM)", expression: "0 9 * * 1" },
  { label: "Monthly (1st at midnight)", expression: "0 0 1 * *" },
];