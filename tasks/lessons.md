# Lessons Learned

## Auto-Wake + Approvals: Duplicate-Work Loop (2026-06-10)

**Problem:** A KYC Escalator in the `compliance-team` office wrote five identical escalation packets for the same customer ("Kavya Holdings") in one morning. Each run produced a fresh `drops/escalation_*.md`, a fresh PDF, and a fresh `request_approval` that timed out 5 minutes later — and the upstream caller kept auto-waking the Escalator with the same case. Storage filled with duplicates; no human ever saw a request.

**Root causes** (four interacting bugs):
1. **`ApprovalTool.run_impl` only applied `ask_fallback` policy in the bus-mode branch.** The legacy WebSocket-poll branch ignored it entirely, so any agent reaching that path was forced to "deny after 5 min timeout" regardless of agent config. `src/ii_agent/tools/approval_tool.py:323`.
2. **The audit context (`_device_id`, `_office_slug`, `_agent_id`, `_agent_name`, `_session_id`) and the `_ask_fallback` field were wired onto ApprovalTool only inside `if event_bus is not None:`** in `headless_factory.py:1068`. Cron-fired approvals therefore wrote audit rows with all-NULL context — when they wrote them at all.
3. **The legacy WebSocket-poll branch never called `record_approval_request`.** Audit rows existed for bus-mode only. Cron approvals were invisible in `memory.approvals`.
4. **`sessions_send._try_auto_wake` had no dedup.** When a prior headless run died with a `request_approval` still pending in the DB, the next inter-agent message spawned a fresh agent that re-ran the entire workflow — including creating new artifacts and queuing another approval. The pending row was the canonical "in-flight" signal but nobody read it.

**Fix:**
1. **Hoist `ask_fallback` out of the bus-mode-only branch** in `approval_tool.py` so the `"full"` and `"allowlist"` auto-approve paths fire regardless of delivery mode.
2. **Add `record_approval_request` + `record_approval_decision` calls to the legacy branch** so every invocation leaves an audit row, even with no event bus.
3. **Restructure `headless_factory.py:1066`** so audit context and `_ask_fallback` always wire onto ApprovalTool; only the `_event_bus` reference and SessionsSendTool wiring stay conditional. Added fallback for `agent_name` via `agent._agent_def["name"]` to close a NULL-name gap on certain spawn paths.
4. **Add a pre-spawn dedup check** in `sessions_send._try_auto_wake` (`src/ii_agent/tools/sessions_send_tool.py:799`): if any `pending` approval row for this `agent_id` exists in the last 5 minutes, decline auto-wake with `"Agent X has a pending approval awaiting human decision"`. Fails open on DB errors.
5. **Move msg-task cleanup into the `finally`** of `run_agent_step` so exception paths (Pi killed externally, TimeoutError, generic Exception) cancel and drain the message pump before `loop.close()`. Closes the "Task was destroyed but it is pending! / Event loop is closed" race on Python 3.10 + Windows.

**Operational:** Persisted `ask_fallback="deny"` on all 34 active agents (previously NULL) via a one-shot UPDATE. Setting to `"full"` or `"allowlist"` is now an explicit per-agent decision, not a defaulted one.

**Rule for future auto-wake-capable agents:**
- Any agent that can be auto-waked AND can call `request_approval` MUST have an explicit `ask_fallback` setting in its `tool_config`.
- `"deny"` (default) means "if no human answers in 5 minutes, refuse the action and stop". Safe for customer-facing or compliance workflows.
- `"full"` means "auto-approve without waiting" — only for trusted background agents that need to act without human review.
- `"allowlist"` means "auto-approve if the command matches a per-device allowlist entry" — useful for partial trust.

**Detection:** The smoking gun for this class of bug is `SELECT status, count(*) FROM memory.approvals WHERE requested_at > now() - interval '24 hours' GROUP BY status;` returning only `timed_out` (or returning `pending` rows older than `APPROVAL_TIMEOUT_SECONDS = 300s`). If every approval times out, either (a) no human UI is connected, or (b) wiring is broken. Either way the agent fleet is running open-loop.

## Agent Harness Reviews: Scope to PiNativeAgent Only (2026-04-18)

**Rule:** When the user asks for architecture, design, or code review of "the agent harness" / "the agent framework" / "PI", default to reviewing `src/ii_agent/agents/pi_native_agent.py` and its collaborators (`tools/pi/pi_session.py`, banking bridge, inter-agent queues). Do NOT review `anthropic_fc.py` unless the user explicitly asks, or unless a concrete comparison point is needed to explain a PiNativeAgent decision.

**Why:** PiNativeAgent is the canonical harness the user cares about. AnthropicFC is a secondary/legacy path in this project's context. Including it in reviews dilutes the signal and wastes context.

**Applies to:** all future turns in this workspace unless the user overrides.

## CORE PRINCIPLE: Always Align with OpenClaw (2026-04-04)

**Rule:** Before building any multi-agent feature, check OpenClaw's architecture at `C:\Users\BHATTACHARYAMrSUBRAT\AVD5\openclaw\`. Replicate its model rather than inventing new patterns. Key OpenClaw docs:
- `docs/concepts/multi-agent.md` — agent isolation, per-agent workspaces
- `docs/concepts/session-tool.md` — `sessions_send`, `sessions_spawn`, ping-pong
- `docs/reference/session-management-compaction.md` — JSONL transcripts, sessions.json
- `docs/reference/transcript-hygiene.md` — provider-specific repairs

**OpenClaw's core principles:**
1. **Each agent has its own JSONL transcript** at `~/.openclaw/agents/<agentId>/sessions/<sessionId>.jsonl`
2. **No shared `conversation_so_far` blob** passed between agents — each agent discovers context from shared state
3. **Inter-agent messages** are plain UTF-8 strings stored in each agent's own transcript
4. **Compaction** only happens when context window fills — full replies preserved until then
5. **Gateway is source of truth** — UIs query the Gateway, not local files directly

## A2UI Component Vocabulary: OpenClaw v0.8 Only (2026-04-05)

**Problem:** Canvas tool advertised AG-UI "rich" component types (DataTable, MetricCard, StatusIndicator, Chart, etc.) that were NOT part of A2UI. Frontend had 300+ lines of custom renderers for them, causing clash ("AG-UI flat component layout detected"), render loops, and crashes (`data.map is not a function`).

**OpenClaw's actual A2UI vocabulary** (from `openclaw/apps/shared/OpenClawKit/Tools/CanvasA2UI/bootstrap.js`): 18 native A2UI v0.8 components only — Layout (Row, Column, Card, Divider, Tabs, List, Modal), Text/Media (Text, Image, Icon, Video, AudioPlayer), Input (Button, TextField, CheckBox, MultipleChoice, Slider, DateTimeInput). No DataTable, no MetricCard, no Chart. Dashboards are composed from Card + Row + Column + Text primitives.

**Fix:**
1. `canvas_tool.py` — Replaced `RICH_COMPONENT_TYPES` with `A2UI_V08_COMPONENTS` (the 18 native types). Tool description now says "ONLY use A2UI v0.8 types". Deleted all `_expand_*` rich-component expansion methods (~290 lines). Added `_reject_rich_components` that replaces disallowed types with a caption warning.
2. `a2ui-surface.tsx` — Deleted AG-UI registry lookup (`isAGUIComponent`, `getAGUIComponent`), AG-UI types set, AGAlertBanner, AGMetricCard, AGAccordion, AGDataTable, ErrorBoundaryFallback, UnknownComponentCard, and all Tier 2 rich-type renderers (~300 lines). Kept only: Text, Row, Column, Card, Button, TextField, CheckBox, Image, Divider, Tabs, List + the A2UI v0.8 primitives. Unknown types render as a yellow warning caption.

**Why:** OpenClaw proves dashboards work beautifully with just 18 primitives. One vocabulary = one renderer = zero clash. Less code to maintain.

## Office Chat Architecture: OpenClaw-Aligned (2026-04-04)

**Problem:** Our initial office chat passed `conversation_so_far` (concatenated agent replies) to each chained agent. This required aggressive truncation (reply[:500]) and didn't match OpenClaw.

**Fix:** Removed `conversation_so_far` from chained agent instructions. Instead, chained agents now discover context from shared office state (OpenClaw pattern):
- `log.md` holds rich agent responses (up to 1500 chars each)
- `drops/` contains generated files
- `office_memory/` has shared team findings
- Agents run `bash: tail -50 $OFFICE_DIR/log.md` to see upstream work

**Why this works:** Matches OpenClaw's per-agent-transcript model. Each agent has its own session, pulls context on demand, doesn't receive pre-packaged blobs.

## Token Usage Tracking — Streaming Events Are Cumulative (2026-04-03)

**Pattern:** Pi SDK streaming events (`message_update`, `content_block_delta`) contain `message.usage` fields, but these are **cumulative** (running totals for the current API call), NOT incremental. Adding them on every chunk inflates token counts 100-500x.

**Rule:** Only count usage from **final** events:
- `message_end` — final usage for one message
- `api_response` / `request_end` — per-API-call final usage

**Skip these:** `message_update`, `content_block_delta`, `content_block_start`, `content_block_stop`, `message_start`, `turn_end`

**Additional issue:** The `message_end` usage values from Pi SDK (`in=10 out=443`) appear to be metadata (possibly content block counts), not real token counts. The accurate source is Pi's own summary: `PiNativeAgent completed: tokens_in=X tokens_out=Y`. Consider using Pi's final summary instead of streaming events for accurate billing.

## Silent Exception Handling Hides Failures (2026-04-03)

**Pattern:** Bare `except: pass` blocks in headless_factory.py silently swallowed critical failures:
- `MemoryManager()` init → `memory_manager_inst = None` → no memory tools added
- `create_session()` → FK constraint violations on first write
- `search_memories()` → method doesn't exist, silently returns None

**Rule:** Always log at ERROR level when a critical subsystem fails. Use `except Exception as e: logger.error(...)` instead of bare `except: pass`.

## OFFICE_DIR and Bash Tool CWD (2026-04-03)

**Pattern:** Office agents' bash tools had `cwd` set to the headless workspace (`~/.ii-agent/headless/...`), not the office directory. So `log.md`, `board.md` etc. resolved to wrong locations.

**Rule:** After creating a headless agent for office context, override `bash_tool.workspace_root = office_dir` to match the WebSocket path behavior.

## Office Chat Routes User Replies to Default Agent, Not Last Speaker (2026-05-01)

**Pattern:** A multi-turn human-in-the-loop flow (Repair Specialist proposes
patch → user approves → Repair submits) was broken because the user's
"Yes, submit" reply was routed to the office's first agent (Intake
Concierge), not to Repair Specialist who was waiting. Intake had no
context, asked clarifying questions, auto-chained back to Repair with a
confused message. Approval was lost.

**Root cause:** `office_chat_stream` uses `agent_name` from the URL,
which the JARVIS UI pins to the office's primary agent. There is no
"agent X is awaiting reply" state.

**Rule:** Any human-in-the-loop pattern needs sticky reply routing. After
each chain, if the last agent's reply contains `[PROPOSE]`, ends with `?`,
or includes "approve?" / "yes/no?" phrases, set
`_office_pending_reply[device_id:office_slug] = agent_id` (with TTL).
On the next user message, override the URL `agent_name` if a sticky target
is set. Clear when consumed or when the user explicitly types `@OtherAgent`.

## Pi Reaches for Tools NOT in Its Toolbelt When Confused (2026-05-01)

**Pattern:** Repair Specialist (whose enabled_tools is `[read_skill,
list_banking_apis, get_api_structure, invoke_banking_api, sessions_send,
message_user]`) tried `bash` and `office_memory` when reached via
inter-agent message with confusing context. Each call failed with "Tool
not found" but burned ~3s. Same pattern as the compilation turn before
we hardened it.

**Rule:** Whitelisted-toolbelt agents need an explicit "Tool floor"
section in their soul listing both what they CAN call AND what they
must NOT call. Pi's training prior leans toward bash/office_memory for
"let me check the shared state" reflexes, even when those tools aren't
registered. Repeat the negative list inline in the soul.

## ID Truncation in Display vs Storage (2026-05-01)

**Pattern:** User pasted `PMT-E596700F9C6E4` (14 hex) while the actual
DB row was `PMT-E596700F9C6E47` (15 hex). Mock returned NOT_FOUND, repair
queue was empty, smoke test was a no-op for ~30 minutes before noticing.

**Rule:** Any UI/log/copy-paste path that handles agent-generated IDs
must preserve the FULL string. Better: prefix IDs with their length
contract in docs (`PMT-{14_hex_chars}`). When debugging "not found"
errors, ALWAYS verify the ID character count against the schema before
chasing other causes.

## Mock Race Conditions Need Atomic Test Fixtures (2026-05-01)

**Pattern:** BaNCS mock auto-progresses payments through state machine
every 200ms. By the time `POST /admin/inject/{id}/repair` lands, the
payment may already be SETTLED (terminal). Inject only modifies pending,
which is read by the next tick — if no next tick happens, no effect.

**Rule:** Any mock with auto-progression timers needs:
1. Env-var override for the tick delay (e.g. `BANCS_TICK_DELAY=5`).
2. Atomic fixture endpoint (e.g. `/admin/seed-repair`) that creates a
   record AND sets the desired terminal-or-stuck state in one call.
   Bypasses the race entirely.
3. Status-check endpoint to verify state before testing.

Otherwise tests are flaky and developers waste time debugging "the
inject didn't take" when the real issue is timing.

## Frontend UI Drifts From Backend Output Shape (2026-05-01)

**Pattern:** Backend's `GET /api/offices/{id}/{slug}` had grown to return
`drops`, `handoffs`, `log_entries`, `decisions` — but JARVIS sidebar's
"files" tab only rendered 3 of them. Charter wasn't even fetched
(separate endpoint existed). Memory Timeline regex matched the OLD
log.md format (`[HH:MM] Agent: text`) but log.md now writes
`[HH:MM] **Agent Name** (turn N):` with body on next lines — every entry
silently dropped → "No activity yet."

**Rule:** When backend output shape changes, audit ALL frontend
consumers of that endpoint in the same PR. Add a TypeScript interface
that's the source of truth for the shape, and let the compiler complain
when fields are added but not displayed. For regex-based parsers, write
a fixture-based test that breaks when the format changes.

## Auto-progression Tickers Hide Test Fixtures (2026-05-01)

**Pattern:** Saw `PMT-...` IDs in the DB — all SETTLED. None available
for repair testing. The mock's 200ms ticker walked them through the
happy path before any inject could land.

**Rule:** When designing test/mock infrastructure with timer-driven state,
default the timer to OFF (or very slow) for dev environments. Production
mocks emulating real systems can tick fast; local testing needs
observable, controllable transitions. A `TICK_DELAY` env var is the
minimum; an explicit `--no-auto-progress` mode is better.

