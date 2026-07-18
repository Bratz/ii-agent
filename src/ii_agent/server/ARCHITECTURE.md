# `src/ii_agent/server/` — Architecture

Result of the `ws_server.py` extraction (`tasks/ws-extraction-todo.md`,
Phases 1–6). The original 7,848-line monolith is now a 3,216-line file
that owns one responsibility — the `/ws` WebSocket endpoint and its 5
support functions — plus everything is delegated to this package.

## Layout

```
src/ii_agent/server/
├── __init__.py              package docstring
├── ARCHITECTURE.md          ← you are here
├── app.py                   placeholder (FastAPI() construction stays in ws_server.py)
├── constants.py             import-time constants
├── state.py                 module-level mutable singletons
├── deps.py                  shared helpers + lazy shims
├── lifespan.py              startup hooks
├── routers/                 one APIRouter per HTTP-route domain (12 modules, 65 routes)
│   ├── system.py              /api/models, /api/mcp/status, /api/oauth/status
│   ├── uploads.py             /api/upload
│   ├── sessions.py            /api/sessions/*
│   ├── profile.py             /api/profile (GET + POST)
│   ├── greeting.py            /api/greeting (agent-aware Haiku-cached)
│   ├── agents.py              /api/agents/* (CRUD + sessions + subagent runs)
│   ├── skills.py              /api/agents/{id}/skills/* (by-name first)
│   ├── workflows.py           /api/workflows/*
│   ├── scheduled_tasks.py     /api/agents/{id}/scheduled-tasks/*
│   ├── offices.py             /api/offices/* (CRUD + workspace files)
│   ├── office_chat.py         /api/office-chat triad (chat / approval / SSE stream)
│   └── internal.py            /api/internal/* (pi-runner bridge)
└── websocket/
    └── bridge.py            _execute_bridge_tool — pi-runner tool dispatcher (~810 lines)
```

The `/ws` WebSocket handler itself remains in `ii-agent/ws_server.py`.
See "What's still in ws_server.py" below.

## Layer rules

`constants.py` → no imports from this package
`state.py`     → imports nothing from this package
`deps.py`      → imports `state`, `constants`
`lifespan.py`  → imports `deps`
`routers/*`    → import `deps`, `state`, `constants`; never each other
`websocket/*`  → imports `deps`, `state`, `constants`

If you find yourself adding a router-to-router import, you've discovered
shared business logic that belongs in `deps.py`.

## Office context propagation (post-OpenClaw-pattern fix)

The headless agent stack now follows OpenClaw's three-line pattern
(`src/cron/isolated-agent/run.ts`):

1. **Workspace is computed, not stored.** When a scheduled task fires,
   the daemon resolves `office_dir = workspace/offices/{office_device_id}/{office_slug}`
   from the task row and passes it to the factory.
2. **Transport is `cwd`, not env.** The bash bridge sets the subprocess's
   current working directory from the resolved office dir. The
   process-wide `os.environ["OFFICE_DIR"]` mutation pattern was removed
   in `routers/office_chat.py` (it was leaking across requests — a
   scheduled-task run could inherit the OFFICE_DIR of the last office-chat
   completed). Use `cwd` only.
3. **One code path.** `_session_device_map[session_uuid] = device_id` is
   populated by `HeadlessAgentFactory.create_headless_agent` whenever the
   caller passes `device_id`. Both the SSE office-chat handler and the
   `ScheduledTaskDaemon` pass it. The bash bridge's office-discovery
   logic works identically for both triggers.

Schema additions (Phase 6 follow-up):

  - `spinedb.scheduled_task.office_device_id` (nullable VARCHAR(64))
  - `spinedb.scheduled_task.office_slug`      (nullable VARCHAR(255))

Legacy scheduled tasks created without these columns continue to work —
they simply have no office binding and run in the server's cwd.

`HeadlessAgentFactory.create_headless_agent` now also writes `device_id`
to the new `memory.sessions` row, so `GET /api/sessions/{device_id}`
returns scheduled-task and office-chat sessions correctly. (Previously
all headless rows had `device_id = NULL` and the endpoint appeared
empty regardless of activity.)

## Module ownership

### `constants.py`

Import-time, never-mutated values. `MAX_TURNS`, `OFFICES_ROOT`,
`BRANDING_CONFIG`, `_PENDING_REPLY_TTL_SECONDS`, `_MAX_WORKSPACE_FILE_BYTES`.

### `state.py`

Process-wide **mutable** singletons. Containers are imported by name
elsewhere — mutation reaches the same object (lessons.md #2).

| Container | Type | Owners |
|---|---|---|
| `active_connections` | `Set[WebSocket]` | ws handler (still in ws_server.py) |
| `active_agents` | `Dict[WebSocket, BaseAgent]` | ws handler + bridge dispatcher + internal router |
| `active_tasks` | `Dict[WebSocket, asyncio.Task]` | ws handler |
| `message_processors` | `Dict[WebSocket, asyncio.Task]` | ws handler |
| `injection_pollers` | `Dict[WebSocket, asyncio.Task]` | ws handler |
| `active_mcp_wrappers` | `Dict[WebSocket, MCPClientWrapper]` | ws handler + reauth broadcast |
| `connection_to_session` | `Dict[WebSocket, UUID]` | ws handler + bridge dispatcher |
| `_session_device_map` | `Dict[str, str]` | bridge dispatcher (OFFICE_DIR discovery) |
| `_active_office_buses` | `Dict[str, RunEventBus]` | office_chat router + internal router (A2UI fan-out) |
| `_office_pending_reply` | `Dict[str, Dict]` | office_chat sticky-reply routing |
| `_GREETING_CACHE` | `Dict[tuple, dict]` | greeting router (Haiku response cache) |

**Phase 1 deferred:** `oauth_token_manager`, `global_args`, `_server_port`
remain canonical in `ws_server.py` (rebound at runtime; 48 read sites would
need refactor). `deps.py` reads them via lazy `_get_*()` shims.

### `deps.py`

Stateless helpers used by ≥ 2 routers, plus lazy shims for the deferred
globals. Categories:

- **Query / loop / sticky-reply heuristics:** `_estimate_query_complexity`,
  `_pending_reply_get/set/clear`, `_looks_like_awaiting_reply`
- **WebSocket I/O:** `send_event`, `send_error_event`,
  `_broadcast_reauth_needed`
- **Model routing:** `normalize_model_name`, `map_model_name_to_client`,
  `get_prompt_with_ui_mode`
- **Workspace / session:** `_resolve_session_workspace`,
  `_validate_session_owner`
- **Office filesystem:** `_office_path`, `_slugify`, `_prune_office_drops`
- **Singletons / shims:** `_get_agent_manager`, `_get_global_args`,
  `_get_oauth_token_manager`, `_get_oauth_available`
- **Office-chat helpers:** `_chunk_text`, `_markdown_to_blocks`

### `lifespan.py`

Currently registers `startup_db()` (PostgreSQL schema bootstrap). The
larger `startup()` hook (OAuth init, ChutesManager discovery, daemon
spawn) stays in `ws_server.py` because it rebinds `oauth_token_manager`
— deferred along with the global migration.

### `app.py`

Placeholder. The `app = FastAPI(...)` instance still lives in
`ws_server.py` because the `/ws` handler is registered there with
`@app.websocket("/ws")`. When the WebSocket handler moves out, the
FastAPI instance + `app.include_router(...)` calls move here.

### `routers/`

Each module exports a single `router: APIRouter`. `ws_server.py` mounts
them with `app.include_router(...)` in 5 phase-tagged blocks (one per
extraction phase). New routes for new domains belong in a new
`routers/<domain>.py`, not appended to an existing one.

**Route ordering note** (`skills.py` and similar): when a router has both
parameterized (`{skill_id}`) and literal (`by-name/...`) segments at the
same depth, register the literal first or FastAPI matches the literal
text as the parameter (lessons.md #3).

### `websocket/`

`bridge.py` holds `_execute_bridge_tool` — the central pi-runner tool
dispatcher (~810 lines, dispatches to bash, memory, banking MCP, canvas,
PDF, cron, email, sub-agents, sessions_send, sessions_history). It lives
under `websocket/` rather than `deps/` because it reads/writes the
WebSocket connection registry directly.

When the `/ws` handler is eventually moved here, this directory will
also contain `connection.py` (cleanup_connection + registries) and
`handler.py` (websocket_endpoint + create_agent_for_connection +
process_agent_messages + poll_inter_agent_injections + run_agent_async).

## What's still in `ws_server.py` (3,216 lines)

| Section | Lines | Why it stays |
|---|---|---|
| Imports + Phase-1..5 mount blocks | ~250 | App construction & router wiring |
| `app = FastAPI(...)` | 1 | Instance still defined here |
| `register_lifespan_hooks(app)` | 1 | Attaches `startup_db` from lifespan |
| Mutable rebound globals | 5 | `oauth_token_manager`, `global_args`, `_server_port` (Phase 1 deferral) |
| `startup()` hook | ~60 | Rebinds `oauth_token_manager`; ties into the deferred globals |
| `create_agent_for_connection` | ~300 | WS-handler support |
| `process_agent_messages` | ~170 | WS-handler support |
| `poll_inter_agent_injections` | ~110 | WS-handler support |
| `run_agent_async` | ~150 | WS-handler support |
| `cleanup_connection` | ~70 | WS-handler support |
| `websocket_endpoint` (`/ws`) | ~2500 | The single biggest unit; touches every state dict |
| `setup_workspace`, `main()`, `__main__` | ~95 | Process entry |

The file's *one* responsibility is now the WebSocket entry point.
Future "Phase 5b" can move that subsystem into `websocket/handler.py`,
but it's a self-contained move that needs end-to-end WS regression
testing (interrupts, subagent spawning, MCP tool calls, reconnection).

## How to add a new HTTP route

1. Decide which existing router the route belongs to.
2. Add a handler with the right `@router.<verb>(path)` decorator.
3. If the route uses a helper not currently in `deps.py` and shared
   with another router, add it to `deps.py` and import.
4. If the route needs a new module-level state container, add it to
   `state.py` and import by name (mutable containers only).
5. **Do not** add `@app.<verb>` decorators back to `ws_server.py` —
   future Phase 6 lint should reject these.

## How to verify after a change

```bash
cd ii-agent
python -c "import ws_server; print(len(ws_server.app.routes))"   # smoke
python -m pytest tests/ \
  --ignore=tests/llm/context_manager \
  --ignore=tests/test_browser_new_tools.py \
  --ignore=tests/test_message_history.py \
  --ignore=tests/test_pi_prompt_building.py \
  --ignore=tests/tools/test_bash_tool.py \
  --ignore=tests/tools/test_sequential_thinking_tool.py \
  --ignore=tests/tools/test_str_replace_tool.py -q
# Baseline (post-Phase-6): 384 passed, 16 failed, 18 skipped
# All 16 failures are pre-existing (skill eligibility + post-OpenClaw stale tests)
# — none touch src/ii_agent/server/*. Any other failure is a regression.
```
