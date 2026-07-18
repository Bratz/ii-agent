/**
 * ii-agent Pi Runner — main entry point.
 *
 * Embeds Pi via createAgentSession() (the OpenClaw way) and exposes
 * a JSONL stdin/stdout RPC interface that Python's PiSession calls.
 *
 * Protocol (same as Pi's --mode rpc):
 *   Python → stdin:  {"type":"prompt","message":"..."}
 *   stdout → Python: JSONL events (agent_start, tool_execution_start, message_end, agent_end, etc.)
 *
 * First line from stdin is always a config JSON (PiRunnerConfig).
 */

import { createInterface } from "node:readline";
import { createAgentSession, SessionManager, DefaultResourceLoader, type CreateAgentSessionOptions } from "@mariozechner/pi-coding-agent";
import { getModel } from "@mariozechner/pi-ai";
import { createIIAgentTools, toToolDefinitions } from "./tools/index.js";
import type { PiRunnerConfig, RpcCommand } from "./types.js";

// ── Logging to stderr (stdout is for JSONL protocol) ─────

function log(msg: string) {
  process.stderr.write(`[pi-runner] ${msg}\n`);
}

function emit(event: Record<string, unknown>) {
  process.stdout.write(JSON.stringify(event) + "\n");
}

// ── Buffered JSONL line reader ───────────────────────────
// Node's readline emits "line" events asynchronously. If two lines arrive
// while only one readLine() is pending, the second event is lost.  We solve
// this with a persistent queue: all lines go into `lineBuffer`, and
// `readLine()` drains from it (or waits for the next one).

const lineBuffer: string[] = [];
let lineResolve: ((line: string | null) => void) | null = null;
let stdinClosed = false;

function setupLineReader(rl: ReturnType<typeof createInterface>) {
  rl.on("line", (line: string) => {
    if (lineResolve) {
      const resolve = lineResolve;
      lineResolve = null;
      resolve(line);
    } else {
      lineBuffer.push(line);
    }
  });
  rl.on("close", () => {
    stdinClosed = true;
    if (lineResolve) {
      const resolve = lineResolve;
      lineResolve = null;
      resolve(null);
    }
  });
}

function readLine(): Promise<string | null> {
  // Drain buffered lines first
  if (lineBuffer.length > 0) {
    return Promise.resolve(lineBuffer.shift()!);
  }
  // If stdin already closed, return null immediately
  if (stdinClosed) {
    return Promise.resolve(null);
  }
  // Wait for the next line
  return new Promise((resolve) => {
    lineResolve = resolve;
  });
}

// ── Main ─────────────────────────────────────────────────

async function main() {
  const rl = createInterface({ input: process.stdin });
  setupLineReader(rl);  // Attach persistent buffered listener

  // Step 1: Read config from first stdin line
  log("Waiting for config...");
  const configLine = await readLine();
  if (!configLine) {
    log("No config received, exiting");
    process.exit(1);
  }

  let config: PiRunnerConfig;
  try {
    config = JSON.parse(configLine) as PiRunnerConfig;
  } catch (e) {
    log(`Invalid config JSON: ${e}`);
    process.exit(1);
  }

  log(`Config received: model=${config.model}, agentId=${config.agentId}`);
  log(`Backend: ${config.backendUrl}`);
  log(`Skills: ${config.skillCatalog?.length ?? 0} in catalog`);

  // Step 2: Set API key in environment (Pi SDK reads from env)
  // Priority: config.apiKey > already-set ANTHROPIC_API_KEY (from parent process env)
  if (config.apiKey) {
    process.env.ANTHROPIC_API_KEY = config.apiKey;
  }
  // Log whether we have a key (don't log the actual key)
  const hasKey = !!process.env.ANTHROPIC_API_KEY;
  log(`API key: ${hasKey ? "present (" + process.env.ANTHROPIC_API_KEY!.slice(0, 8) + "...)" : "MISSING"}`);

  // Step 3: Create custom tools
  const tools = createIIAgentTools({ config });
  const customTools = toToolDefinitions(tools);
  log(`Tools created: ${tools.map((t) => t.name).join(", ")}`);

  // Step 4: Create Pi session with embedded tools
  //
  // We resolve the Model object explicitly using getModel() from @mariozechner/pi-ai
  // to avoid the SDK's findInitialModel() which probes all providers and can hang.
  log("Creating Pi agent session...");

  // Resolve model from config.model string (e.g. "claude-sonnet-4-5")
  // The config.model may come as "anthropic/claude-sonnet-4-5" or just "claude-sonnet-4-5"
  let resolvedModel: ReturnType<typeof getModel<"anthropic", any>> | undefined;
  {
    const modelStr = config.model ?? "claude-sonnet-4-5";
    // Strip "anthropic/" prefix if present
    const modelId = modelStr.startsWith("anthropic/") ? modelStr.slice("anthropic/".length) : modelStr;
    try {
      resolvedModel = getModel("anthropic", modelId as any);
    } catch {
      // Aliases for legacy IDs that have been retired by the Anthropic API.
      // claude-sonnet-4-20250514 (May 2025 snapshot) returns 404 — remap to
      // the current claude-sonnet-4-5 (Sep 2025 snapshot, aliased upstream).
      const aliases: Record<string, string> = {
        "claude-sonnet-4": "claude-sonnet-4-5",
        "claude-sonnet-4-20250514": "claude-sonnet-4-5",  // retired
        "claude-opus-4": "claude-opus-4-5",
        "claude-opus-4-20250514": "claude-opus-4-5",      // retired
        "claude-haiku-4.5": "claude-haiku-4-5",
      };
      const mapped = aliases[modelId];
      if (mapped) {
        try { resolvedModel = getModel("anthropic", mapped as any); } catch { /* ignore */ }
      }
    }
    if (resolvedModel) {
      log(`Resolved model: ${resolvedModel.provider}/${resolvedModel.id}`);
    } else {
      log(`WARNING: Could not resolve model "${modelStr}" from Pi registry. SDK will attempt auto-resolution.`);
    }
  }

  const cwd = config.workspaceDir ?? process.cwd();

  let session: Awaited<ReturnType<typeof createAgentSession>>;
  try {
    // When enabledTools is set, the agent only needs specific custom tools.
    // Disable Pi's built-in tools (bash, read, write, edit, grep, find)
    // to prevent the LLM from using filesystem operations instead of
    // the designated bridge tools. This matches OpenClaw's tools.allow pattern.
    //
    // OpenClaw pattern: ALWAYS disable Pi's built-in tools.
    // All tools (including bash) go through customTools so the LLM
    // treats them equally. No native tools compete with bridge tools.
    // When exec: true, a "bash" bridge tool is added to customTools.
    // ── Create ResourceLoader — mode-aware (bridge / coding / hybrid) ──
    // bridge: our customPrompt replaces Pi's default. No Pi built-in tools.
    // coding: Pi's default prompt is the base. Identity via appendSystemPrompt. Pi built-in tools ON.
    // hybrid: our customPrompt + Pi built-in tools ON.
    const agentMode = config.agentMode ?? "bridge";
    log(`Agent mode: ${agentMode}`);

    const loaderOpts: Record<string, unknown> = {
      cwd,
      noExtensions: true,
      noPromptTemplates: true,
      noThemes: true,
      noSkills: true,          // our skills come from DB via read_skill, not filesystem
    };

    if (agentMode === "coding") {
      // Pi's default "You are an expert coding assistant..." is the base.
      // Identity/soul goes into appendSystemPrompt (appended after Pi's default).
      if (config.appendSystemPrompt) {
        loaderOpts.appendSystemPrompt = config.appendSystemPrompt;
      }
      // NOTE: no systemPrompt — Pi uses its own default
    } else {
      // "bridge" or "hybrid" — our custom prompt replaces Pi's default
      if (config.systemPrompt) {
        loaderOpts.systemPrompt = config.systemPrompt;
      }
    }

    const loader = new DefaultResourceLoader(loaderOpts as any);
    await loader.reload();

    // ── Session persistence (OpenClaw-aligned) ──
    // sessionMode controls how the JSONL session is loaded/created:
    //   - "inmemory" (default for back-compat): no file persistence, every
    //     spawn starts blank. Matches the original ii-agent behaviour.
    //   - "continue_recent": resume the most recent JSONL session in
    //     sessionDir. Creates a new one if none exists. THIS gives the
    //     agent multi-turn continuity natively (OpenClaw pattern).
    //   - "create": always create a fresh JSONL session (one per spawn,
    //     but persisted to disk for inspection).
    const sessionMode = (config.sessionMode as string | undefined) ?? "inmemory";
    const sessionDir = (config.sessionDir as string | undefined) || undefined;
    let sessionManager;
    switch (sessionMode) {
      case "continue_recent":
      case "continueRecent": {
        try {
          sessionManager = SessionManager.continueRecent(cwd, sessionDir);
          log(`SessionManager: continueRecent (cwd=${cwd}, sessionDir=${sessionDir ?? "default"})`);
        } catch (e) {
          log(`continueRecent failed (${e}); falling back to inMemory`);
          sessionManager = SessionManager.inMemory(cwd);
        }
        break;
      }
      case "create": {
        try {
          sessionManager = SessionManager.create(cwd, sessionDir);
          log(`SessionManager: create (cwd=${cwd}, sessionDir=${sessionDir ?? "default"})`);
        } catch (e) {
          log(`create failed (${e}); falling back to inMemory`);
          sessionManager = SessionManager.inMemory(cwd);
        }
        break;
      }
      case "inmemory":
      case "inMemory":
      default: {
        sessionManager = SessionManager.inMemory(cwd);
        log(`SessionManager: inMemory (cwd=${cwd})`);
        break;
      }
    }

    const opts: CreateAgentSessionOptions = {
      cwd,
      thinkingLevel: (config.thinkingLevel as "off" | "low" | "medium" | "high") ?? "medium",
      // bridge: no built-in tools (all via bridge customTools)
      // coding/hybrid: omit `tools` → Pi adds its defaults (read, bash, edit, write)
      ...(agentMode === "bridge" ? { tools: [] } : {}),
      customTools,
      sessionManager,
      resourceLoader: loader,
      ...(resolvedModel ? { model: resolvedModel } : {}),
    };

    const builtinMode = agentMode === "bridge"
      ? "none (bridge — all tools via customTools)"
      : `Pi defaults (${agentMode} mode)`;
    log(`Session options: cwd=${opts.cwd}, thinkingLevel=${opts.thinkingLevel}, builtinTools=${builtinMode}, customTools=${opts.customTools?.length}, model=${resolvedModel ? "explicit" : "auto"}, sessionMode=${sessionMode}`);
    const sessionStartMs = Date.now();
    session = await createAgentSession(opts);
    log(`createAgentSession took ${Date.now() - sessionStartMs}ms`);
  } catch (e) {
    log(`Failed to create session: ${e}`);
    emit({ type: "error", error: `Session creation failed: ${e}` });
    process.exit(1);
  }

  const agentSession = session.session;

  // ── Verify system prompt was applied via ResourceLoader ──
  // The systemPrompt was passed via DefaultResourceLoader above.
  // Pi SDK uses it as customPrompt in buildSystemPrompt(), replacing its default.
  if (config.systemPrompt) {
    const actualPrompt = agentSession.systemPrompt || "";
    log(`System prompt applied via ResourceLoader: ${actualPrompt.length} chars`);
    if (actualPrompt.length < config.systemPrompt.length) {
      log(`WARNING: Applied prompt (${actualPrompt.length}) shorter than config (${config.systemPrompt.length}) — Pi SDK may have truncated or overridden`);
    }
    log(`Prompt first 200 chars: ${actualPrompt.slice(0, 200).replace(/\n/g, " | ")}`);
  }

  // ── Log total tool count (built-in + custom) ──────────
  // Pi's built-in tools are added by createAgentSession internally.
  // We can only count our custom tools here; the total is visible in
  // Claude API call logs (input_tokens).
  const builtinToolNames = (agentSession as any).agent?.tools?.map((t: any) => t.name) ?? [];
  log(`Total tools registered in Pi session: ${builtinToolNames.length} (builtin) + ${customTools.length} (custom) = ${builtinToolNames.length + customTools.length}`);
  log(`Builtin tools: ${builtinToolNames.join(", ")}`);
  log(`Custom tools: ${tools.map((t) => t.name).join(", ")}`);
  if (config.systemPrompt) {
    log(`System prompt size: ${config.systemPrompt.length} chars`);
  }

  log("Pi session created successfully");
  emit({ type: "response", success: true, message: "Pi runner ready" });

  // Step 5: JSONL command loop
  let promptCount = 0;

  while (true) {
    const line = await readLine();
    if (line === null) {
      log("stdin closed, exiting");
      break;
    }

    let cmd: RpcCommand;
    try {
      cmd = JSON.parse(line) as RpcCommand;
    } catch {
      emit({ type: "error", error: "Invalid JSON command" });
      continue;
    }

    if (cmd.type === "prompt") {
      promptCount++;
      const promptNum = promptCount;
      // Per-prompt ID for event routing (Python PiSession uses this to route events to correct queue)
      const promptId = cmd.promptId || `prompt-${promptNum}`;
      log(`[prompt#${promptNum}] Received (${cmd.message.length} chars): ${cmd.message.slice(0, 200)}...`);

      // Emit agent_start
      emit({ type: "agent_start", promptId });

      try {
        // ── Instrumented event handler with timing ──────────
        const promptStartMs = Date.now();
        let eventCount = 0;
        let toolCallCount = 0;
        let apiCallCount = 0;
        let lastEventMs = promptStartMs;
        let lastEventType = "";

        const eventHandler = (event: unknown) => {
          if (event && typeof event === "object") {
            const ev = event as Record<string, unknown>;
            const nowMs = Date.now();
            const sinceStartSec = ((nowMs - promptStartMs) / 1000).toFixed(1);
            const sinceLastSec = ((nowMs - lastEventMs) / 1000).toFixed(1);
            eventCount++;

            const eventType = String(ev.type || ev.event || "unknown");

            // Track specific event types for diagnostics
            if (eventType === "tool_execution_start" || eventType === "tool_use") {
              toolCallCount++;
              // Pi SDK uses camelCase: toolName, toolCallId
              const toolName = ev.toolName || ev.tool_name || ev.name
                || (ev.tool as any)?.name || (ev.toolCall as any)?.name || "?";
              log(`[prompt#${promptNum}] EVENT #${eventCount} ${eventType} tool=${toolName} args=${JSON.stringify(ev.args || {}).slice(0, 200)} +${sinceLastSec}s (T+${sinceStartSec}s)`);
            } else if (eventType === "tool_execution_end" || eventType === "tool_result") {
              const toolName = ev.toolName || ev.tool_name || ev.name || "?";
              const isError = ev.isError === true;
              const resultStr = typeof ev.result === "string" ? ev.result : JSON.stringify(ev.result || "");
              const resultLen = resultStr.length;
              // Log first 300 chars of result for debugging, especially errors
              const resultPreview = isError ? resultStr.slice(0, 500) : resultStr.slice(0, 200);
              log(`[prompt#${promptNum}] EVENT #${eventCount} ${eventType} tool=${toolName} ${isError ? "ERROR" : "ok"} result=${resultLen}chars preview=${resultPreview} +${sinceLastSec}s (T+${sinceStartSec}s)`);
            } else if (eventType === "api_request" || eventType === "request_start") {
              apiCallCount++;
              log(`[prompt#${promptNum}] EVENT #${eventCount} ${eventType} apiCall#${apiCallCount} +${sinceLastSec}s (T+${sinceStartSec}s)`);
            } else if (eventType === "api_response" || eventType === "request_end") {
              const usage = ev.usage as Record<string, unknown> | undefined;
              const inputTokens = ev.input_tokens || usage?.input_tokens || "?";
              const outputTokens = ev.output_tokens || usage?.output_tokens || "?";
              log(`[prompt#${promptNum}] EVENT #${eventCount} ${eventType} tokens_in=${inputTokens} tokens_out=${outputTokens} +${sinceLastSec}s (T+${sinceStartSec}s)`);
            } else if (eventType === "message_start" || eventType === "message_end" || eventType === "agent_end" || eventType === "agent_start") {
              log(`[prompt#${promptNum}] EVENT #${eventCount} ${eventType} +${sinceLastSec}s (T+${sinceStartSec}s)`);
            } else if (sinceLastSec !== "0.0" || eventCount <= 3 || eventCount % 10 === 0) {
              // Log other events sparingly (first 3, then every 10th, or after gaps)
              log(`[prompt#${promptNum}] EVENT #${eventCount} ${eventType} +${sinceLastSec}s (T+${sinceStartSec}s)`);
            }

            lastEventMs = nowMs;
            lastEventType = eventType;

            emit({ ...ev, promptId });
          }
        };

        // Subscribe if the session supports it
        let unsubscribe: (() => void) | undefined;
        if (typeof agentSession.subscribe === "function") {
          const sub = agentSession.subscribe(eventHandler);
          if (typeof sub === "function") {
            unsubscribe = sub;
          } else if (sub && typeof (sub as { unsubscribe?: () => void }).unsubscribe === "function") {
            unsubscribe = () => (sub as { unsubscribe: () => void }).unsubscribe();
          }
        }

        // ── Inject extraSystemPrompt if provided (OpenClaw pattern) ──
        // This allows per-turn system prompt modifications for ping-pong
        // routing directives, matching OpenClaw's extraSystemPrompt → ## Subagent Context
        if (cmd.extraSystemPrompt) {
          const basePrompt = config.systemPrompt || "";
          const augmented = basePrompt
            ? `${basePrompt}\n\n## Subagent Context\n${cmd.extraSystemPrompt}`
            : `## Subagent Context\n${cmd.extraSystemPrompt}`;
          agentSession.agent.setSystemPrompt(augmented);
          log(`[prompt#${promptNum}] Injected extraSystemPrompt (${cmd.extraSystemPrompt.length} chars) into system prompt`);
        } else if (promptNum > 1 && config.systemPrompt) {
          // Reset to base system prompt if no extraSystemPrompt on subsequent turns
          // (don't let previous turn's extraSystemPrompt leak)
          const existingPrompt = (agentSession.agent as any).params?.system || "";
          if (existingPrompt.includes("## Subagent Context")) {
            agentSession.agent.setSystemPrompt(config.systemPrompt);
            log(`[prompt#${promptNum}] Reset system prompt (removed previous extraSystemPrompt)`);
          }
        }

        // ── Send prompt to Pi and time the entire execution ──
        log(`[prompt#${promptNum}] Calling agentSession.prompt()...`);
        const t0 = Date.now();
        await agentSession.prompt(cmd.message);
        const elapsedSec = ((Date.now() - t0) / 1000).toFixed(1);

        log(`[prompt#${promptNum}] COMPLETE in ${elapsedSec}s — events=${eventCount}, toolCalls=${toolCallCount}, apiCalls=${apiCallCount}`);

        // Unsubscribe
        if (unsubscribe) unsubscribe();

      } catch (e) {
        const msg = e instanceof Error ? e.message : String(e);
        log(`[prompt#${promptNum}] ERROR after ${((Date.now() - Date.now()) / 1000).toFixed(1)}s: ${msg}`);
        emit({ type: "error", error: msg, promptId });
      }

      // Emit agent_end
      emit({ type: "agent_end", promptId });

    } else if (cmd.type === "abort") {
      log("Abort received");
      try {
        if (typeof agentSession.abort === "function") {
          agentSession.abort();
        }
      } catch {
        // ignore
      }

    } else {
      emit({ type: "error", error: `Unknown command: ${(cmd as { type: string }).type}` });
    }
  }

  log("Shutting down");
  process.exit(0);
}

main().catch((e) => {
  console.error(`[pi-runner] Fatal: ${e}`);
  process.exit(1);
});
