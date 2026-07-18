# Gap Analysis: OpenClaw vs II-Agent

**Date**: 2026-03-07
**OpenClaw Source**: `C:\Users\BHATTACHARYAMrSUBRAT\AVD5\openclaw\src\`
**II-Agent Source**: `C:\Users\BHATTACHARYAMrSUBRAT\AVD5\awsbancs-mcp-server\ii-agent\`

---

## Executive Summary

This analysis compares the actual OpenClaw TypeScript source code against the current II-Agent Python implementation after the Phase 1-4 gap closure work. OpenClaw is a mature, multi-channel personal assistant framework with ~500+ source files. II-Agent has adapted its core patterns (SOUL, SKILL, tool gating, approval) for a web-frontend + PostgreSQL architecture.

**Overall Alignment Score: ~45%** of OpenClaw's architectural surface area is covered.

| Area | OpenClaw Maturity | II-Agent Status | Coverage |
|------|-------------------|-----------------|----------|
| SOUL (personality) | Mature | Implemented | 90% |
| SKILL (playbooks) | Mature | Implemented | 60% |
| Memory | Very Mature (96 files) | Basic (scratchpad + pgvector) | 20% |
| Context Engine | Pluggable interface | Fixed implementation | 25% |
| Tool Catalog | 25 tools, 4 profiles | 6 categories, boolean toggles | 40% |
| Approval System | 3-tier + gateway RPC | 2-tier + WebSocket polling | 50% |
| Bootstrap Context | 8 workspace files, 2 modes | SOUL + Skills + Memory summary | 35% |
| Model Selection | Fuzzy match, 30+ providers | 5 providers, exact match | 30% |
| Channels | 8 platforms, plugin arch | WebSocket only | 5% |
| Cron / Scheduling | Full cron service | None | 0% |
| Heartbeat | Configurable, lightweight mode | None | 0% |
| Gateway (RPC) | 100+ methods, events | REST + WebSocket | 15% |
| Subagent Lifecycle | Spawn/end/steer/kill | ROWBOAT coordinator | 30% |

---

## 1. SOUL System (Personality & Identity)

### OpenClaw Implementation
- **File**: `SOUL.md` in workspace directory
- **Loading**: Read as a bootstrap context file with char limits (boundary-safe reads, max 2MB)
- **Caching**: Workspace file caching with inode/dev/size/mtime identity checks
- **System prompt injection**: `buildUserIdentitySection()` in `system-prompt.ts` says "If SOUL.md is present, embody its persona and tone"
- **Additional identity files**: `IDENTITY.md`, `USER.md` (separate from SOUL)

### II-Agent Implementation
- **Storage**: `PgAgent.soul_text` column in PostgreSQL (`spinedb.agent` table)
- **Loading**: `build_system_prompt()` in `agent_builder.py` (line 34-90)
- **Frontend**: `SoulEditor` component with 4 pre-built templates (General, Banking, Research, Code)
- **System prompt injection**: Injected as section 2 after operational frame (date + OS)

### Gap Assessment: **90% covered**

| Feature | OpenClaw | II-Agent | Status |
|---------|----------|----------|--------|
| SOUL text loading | File-based | DB column | Equivalent |
| Template system | None (manual) | 4 templates | Better |
| File caching | inode/mtime cache | N/A (DB) | N/A |
| IDENTITY.md | Separate file | Not implemented | Gap |
| USER.md | Separate file | Not implemented | Gap |
| Char limits | Boundary-safe 2MB | No limits | Minor gap |

**Recommendation**: Low priority. Consider adding `identity_text` and `user_context` columns to `PgAgent` if needed.

---

## 2. SKILL System (Instruction Playbooks)

### OpenClaw Implementation
- **Files**: `SKILL.md` files with YAML frontmatter + markdown body
- **Frontmatter fields**: `name`, `description`, `always` (always load), `skillKey`, `primaryEnv`, `emoji`, `homepage`, `os` (platform filter), `requires` (bins, env vars, config paths), `install` (brew/node/go/uv/download)
- **Types**: `SkillEntry`, `OpenClawSkillMetadata`, `SkillInvocationPolicy` (`userInvocable`, `disableModelInvocation`), `SkillSnapshot`, `SkillInstallSpec`
- **Eligibility**: `shouldIncludeSkill()` checks OS compatibility, binary availability, env var presence, config path existence
- **Installation**: Package manager integration (brew formula, npm spec, go module, uv package, download URL)
- **System prompt**: `buildSkillsSection()` instructs agent to "scan `<available_skills>`, if exactly one skill applies: read its SKILL.md, then follow it"
- **Invocation policy**: Skills can be marked as user-only (not auto-invoked by model) or model-disabled

### II-Agent Implementation
- **Storage**: `PgSkill` table in PostgreSQL with `name`, `description`, `skill_text`, `is_enabled`
- **Loading**: `build_system_prompt()` iterates enabled skills, injects as `### Skill: {name}` sections
- **Frontend**: `SkillEditor` with 5 templates (Blank, GitHub, Banking API, Code Review, Research)
- **Templates**: Follow OpenClaw's "When to Use / When NOT to Use" pattern
- **API**: Full CRUD via REST endpoints + toggle enable/disable

### Gap Assessment: **60% covered**

| Feature | OpenClaw | II-Agent | Status |
|---------|----------|----------|--------|
| Skill storage | Files with frontmatter | DB rows | Equivalent |
| Skill text (markdown body) | SKILL.md body | `skill_text` column | Equivalent |
| Enable/disable toggle | Config-based | `is_enabled` column | Equivalent |
| Template system | None (manual files) | 5 templates | Better |
| YAML frontmatter metadata | Full metadata | Not implemented | Gap |
| OS eligibility filter | `os` field | Not implemented | Gap |
| Binary requirements | `requires.bins` | Not implemented | Gap |
| Env var requirements | `requires.env` | Not implemented | Gap |
| Config path requirements | `requires.configPaths` | Not implemented | Gap |
| Install specs (brew/npm/go) | Full support | Not implemented | Gap |
| Invocation policy | user/model control | Not implemented | Gap |
| `always` flag | Always-load skills | Not implemented | Gap |
| `skillKey` | Unique identifier | Uses `name` | Partial |
| Skill discovery (scan & select) | System prompt driven | All injected into context | Different approach |

**Critical Gaps**:
1. **Eligibility checking** - OpenClaw filters skills by runtime environment (OS, binaries, env vars). II-Agent loads all enabled skills regardless.
2. **Installation support** - OpenClaw can install skill dependencies (brew, npm, go). II-Agent has no dependency management.
3. **Invocation policy** - OpenClaw controls whether a skill can be auto-invoked by the model. II-Agent has no such control.
4. **Scan-and-select pattern** - OpenClaw's system prompt tells the agent to scan available skills and select the most relevant one. II-Agent injects ALL enabled skills into context (more tokens, less selective).

**Recommendation**: Medium priority. Add optional metadata columns to `PgSkill` table:
- `requires_json` (JSONB) for binary/env/config requirements
- `always_load` (boolean) for always-include skills
- `invocation_policy` (JSONB) for user/model invocation control
- Consider scan-and-select approach for agents with many skills (>5).

---

## 3. Memory System

### OpenClaw Implementation (96 files)

**Architecture**:
```
MemorySearchManager (interface)
  -> MemoryIndexManager (builtin backend, SQLite + sqlite-vec)
  -> QmdMemoryManager (QMD external backend)

Search: Hybrid (Vector + FTS5 keyword)
  -> MMR (Maximal Marginal Relevance) for diversity
  -> Temporal Decay for recency bias
  -> Query Expansion for conversational queries

Embedding Providers (6):
  - OpenAI (text-embedding-3-small, 8192 tokens)
  - Gemini (gemini-embedding-001, 2048 tokens)
  - Voyage (voyage-4-large, 32000 tokens)
  - Mistral (mistral-embed)
  - Ollama (nomic-embed-text, local)
  - LLaMA (on-device, no API)

Database Schema (SQLite):
  - files (tracked files with hash/mtime)
  - chunks (text chunks with embeddings)
  - chunks_fts (FTS5 full-text search)
  - chunks_vec (sqlite-vec vector index)
  - embedding_cache (provider/model/hash cache)

Features:
  - Batch processing (OpenAI/Gemini/Voyage batch APIs)
  - File watching with auto-sync
  - Source separation (memory files vs session files)
  - Markdown-aware chunking with line mapping
  - Embedding cache to avoid recomputation
  - Graceful fallback when providers unavailable
```

**System Prompt Integration**: `buildMemorySection()` instructs agent: "Before answering anything about prior work, decisions, dates, people, preferences, or todos: run `memory_search` on MEMORY.md + memory/*.md"

**Tools**: `memory_search` (semantic search with citations) and `memory_get` (file reading with line ranges)

### II-Agent Implementation

**Architecture**:
```
MemoryManager (class in memory_manager.py)
  -> PostgreSQL + pgvector extension

Storage:
  - PgWorkingSessionState.scratchpad (plain text, MEMORY.md equivalent)
  - PgEpisodicMemory (content + Vector(384) embedding)
  - PgLongTermMemory (device-scoped key-value JSONB)
  - PgContextSummary (LLM-generated summaries)
  - PgConversationMessage (chat history)

Search:
  - Cosine similarity via pgvector (PgEpisodicMemory.embedding)
  - No FTS / keyword search
  - No hybrid merge
  - No MMR / temporal decay

Embedding: Single dimension (384, configurable via EMBEDDING_DIMENSION env)

Tool: SimpleMemoryTool (scratchpad read/write only)
```

### Gap Assessment: **20% covered**

| Feature | OpenClaw | II-Agent | Status |
|---------|----------|----------|--------|
| Vector search | sqlite-vec | pgvector | Equivalent tech |
| Keyword search (FTS) | FTS5 | None | Gap |
| Hybrid search merge | Vector + FTS weighted | Vector only | Gap |
| MMR (diversity ranking) | Yes | No | Gap |
| Temporal decay | Yes | No | Gap |
| Query expansion | Yes (conversational) | No | Gap |
| Embedding providers | 6 (OpenAI/Gemini/Voyage/Mistral/Ollama/LLaMA) | Single (384-dim, provider unclear) | Gap |
| Batch embedding | OpenAI/Gemini/Voyage batch APIs | No | Gap |
| File watching + sync | Yes | No | Gap |
| Embedding cache | Yes | No | Gap |
| Markdown-aware chunking | Yes (with line mapping) | No | Gap |
| memory_search tool | Semantic search + citations | SimpleMemoryTool (scratchpad only) | Gap |
| memory_get tool | File reading with line ranges | Not implemented | Gap |
| System prompt instruction | "run memory_search before answering" | "use simple_memory tool to update" | Partial |
| Source separation | memory vs sessions | No separation | Gap |
| Long-term memory | Not explicit | PgLongTermMemory (device-scoped KV) | II-Agent ahead |
| Context summaries | Not explicit in memory | PgContextSummary | II-Agent ahead |

**Critical Gaps**:
1. **No hybrid search** - II-Agent only has vector similarity, no keyword/FTS fallback
2. **No real semantic search tool** - `SimpleMemoryTool` is a plain-text scratchpad, not a search engine
3. **Single embedding provider** - No provider selection, no batch processing, no caching
4. **No ranking sophistication** - No MMR, no temporal decay, no query expansion

**Recommendation**: High priority for knowledge-intensive agents. Consider:
- Phase 1: Add PostgreSQL FTS (tsvector/tsquery) alongside pgvector for hybrid search
- Phase 2: Implement `memory_search` tool that queries both vector + FTS
- Phase 3: Add configurable embedding providers (at least OpenAI + local)
- Phase 4: MMR + temporal decay ranking

---

## 4. Context Engine

### OpenClaw Implementation
- **Interface**: Pluggable `ContextEngine` with lifecycle methods:
  - `bootstrap()` - Initialize for session, import history
  - `ingest()` / `ingestBatch()` - Store messages
  - `assemble()` - Build model context under token budget
  - `compact()` - Reduce token usage (summarize, prune)
  - `afterTurn()` - Post-turn lifecycle (persist, trigger compaction)
  - `prepareSubagentSpawn()` / `onSubagentEnded()` - Subagent lifecycle
  - `dispose()` - Cleanup
- **Registry**: Pluggable via `registerContextEngine()` / `resolveContextEngine()`
- **Legacy bridge**: `LegacyContextEngine` for backward compatibility
- **Token budgeting**: Budget passed through assemble/compact
- **Compaction targets**: `"budget"` vs `"threshold"` convergence

### II-Agent Implementation
- **Class**: `LLMSummarizingContextManager` (fixed implementation, not pluggable)
- **Truncation strategies**:
  - With thinking blocks: Summarize before last user prompt
  - Without thinking blocks: Head + LLM summary + tail
- **Summary generation**: Detailed prompt tracking USER_CONTEXT, COMPLETED, PENDING, CODE_STATE, TESTS, CHANGES, DEPS, VERSION_CONTROL_STATUS
- **Additional strategies**: `SimpleContextManager` (first + recent), `OllamaOptimizedContextManager` (long message truncation + middle drop)
- **Screenshot stripping**: Removes old browser screenshots to save tokens

### Gap Assessment: **25% covered**

| Feature | OpenClaw | II-Agent | Status |
|---------|----------|----------|--------|
| Pluggable interface | ContextEngine contract | Fixed class | Gap |
| Registry / factory | registerContextEngine() | No registry | Gap |
| bootstrap() | Session init + history import | Not separate | Gap |
| ingest() | Per-message storage | Implicit in history | Gap |
| assemble() | Build context under budget | get_messages() | Partial |
| compact() | Configurable compaction | LLM summary generation | Partial |
| afterTurn() | Post-turn lifecycle | Not implemented | Gap |
| Subagent context | prepareSubagentSpawn/onSubagentEnded | Not implemented | Gap |
| Token budgeting | Explicit in API | Internal to manager | Partial |
| Multiple strategies | Via plugins | 3 fixed implementations | Partial |
| Screenshot stripping | Not explicit | _strip_old_screenshots() | II-Agent ahead |
| Code-aware summaries | Not explicit | CODE_STATE, TESTS, etc. | II-Agent ahead |

**Recommendation**: Medium priority. The fixed implementation works but lacks extensibility. Consider:
- Define a Python `ContextEngine` protocol/ABC mirroring OpenClaw's interface
- Make current `LLMSummarizingContextManager` the default implementation
- Allow per-agent context engine selection in `PgAgent.context_engine_config`

---

## 5. Tool Catalog & Profiles

### OpenClaw Implementation
- **25 core tools** organized in 11 sections: fs (read/write/edit/apply_patch), runtime (exec/process), web (web_search/web_fetch), memory (memory_search/memory_get), sessions (6 tools), ui (browser/canvas), messaging (message), automation (cron/gateway), nodes, agents, media (image/tts)
- **4 profiles**: `minimal`, `coding`, `messaging`, `full`
- **Profile filtering**: Each tool declares which profiles include it; profiles define allow/deny policies
- **Tool groups**: `group:openclaw` (all OpenClaw-specific tools), `group:fs`, `group:runtime`, etc.
- **Per-agent tool config**: `agents.list[].tools` in `openclaw.json`

### II-Agent Implementation
- **6 tool categories** as boolean toggles: `deep_research`, `pdf`, `browser`, `media_generation`, `audio_generation`, `banking`
- **Core tools** (always on): `MessageTool`, `SequentialThinkingTool`, `ChartTool`, `ReturnControlToUserTool`, `ApprovalTool`
- **Memory tool**: `SimpleMemoryTool` (when memory_manager available)
- **No profile system** - just on/off toggles per category
- **No per-tool granularity** - entire categories enabled/disabled
- **Storage**: `PgAgent.tool_config` JSONB column

### Gap Assessment: **40% covered**

| Feature | OpenClaw | II-Agent | Status |
|---------|----------|----------|--------|
| Tool categories | 11 sections | 6 categories | Partial |
| Individual tool control | Per-tool allow/deny | Per-category toggle | Gap |
| Profile system | 4 profiles (minimal/coding/messaging/full) | None | Gap |
| Profile-based filtering | allow/deny policies | N/A | Gap |
| Tool groups | Hierarchical grouping | Flat categories | Gap |
| Core tools always on | Yes | Yes | Equivalent |
| File tools (read/write/edit) | Separate tools | Not exposed | Gap |
| Shell exec tool | exec + process | Not explicit | Gap |
| Web tools | web_search + web_fetch | Via deep_research category | Partial |
| Session tools | 6 session management tools | None | Gap |
| Canvas tool | browser + canvas | browser only | Gap |
| Messaging tool | message (to channels) | MessageTool (internal) | Different |
| Cron tool | cron scheduling | None | Gap |
| Gateway tool | gateway control | None | Gap |
| Nodes tool | device management | None | Gap |
| Agents list tool | agents_list | None | Gap |
| TTS tool | text-to-speech | audio_generation category | Partial |

**Recommendation**: Medium priority.
- Add tool profiles (at least `minimal` and `full`) to `PgAgent`
- Consider exposing file tools (read/write/edit) and shell exec as toggleable categories
- Add session management tools for multi-session agents

---

## 6. Approval System

### OpenClaw Implementation
- **3-tier decisions**: `allow-once`, `allow-always`, `deny`
- **Gateway RPC**: `exec.approval.request` -> `exec.approval.waitDecision` -> `exec.approval.resolve`
- **Chat command**: `/approve <id> allow-once|allow-always|deny` with alias support (allow, once, always, reject, block)
- **Scoped access**: Requires `operator.approvals` or `operator.admin` gateway client scope
- **Persistent**: Approvals stored and queryable via `exec.approvals.get/set`
- **Channel forwarding**: Approval requests forwarded to messaging channels
- **Timeout**: Configurable (default 30 min)
- **Node-level approvals**: Separate node approval settings

### II-Agent Implementation
- **2-tier decisions**: `approved` / `denied`
- **WebSocket flow**: `ApprovalTool` emits `APPROVAL_REQUIRED` event -> frontend shows dialog -> user clicks Approve/Deny -> `approval_response` sent back
- **Polling**: Tool polls `_pending` dict every 0.5s for response
- **Timeout**: 120 seconds (auto-deny)
- **Frontend**: `ApprovalDialog` component with risk-level coloring (green/yellow/red)
- **No persistence**: Approvals are transient (in-memory dict)

### Gap Assessment: **50% covered**

| Feature | OpenClaw | II-Agent | Status |
|---------|----------|----------|--------|
| Approve/Deny | Yes | Yes | Equivalent |
| Allow-always (permanent) | Yes | No | Gap |
| Gateway RPC | Full RPC API | WebSocket event | Simpler |
| Chat command (/approve) | Yes | No | Gap |
| Approval persistence | Stored in state | In-memory only | Gap |
| Channel forwarding | To messaging platforms | WebSocket only | Gap |
| Timeout | 30 min configurable | 120 sec fixed | Gap |
| Risk level display | Not explicit | Low/Medium/High with colors | II-Agent ahead |
| Scope-based access control | operator.approvals scope | No access control | Gap |
| Node-level approvals | Separate node settings | Not applicable | Gap |

**Recommendation**: Medium priority.
- Add `allow-always` tier that persists approved patterns to DB
- Increase timeout to configurable value (default 5 min)
- Consider storing approval history in `spinedb.approval_log` table

---

## 7. Bootstrap Context

### OpenClaw Implementation
- **8 workspace files**: SOUL.md, MEMORY.md, HEARTBEAT.md, TOOLS.md, IDENTITY.md, USER.md, BOOTSTRAP.md, AGENTS.md
- **2 modes**: `full` (all files loaded) and `lightweight` (heartbeat only loads HEARTBEAT.md)
- **Run kinds**: `default`, `heartbeat`, `cron` (each gets different context)
- **File caching**: Workspace file cache with inode/dev/size/mtime identity
- **Boundary-safe reads**: Max 2MB, truncation at line boundaries
- **Per-file char limits**: Configurable limits per bootstrap file
- **Heartbeat filtering**: Lightweight mode excludes SOUL, MEMORY, SKILLS for speed

### II-Agent Implementation
- **3 sources**: `soul_text` (SOUL), skill markdown (SKILL), `memory_summary` (MEMORY scratchpad)
- **1 mode**: Always full context
- **Loading**: `build_system_prompt()` concatenates all sections with `"\n\n".join()`
- **No file caching**: Loaded from DB each time
- **No char limits**: No truncation on bootstrap context

### Gap Assessment: **35% covered**

| Feature | OpenClaw | II-Agent | Status |
|---------|----------|----------|--------|
| SOUL.md | Yes | soul_text column | Equivalent |
| SKILL.md | Yes | PgSkill table | Equivalent |
| MEMORY.md | Yes | memory_summary (scratchpad) | Partial |
| HEARTBEAT.md | Yes | Not implemented | Gap |
| TOOLS.md | Yes | Not implemented | Gap |
| IDENTITY.md | Yes | Not implemented | Gap |
| USER.md | Yes | Not implemented | Gap |
| BOOTSTRAP.md | Yes | Not implemented | Gap |
| AGENTS.md | Yes | Not implemented | Gap |
| Full/lightweight modes | Yes | No (always full) | Gap |
| File caching | inode/mtime | N/A (DB) | N/A |
| Char limits | Per-file configurable | None | Gap |
| Run kinds | default/heartbeat/cron | N/A | Gap |

**Recommendation**: Low-medium priority. Most of the missing files are for advanced multi-agent/heartbeat scenarios. Consider:
- Add `tools_context` and `identity_text` columns to `PgAgent` for TOOLS.md and IDENTITY.md equivalents
- Implement lightweight context mode when heartbeat system is added

---

## 8. Model Selection & Routing

### OpenClaw Implementation
- **30+ providers**: Anthropic, OpenAI, Google, Groq, Cerebras, Mistral, xAI, LMStudio, and many more
- **Fuzzy matching**: Levenshtein distance tolerance (max 3), typo correction ("claud" -> "claude")
- **Alias system**: Provider aliases (z.ai -> zai, bedrock -> amazon-bedrock)
- **Score-based ranking**: Full/provider/model match weights, variant penalties/bonuses
- **Session-level overrides**: Per-session model override with thread inheritance
- **Allowlist filtering**: Per-agent model restrictions
- **Thinking levels**: off/minimal/low/medium/high/xhigh/adaptive
- **/model command**: Interactive model switching via chat
- **Directive handling**: Model picker UI with fuzzy search

### II-Agent Implementation
- **5 providers**: Anthropic (default), Chutes/DeepSeek/Qwen, Gemini, OpenAI, Ollama
- **Exact match**: Provider detected by model name prefix (no fuzzy matching)
- **No alias system**: Direct string matching
- **No session overrides**: Model fixed per agent definition
- **Thinking tokens**: Integer budget (0 = off, or specific count like 10000/32000)
- **Routing config**: Simple/complex model with threshold (stored but not fully wired at runtime)
- **Frontend**: Grouped model dropdown (Claude first, then Chutes, Gemini, OpenAI, Ollama)

### Gap Assessment: **30% covered**

| Feature | OpenClaw | II-Agent | Status |
|---------|----------|----------|--------|
| Provider count | 30+ | 5 | Gap |
| Fuzzy model matching | Levenshtein + scoring | Exact prefix match | Gap |
| Provider aliases | Extensive mapping | None | Gap |
| Session model override | Per-session + thread inherit | Not implemented | Gap |
| /model command | Interactive switching | Not implemented | Gap |
| Model allowlist | Per-agent restrictions | Not implemented | Gap |
| Thinking levels | 7 levels | Token budget (integer) | Different approach |
| Routing (simple/complex) | Not explicit (via profiles) | routing_config JSONB | II-Agent ahead |
| Fallback models | Configurable per-agent | Chutes client only | Gap |
| Default model | Configurable | claude-sonnet-4 hardcoded | Gap |
| Anthropic-first | Default provider | Default provider | Equivalent |

**Recommendation**: Low priority for MVP. The 5-provider support covers the main use cases. Consider:
- Add model allowlist to `PgAgent` for restricting available models
- Add session-level model override (stored in `PgAgentSession.model_override`)

---

## 9. Channel System (Messaging Platforms)

### OpenClaw Implementation
- **8 platforms**: Telegram, WhatsApp, Discord, IRC, Google Chat, Slack, Signal, iMessage
- **Plugin architecture**: `ChannelPlugin` with 15 adapter types (MessagingAdapter, StreamingAdapter, ThreadingAdapter, CommandAdapter, MentionAdapter, GroupAdapter, DirectoryAdapter, SecurityAdapter, HeartbeatAdapter, StatusAdapter, SetupAdapter, PairingAdapter, OutboundAdapter, GatewayAdapter, AgentToolFactory)
- **Catalog system**: Plugin discovery from npm packages, workspace, global, bundled locations
- **Multi-account**: Account ID support for multi-account setups
- **Message routing**: Thread management, DM/group routing, @mention parsing
- **Security**: Per-channel auth/permission validation

### II-Agent Implementation
- **1 channel**: WebSocket (browser-based)
- **No plugin architecture**: Direct WebSocket handler in `ws_server.py`
- **No multi-platform**: Browser-only

### Gap Assessment: **5% covered**

**Recommendation**: **Intentionally deferred**. II-Agent is designed as a web-based agent creator. Multi-channel support is a separate project. The WebSocket channel is sufficient for the current use case.

---

## 10. Cron / Scheduling System

### OpenClaw Implementation
- **Schedule types**: One-shot (`at`), interval (`every`), cron expressions with timezone support
- **Job types**: `agentTurn` (run agent), `systemEvent` (trigger event)
- **Delivery modes**: `none`, `announce` (to channel), `webhook` (HTTP POST)
- **State tracking**: Execution outcomes, delivery status, consecutive errors, backoff
- **Failure alerts**: After N consecutive errors, configurable cooldown
- **Service API**: Full CRUD + force-run + wake + list/filter
- **Session isolation**: `"main"` (shared) or `"isolated"` (job-specific)
- **Gateway integration**: 7 RPC methods for cron management

### II-Agent Implementation
- **None**. No scheduling system exists.

### Gap Assessment: **0% covered**

**Recommendation**: Low priority for MVP. Consider for Phase 5+:
- Basic cron support via `PgAgent.cron_config` JSONB column
- APScheduler or Celery Beat for Python-based scheduling
- Useful for periodic research agents, monitoring agents

---

## 11. Heartbeat System

### OpenClaw Implementation
- **Purpose**: Periodic "keep-alive" check with optional task delivery
- **Default interval**: 30 minutes
- **HEARTBEAT.md**: Agent reads this file for pending tasks
- **Token stripping**: Strips `HEARTBEAT_OK` to prevent unnecessary delivery
- **Empty detection**: Skips API call if HEARTBEAT.md is empty/comments-only
- **Lightweight context**: Heartbeat runs use reduced context (no SOUL, no MEMORY, no SKILLS)
- **Session management**: Doesn't extend idle timeout
- **Channel delivery**: Configurable per-channel (show alerts, show OK, use indicators)

### II-Agent Implementation
- **None**. No heartbeat system exists.

### Gap Assessment: **0% covered**

**Recommendation**: Low priority for MVP. Heartbeats are primarily useful for always-on personal assistant scenarios with messaging channels. Not critical for a web-based agent creator.

---

## 12. Gateway (RPC API)

### OpenClaw Implementation
- **100+ RPC methods** organized into: System (8), Channels (2), TTS (6), Config (6), Approvals (5), Wizard (4), Models/Agents (14), Skills (4), Updates (5), Sessions (6), Cron (7), Nodes (16), Heartbeat (4), Chat (6)
- **28 gateway events** (connect, agent, chat, presence, tick, etc.)
- **WebSocket-based** with client authentication and scoping
- **Client modes**: Backend, frontend, extension
- **Real-time events**: Bidirectional event streaming

### II-Agent Implementation
- **11 REST endpoints**: Agent CRUD (5), Skill CRUD (5), Session listing (1)
- **WebSocket**: `init_agent`, `query`, `stop_agent`, `approval_response`, `ping`/`pong`
- **No RPC framework**: Direct FastAPI routes + WebSocket message handling
- **No gateway events**: Events are one-directional (server -> client)

### Gap Assessment: **15% covered**

**Recommendation**: Low priority. The REST + WebSocket approach is sufficient for a web frontend. Consider:
- Add more REST endpoints as features grow (config, status, health)
- Standardize WebSocket message format

---

## 13. Subagent Lifecycle

### OpenClaw Implementation
- **Tools**: `sessions_spawn` (create subagent), `subagents` (manage), `sessions_list`, `sessions_history`, `sessions_send`, `session_status`
- **Context engine integration**: `prepareSubagentSpawn()` sets up child context, `onSubagentEnded()` cleans up
- **Controls**: Kill, steer, depth tracking
- **Session isolation**: Parent/child session keys with TTL
- **Rollback**: Rollback handle if spawn fails after preparation

### II-Agent Implementation
- **ROWBOAT coordinator**: Existing multi-agent system (separate from OpenClaw-inspired work)
- **No session-spawn tool**: Agent can't create subagents via tools
- **No context engine integration**: No subagent lifecycle hooks

### Gap Assessment: **30% covered**

**Recommendation**: Medium priority for advanced use cases. The ROWBOAT coordinator provides basic multi-agent capability. Consider:
- Adding `sessions_spawn` equivalent as a tool category
- Integrating subagent context with `MemoryManager`

---

## Priority Matrix

### Critical (implement in next phase)
1. **Memory System Enhancement** - Add hybrid search (pgvector + PostgreSQL FTS), implement real `memory_search` tool
2. **Skill Eligibility** - Add requirements metadata to skills, runtime eligibility checking

### Important (implement when needed)
3. **Tool Profiles** - Add profile system (minimal/coding/full) for tool gating
4. **Approval Persistence** - Store approval decisions, add `allow-always` tier
5. **Context Engine Interface** - Define pluggable protocol, make current implementation the default
6. **Scan-and-Select Skills** - For agents with many skills, use OpenClaw's selective loading pattern

### Nice-to-Have (future phases)
7. **Model Fuzzy Matching** - Levenshtein distance, alias support
8. **Session Model Override** - Per-session model switching
9. **Additional Bootstrap Files** - IDENTITY.md, USER.md equivalents
10. **Configurable Approval Timeout** - Replace hardcoded 120s

### Intentionally Deferred
11. **Multi-Channel Support** - Not needed for web-based agent creator
12. **Cron/Scheduling** - Not critical for interactive agent use case
13. **Heartbeat System** - Not needed without always-on channels
14. **Gateway RPC** - REST + WebSocket is sufficient
15. **Node Management** - Not applicable to web architecture

---

## Concept Mapping (Final)

```
OpenClaw (TypeScript)                    II-Agent (Python + PostgreSQL)
=========================================  ====================================
~/.openclaw/openclaw.json             ->  spinedb.agent table (PostgreSQL)
  agents.list[].model                 ->    model_name column
  agents.list[].identity              ->    name, description columns
  agents.list[].tools                 ->    tool_config JSONB (6 categories)
  agents.list[].skills                ->    spinedb.skill table (playbooks)

~/.openclaw/workspace/
  SOUL.md                             ->  PgAgent.soul_text column
  SKILL.md files                      ->  PgSkill rows (name/desc/skill_text)
  MEMORY.md                           ->  PgWorkingSessionState.scratchpad
  HEARTBEAT.md                        ->  (not implemented)
  TOOLS.md                            ->  (not implemented)
  IDENTITY.md                         ->  (not implemented)
  USER.md                             ->  (not implemented)
  BOOTSTRAP.md                        ->  (not implemented)
  AGENTS.md                           ->  (not implemented)

~/.openclaw/state/sessions/
  {key}.jsonl                         ->  spinedb.agent_session + agent_message

~/.openclaw/state/cron/
  jobs.json                           ->  (not implemented)

src/agents/tool-catalog.ts            ->  agent_builder.py assemble_tools_from_config()
  25 tools, 11 sections, 4 profiles   ->    6 categories, boolean toggles
  allow/deny policies                 ->    on/off per category

src/context-engine/ (pluggable)       ->  LLMSummarizingContextManager (fixed)
  ContextEngine interface             ->    ContextManager ABC (internal)
  bootstrap/ingest/assemble/compact   ->    count_tokens/apply_truncation

src/memory/ (96 files)                ->  MemoryManager (memory_manager.py)
  sqlite-vec + FTS5 + hybrid search   ->    pgvector (cosine only)
  6 embedding providers               ->    Single dimension (384)
  MMR + temporal decay                ->    None
  memory_search + memory_get tools    ->    SimpleMemoryTool (scratchpad)

src/auto-reply/reply/commands-approve ->  ApprovalTool + approval-dialog.tsx
  allow-once / allow-always / deny    ->    approved / denied
  Gateway RPC + /approve command      ->    WebSocket event + polling

src/auto-reply/reply/model-selection  ->  create_client_from_config()
  Fuzzy matching, 30+ providers       ->    Exact prefix match, 5 providers

src/channels/ (8 platforms)           ->  WebSocket only
src/cron/ (scheduling)                ->  (not implemented)
src/auto-reply/heartbeat.ts           ->  (not implemented)
src/gateway/ (100+ RPC methods)       ->  REST (11 endpoints) + WebSocket
```

---

## Summary Statistics

| Metric | OpenClaw | II-Agent |
|--------|----------|----------|
| Source files (approx) | 500+ | ~80 |
| Memory files | 96 | 3 (manager + tool + models) |
| Tool definitions | 25 core tools | 20+ tools in 6 categories |
| Messaging platforms | 8 | 1 (WebSocket) |
| Embedding providers | 6 | 1 (pgvector dimension) |
| Bootstrap files | 8 | 3 (SOUL + SKILL + MEMORY) |
| RPC/API methods | 100+ | 11 REST + 5 WS messages |
| Context engine modes | Pluggable (N) | 3 fixed strategies |
| Model providers | 30+ | 5 |
| Approval tiers | 3 | 2 |
| Cron capabilities | Full scheduler | None |
| Profile system | 4 profiles | None |

---

*Analysis based on source code review of both codebases as of 2026-03-07.*
