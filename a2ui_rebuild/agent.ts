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
      category?: string;
      api_name?: string;
    };
    result?: string | Record<string, unknown>;
    query?: string;
    content?: string;
    path?: string;
  };
};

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

export interface Message {
  id: string;
  role: "user" | "assistant";
  content?: string;
  timestamp: number;
  action?: ActionStep;
  files?: string[];
  fileContents?: { [filename: string]: string };
  plan?: StepPlan;
  metadata?: {
    model_used?: string;
    complexity_score?: number;
    routing_info?: unknown;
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
  tool?: string;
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
  banking_mode?: boolean;
  user_role?: string;
  mcp_tools_only?: boolean;
  enable_mcp?: boolean;
  customer_context?: Record<string, unknown>;
  banking_config?: Record<string, unknown>;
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
