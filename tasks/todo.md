# ws_server.py — Architectural Debt (2026-04-25)

## Why this entry exists
Three undefined-name bugs hit `ws_server.py` in a single session:
- `_db_model` referenced at line ~1127 before its assignment at line ~1184 (websocket setup → Pi branch)
- `model_id` referenced at line 650 — never defined; was `client.model_name` after a rename
- `II_AGENT_PORT=9000` env var declared in `.env` but never read by code (hardcoded `default=9001` at line 3345)

Pattern: **`ws_server.py` is 6500+ lines with zero static-analysis coverage**, so renames and refactors silently leave dangling references that only surface at runtime when a specific code path is exercised.

## P1 — Add `mypy --strict` to CI for `ws_server.py`
- Catches every undefined-name issue at commit time
- Catches type mismatches that currently rely on runtime
- ~1 day to add the CI step + fix existing failures (likely 50-100 errors to triage initially)
- Concrete outcome: bugs like the three above become impossible to merge

## P2 — Decompose `ws_server.py` into route modules
- Current: 6500 lines in one file, all FastAPI routes + WebSocket + agent setup mixed
- Proposed split:
  - `routes/agents.py` — `/api/agents` CRUD
  - `routes/sessions.py` — `/api/sessions/*` including the new `/files` endpoints
  - `routes/offices.py` — `/api/offices/*`
  - `routes/workflows.py` — `/api/workflows/*`
  - `routes/files.py` — file serving, uploads
  - `routes/internal.py` — `/api/internal/*`
  - `routes/ws.py` — WebSocket endpoint + `create_agent_for_connection`
  - `app.py` — assembly + middleware + global handlers
- ~1 week to do safely (each route module split + tests + manual smoke against existing UI)
- Reduces blast radius for any single change; static analysis becomes manageable per-module

## P3 — Inventory all dead env vars in `.env`
- `II_AGENT_PORT=9000` is one example — declared but unread
- Likely others (Keycloak placeholders are commented but not removed)
- Run a grep audit, prune dead vars, document the rest

---

# Persistent Browser Profiles for BaNCS Automation (2026-04-19)

## Goal
Give PiNativeAgent a profile-backed persistent browser so it can drive TCS BaNCS demo (`https://demoapps.tcsbancs.com/branchportal`) with a manually-authenticated session that survives restarts. Port the **architecture** from OpenClaw (named profiles, ARIA refs, manual-login workflow), not the implementation (OpenClaw's Node HTTP bridge).

## Why this path (decided 2026-04-19, after two reversals)
- ii-agent ALREADY has Python Playwright wired up in `src/ii_agent/browser/browser.py`
- 13 BrowserTool classes already registered in `agent_builder.py:687-723`
- Python Playwright's `launch_persistent_context(user_data_dir=...)` replaces most of OpenClaw's `chrome.ts`
- OpenClaw's HTTP bridge is a Node-only necessity we don't need (Python calls Playwright directly)
- No new runtime, no 5th service, no pnpm monorepo, no two-stack debug

## Lesson captured
Path B ("keep OpenClaw Node bridge, wrap in Python HTTP client") was rejected when we realized the bridge only exists because OpenClaw's agents are in Node. ii-agent's Python agents don't need a bridge — they own the Playwright instance directly. "Align with OpenClaw" means the architecture pattern (persistent profiles, ARIA-ref addressing, manual-login workflow), not the HTTP bridge mechanism.

## MVP scope
**In:** persistent profiles on disk, named profile registry, ARIA snapshot, cookies get/set, dialog auto-dismiss, file-chooser auto-fill, profile CLI, manual-login helper, one BaNCS flow.
**Deferred:** AI visual snapshot (only port if ARIA proves insufficient on real BaNCS), trace recording, geolocation spoofing, HTTP credentials, read-only mode, audit middleware, transactional flows.

## Phases

### Phase 0 — Verify current browser works (0.25 day) [DONE 2026-04-19]
- [x] Confirm `playwright install chromium` has run — was NOT installed in .venv; installed it (chromium-headless-shell 1208, 108 MB)
- [x] Probe at `tests/probe_browser_baseline.py` navigates example.com, captures title + URL + screenshot
- [x] Output verified: title 'Example Domain', url 'https://example.com/', screenshot 1000+ bytes
- [x] Baseline locked. Existing ephemeral-context code path works end-to-end.

### Phase 1 — Persistent context + profile registry (0.5 day) [DONE 2026-04-19]
- [x] `src/ii_agent/browser/profiles.py` — ProfileInfo, create/get/list_profiles/delete/root_dir, JSON-backed registry, atomic write, validated names, trash-on-delete
- [x] `BrowserConfig.profile_name: Optional[str]` with docstring; `__init__` rejects both `cdp_url` + `profile_name` set
- [x] `Browser._init_browser()` — new persistent branch using `launch_persistent_context(user_data_dir=...)`; ephemeral path unchanged
- [x] `Browser.close()` — handles `context`-only teardown for persistent path (no `playwright_browser`)
- [x] `tests/test_browser_profiles.py` — 14 unit tests, all pass
- [x] `tests/probe_browser_persistent.py` — real-Chromium probe; cookie persists across browser restart
- [x] Phase 0 baseline probe still passes (backward compat verified)

**Note:** Trash uses `YYYYMMDDTHHMMSSZ` (no colons) — Windows path compat.
**Note:** Chromium treats cookies without `expires` as session cookies — they die on context close. Probe sets `expires=+30d` explicitly. Real BaNCS login will follow whatever the site sends, so this behavior is transparent to users.

### Phase 2 — New browser tools (1 day) [DONE 2026-04-19]
- [x] `BrowserAriaSnapshotTool` — returns flat node list with semantic refs (a1/a2/...); uses CDP `Accessibility.getFullAXTree` because Playwright 1.58 removed `page.accessibility` from the Python API
- [x] `BrowserGetCookiesTool` — `context.cookies()` with optional origin filter
- [x] `BrowserSetCookiesTool` — `context.add_cookies()` with graceful error on validation failure
- [x] `BrowserArmDialogTool` — one-shot dialog handler (accept/dismiss, prompt_text)
- [x] `BrowserArmFileChooserTool` — one-shot filechooser with path existence validation
- [x] Wired into `agent_builder.py` lines 704-708 (imports) + 726-730 (instantiation)
- [x] `tests/test_browser_new_tools.py` — 14 unit tests with mocked Playwright, all pass
- [x] `tests/probe_browser_aria.py` — live ARIA from example.com, passes

**Design note:** ARIA uses CDP directly because Playwright 1.58 removed the `page.accessibility` namespace. Legacy path preserved so mocks and older Playwright continue to work. If ever upgraded, tool opportunistically re-uses the high-level API.

### Phase 3 — Profile CLI + login helper (0.5 day) [DONE 2026-04-19]
- [x] `scripts/browser_profile.py` — argparse CLI with create/list/delete/reset (--yes for non-interactive)
- [x] `scripts/browser_login.py` — headed persistent-context launcher, waits for user to close browser
- [x] `scripts/browser-login.ps1` — PowerShell wrapper resolving venv python + passing args through
- [x] `scripts/README.md` — new file with profile mgmt docs
- [x] `tests/test_browser_profile_cli.py` — 9 CLI tests pass
- [x] `ii-agent/pytest.ini` — minimal config anchors rootdir; fixes latent UTF-8-BOM-in-parent-pyproject.toml issue that was forcing `-c /dev/null` workaround on every pytest run
- [x] CLI smoke: create/list/delete round-trips cleanly with JSON/tab output
- [x] End-to-end login helper smoke deferred to Phase 4 (requires human interaction)

**Latent issue found:** `C:\Users\BHATTACHARYAMrSUBRAT\AVD5\awsbancs-mcp-server\pyproject.toml` (parent repo) starts with a UTF-8 BOM. pytest can't parse it and fails with `Invalid statement (at line 1, column 1)` when walking up for rootdir. Fixing the BOM at the source is still worth doing — captured as cleanup item below.

### Phase 4 — First BaNCS demo flow (1 day)
- [ ] Create `bancs-demo` profile
- [ ] Human logs into `demoapps.tcsbancs.com/branchportal` via login helper (handle whatever MFA/CAPTCHA the demo presents)
- [ ] Verify cookies persist after closing browser
- [ ] Define a minimal skill that:
  - Opens `bancs-demo` profile
  - Navigates to branchportal landing
  - ARIA-snapshots the page
  - Returns 3 facts (page title, main nav items, any visible account summary)
- [ ] Run via PiNativeAgent with `browser=True`
- [ ] Document failure modes: selector instability, session timeout, CSRF, iframe nesting, login page redirect loops

**Total estimated: 3.25 days.**

## Non-goals (do not scope creep)
- Read-only mode enforcement (revisit after Phase 4 data)
- Audit logging middleware (revisit after Phase 4 data)
- AI visual snapshot (`pw-ai.ts` port) — only do if ARIA proves insufficient
- Trace recording
- Multi-profile sharing between agents
- BaNCS transactional flows (transfers, approvals) — prove read-only first

## Open risks

1. **Chromium may not be installed in the ii-agent .venv** — Phase 0 resolves
2. **BaNCS demo may have bot-detection or rate limits** — Phase 4 surfaces
3. **ARIA may be insufficient** for BaNCS's UI (enterprise Java/JSP apps often render non-semantic tables). If Phase 4 hits this, we'd need to port OpenClaw's `pw-ai.ts` — adds ~2 days but stays in Python
4. **BaNCS demo session timeout** — if session dies mid-flow, need re-auth. Manual for MVP.
5. **Selector stability** — existing BrowserTools use index-based addressing. ARIA-ref addressing is more stable but requires teaching agents to use refs instead of indices. May need a new tool surface, not just a swap.

## Dispatch order
Phase 0 inline (quick probe, I run). Phases 1-3 sequential via subagents. Phase 4 is manual + interactive.

---

# Frontend P0 Gaps (2026-04-19)

## 1. Agent ownership tied to anonymous browser cookie [CRITICAL]

**Observed:** Agents + offices seeded by `scripts/setup_*.py` all use hardcoded `OWNER_ID=6c89d56b-e754-49b4-acda-eceb8bf24a8e`. Frontend's `useDeviceId` (`hooks/use-device-id.tsx:8-24`) generates a random UUID per browser and stores it in a `device_id` cookie. Any new browser sees zero agents/offices because the filter on `GET /api/agents?device_id=X` excludes rows.

**Root cause:** ownership is keyed to a browser cookie, not to an authenticated user identity. Clear the cookie → all your agents "disappear" (still in DB, invisible from any new session).

**Evidence backend auth was planned but abandoned:** JWT validation in `ws_server.py:925-928` is commented out. Frontend middleware enforces JWT; backend trusts the frontend.

**Fix (proper):** Finish backend JWT validation. Replace `device_id` filter on list endpoints with `current_user.id` derived from the validated JWT claim. Retain `device_id` only for per-browser session scoping (chat history), not ownership.

**Dev workaround (current, manual):** paste in browser console once per browser:
```js
document.cookie = "device_id=6c89d56b-e754-49b4-acda-eceb8bf24a8e; path=/; max-age=31536000; samesite=strict"; location.reload();
```

**Rejected alternatives** (so we don't re-litigate):
- `NEXT_PUBLIC_DEV_DEVICE_ID` env pin in `frontend/.env` + 5-line hook patch. Rejected 2026-04-19: bakes the architectural mistake (ownership-by-cookie) deeper and would need removal before any multi-user deploy. Manual cookie paste is the honest signal that this is broken and needs the proper fix.

**Size of proper fix:** ~2-3 days (backend JWT wire-up, endpoint migration from `device_id` filter to `current_user.id`, test coverage).

---

## 2. Browser tool — not viable for TCS BaNCS UI automation without port from OpenClaw [BLOCKER for BaNCS UI use-case]

**Observed:** `src/ii_agent/agents/agent_builder.py:687-723` registers 13 Playwright-based browser tools when `tool_config.browser=True`. Browser runs in-process, ephemeral (no profile on disk). `BrowserConfig.storage_state` exists in `src/ii_agent/browser/browser.py:58-82` but is **not wired** at instantiation (line 706 uses default config).

**Gap vs OpenClaw:** OpenClaw runs a standalone Chrome bridge service with named, disk-backed profiles (`~/.openclaw/profiles/<name>/`). Users sign in once manually; all subsequent agent calls inherit the session. ii-agent loses auth on every restart.

**Blockers for TCS BaNCS (ranked):**
1. No cookie / profile persistence — MFA auth dies on restart
2. No login skill pattern — credentials would end up in prompts (wrong)
3. Fragile index-based element selectors (`[0]`, `[1]`) fail on dynamic-ID enterprise UIs
4. Weak wait conditions — can't wait for text/network-quiet; async BaNCS forms race
5. No read-only mode — agent could hit "Approve Transfer" by accident
6. No audit trail — PCI-DSS/SOX incident waiting to happen
7. No dry-run / approval loop

**Fix (proper, aligned with OpenClaw):** port the bridge-based browser service + named profiles. ~1 week. Reference: `C:\Users\BHATTACHARYAMrSUBRAT\AVD5\openclaw\src\browser\bridge-server.ts`, `chrome.ts`, `docs/tools/browser-login.md`.

**Fix (stopgap demo):** wire `BrowserConfig.storage_state` in `agent_builder.py:706`; add `BrowserLoadCookies` / `BrowserSaveCookies` tools. ~1 day. Fragile, not production.

**Usage status today:** no setup script enables `browser=True`. Capability exists; nothing ships with it on.

---

---

# One-Command Startup (2026-04-19)

## Goal
Single PowerShell script at `awsbancs-mcp-server\start-all.ps1` brings up the full stack on Windows — no Docker, Postgres assumed auto-started.

## Startup order
Keycloak (8080) → Banking MCP (8082) → Alembic migrations → ii-agent backend (8000) → ii-agent frontend (3000)

## Plan
- [x] Pre-flight: check java, python, node, postgres, .env files, venvs
- [x] Start each component headless, log to `awsbancs-mcp-server\logs\<name>.log`, PID to `<name>.pid`
- [x] TCP port probe per component (timeouts: KC 90s, others 30s)
- [x] Run `alembic upgrade head` synchronously between MCP-ready and backend-start
- [x] Summary banner with URLs, log paths, stop command
- [x] Companion `stop-all.ps1` — reverse order, reads PID files, warns on orphans
- [x] Failure mode: leave earlier successes running for diagnosis; print failing log path

## Assumptions (flag if wrong)
- Keycloak dev mode (`kc.bat start-dev`), not prod
- Banking MCP run via system `python main.py` (no venv in that project yet)
- ii-agent backend uses `ii-agent\.venv\Scripts\python.exe ws_server.py`
- Frontend runs in `npm run dev` (Turbopack), not production build
- Realm already exists in Keycloak's H2 data — no JSON import on first run

## Verification
- [ ] First run: all four services show ✓ in banner, URLs respond
- [ ] `stop-all.ps1` cleanly tears down all four
- [ ] Re-run `start-all.ps1` succeeds on a fresh shell

---

# PiNativeAgent Harness Improvements (2026-04-18)

## Goal
Align PiNativeAgent with LangChain's agent-harness taxonomy. Phase A + B only (sandboxing deferred).

## Phase A — Tool output offload
- [x] Spill `PiPromptResult.summary()` output >32KB to `{workspace}/_outputs/<uuid>.md`
- [x] Return short summary + file path instead of raw truncation
- [x] Default threshold configurable via `PI_OUTPUT_OFFLOAD_BYTES` env var
- [x] Preserve existing small-output path unchanged
- [x] Unit test: `tests/test_pi_output_offload.py` (10 cases, all pass)
- [x] Full pytest suite: no new regressions (11 pre-existing failures unrelated to this change)

## Phase B — Plan file injection
- [x] `_build_pi_prompt()` appends `## Current Plan` block when `{workspace}/PLAN.md` exists
- [x] Read every turn (not just first)
- [x] Skip gracefully if missing / empty / unreadable
- [x] 16 KB size cap with truncation notice
- [x] Unit test: `tests/test_pi_prompt_building.py` (6 cases, all pass)
- [x] Combined offload + plan suite: 16/16 pass

## Review

**Phase A:** Primary file `src/ii_agent/tools/pi/pi_session.py`. Added offload helper `_resolve_offload_threshold()`, new constants (`_DEFAULT_OFFLOAD_THRESHOLD_BYTES`, `_OFFLOAD_PREVIEW_BYTES`, `_OFFLOAD_TAIL_BYTES`), and `workspace_dir` field on `PiPromptResult`. Callers (`pi_code_execution_tool.py`, `pi_native_agent.py`) untouched — workspace_dir flows through via dataclass construction. Legacy hard-truncation preserved as fallback when offload fails.

**Phase B:** Primary file `src/ii_agent/agents/pi_native_agent.py`. Extracted pure helper `_read_plan_section(workspace_root: Path) -> Optional[str]` at module scope — keeps the logic testable without constructing a PiNativeAgent. Injected in `_build_pi_prompt()` between the first-turn bridge instructions and the routing context. Byte-level truncation at 16 KB with a `_(PLAN.md truncated — full file is N bytes)_` notice.

**Design choices worth flagging:**
- Phase A attached `workspace_dir` to `PiPromptResult` rather than adding a `summary(kwarg)` — chosen to leave the two downstream callers unchanged. Slight cost: the dataclass now knows about the FS.
- Phase B used an extracted helper over a test subclass. `PiNativeAgent.__init__` pulls in DB manager, websocket, asyncio queue, PiSession etc — a subclass approach would have meant faking all of it.
- Skipped: `plan_update` tool (write-back). Read-only injection first; write-back is a future phase.

**Not done:** sandboxing (#1) — deferred pending infra decisions. No live Pi smoke test (user scoped to A+B only).

---

# Finance GL Office — Deployment

## Goal
Deploy a 3-agent Enterprise GL team (Sanjay, Deepak, Neha) against the 7 BaNCS `FinancialAccounting` APIs, following OpenClaw SKILL.md design guidelines.

## Plan
- [x] Survey FinancialAccounting APIs in api_catalog_generated.json (7 endpoints)
- [x] Design 3-agent team (lead / inquiry / reporting) mirroring real bank GL roles
- [x] Draft charter, soul_text, tool_config, identity per agent
- [x] Draft 11 skills (4 Sanjay, 3 Deepak, 4 Neha) following OpenClaw SKILL.md format (concise, action-oriented, cite sources)
- [x] Find REST API shapes in `setup_digital_banking_team.py` (POST /api/agents, POST /api/agents/{id}/skills, POST /api/offices)
- [x] Author `scripts/setup_gl_office.py`
- [x] Execute deployment
- [x] Verify agents, skills, office, board via GET APIs

## Deployed Entities

### Agents
| Agent | ID | Role | Model | Tools |
|---|---|---|---|---|
| Sanjay | `a9f99d3d-6cc7-4f94-a93f-e82c38e24f72` | Chief Accountant (lead, no banking) | sonnet-4 + thinking=10000 | read_skill, memory_search, generate_pdf_report, request_approval |
| Deepak | `a46c37e9-5eb7-4657-a2d2-a592d5b07d55` | GL Inquiry (banking=True) | sonnet-4 + thinking=0 | read_skill, list_banking_apis, get_api_structure, invoke_banking_api, message_user |
| Neha | `4f0e200e-ceea-41a1-bfbe-b8c5c03abcc3` | Financial Reporting (banking=True, bash, pdf) | sonnet-4 + thinking=10000 | read_skill, list_banking_apis, get_api_structure, invoke_banking_api, bash, generate_pdf_report, memory_search |

### Skills (11 total, DB-backed via PgSkill)
- **Sanjay (4):** close-calendar, trial-balance-review, signoff, escalation
- **Deepak (3):** balance-inquiry, transaction-listing, account-drilldown
- **Neha (4):** trial-balance, balance-sheet, pl-report, variance-analysis

### Office
- Name: **Finance GL Office**
- Slug: `finance-gl-office`
- Agents: 3 (Sanjay, Deepak, Neha)
- Board: populated with priorities, known API gaps, decisions pending

## API Coverage (7 of 7 FinancialAccounting APIs mapped)
| API | Used by | Skill |
|---|---|---|
| `faet2021_fetch_acnt_bal_api_postusing_get` | Deepak, Neha | balance-inquiry, trial-balance |
| `cbpet_gettransactions_by_date_using_get` | Deepak | transaction-listing |
| `faet6008_get_accounting_book_qbe_postusing_get` | Deepak, Neha | account-drilldown, trial-balance |
| `faet0301_get_bspllst_postusing_get` | Neha | balance-sheet, pl-report |
| `intbt8000_cbtbkng_using_post` | *(reserved for Kavita, phase 2)* | — |
| `intbt8001_sngl_leg_bkng_postusing_post` | *(reserved for Kavita, phase 2)* | — |
| `cbcbt5548_bsns_crspndc_cash_dpst_postusing_post` | *(reserved for Kavita, phase 2)* | — |

## Review

### What went well
- OpenClaw SKILL.md patterns translated cleanly to DB-backed PgSkill rows
- Every skill is concise, action-first, and cites its API source — matches OpenClaw "instruct what to do, not how to be an AI"
- Tool configs tightly scoped: Sanjay has **no banking** (pure orchestrator, matches Priya pattern), Deepak has **no bash/pdf** (pure query), Neha has full reporting toolkit
- Deployment is idempotent enough to re-run after soul_text or skill_text tweaks (POST adds, PUT updates)

### Known design constraints (not bugs)
- **No Trial-Balance API** in BaNCS → Neha builds it by looping `faet6008` (book list) → `faet2021` (per-account balance). Capped at 500 accounts/run.
- **No Journal Reversal API** → documented workaround in skills: post opposite-direction booking (when Kavita is deployed in phase 2).
- **No Journal-ID lookup after posting** → skills instruct to capture booking ref from CreateBooking response into log.md.
- **No FX revaluation API** → skills instruct to escalate to Sanjay for manual handling.
- **Only 1 Reports API** (`rpbt0803_generate_advice`) → Neha builds report packs via gws sheets + generate_pdf_report instead.

### First-run test suggestions
```
@Sanjay pull daily TB for book 1001 as-of 20260405
```
Expected chain: Sanjay → Deepak (account-drilldown → balance-inquiry loop) → Neha (trial-balance → Sheet) → Sanjay (trial-balance-review → signoff).

### Phase 2 additions (not deployed)
- **Kavita** (Journal Operations): uses `intbt8000`/`intbt8001`/`cbcbt5548` for posting
- **Ravi** (Reconciliation): nostro/vostro, suspense breaks
- **Anita** (Period Close): accruals, month-end adjustments

## Deliverables
- `ii-agent/scripts/setup_gl_office.py` — reproducible deployment script (800 lines)
- 3 agents + 11 skills live in DB, accessible via REST API
- Office `finance-gl-office` created with initial board

---

# Payment Processing Center on TCS BaNCS Payments (2026-04-28)

## Premise
TCS BaNCS Payments owns the deterministic workflow (intake → validate → screen → authorize → account → clear → settle). Agents do **not** orchestrate the lifecycle; BaNCS does. Probabilistic value lives at the **seams**: capture, repair, investigations, narration. No shadow workflow, no AI authorization, no payment_record on our side (BaNCS is source of truth).

## Architectural decisions (locked)
- **4 offices, not 6.** Validation/Compliance/Clearing/Settlement are NOT offices — they are BaNCS APIs the offices call.
- **State transitions belong to BaNCS.** Agents narrate rejections, never decide approvals.
- **MCP tool layer = the contract.** One tool per BaNCS endpoint. Agents compose calls; they do not model the workflow.
- **Cache, don't own.** We cache recent payments for UX only. BaNCS is source of truth.
- **Idempotency keys originate at Origination Office** and pass through to BaNCS unchanged.
- **isError handling already hoisted** into `mcp_client_wrapper.execute_tool` — every BaNCS API call inherits MCP-spec error detection for free.

## Office roster

### 1. Origination Office (`payments-origination`)
- **Intake Concierge** — free-text → pain.001 JSON → `POST /payments`
- **Form Builder** — guided capture for cross-border / structured remittance
- Once submitted, office is read-only on the payment.

### 2. Operations Desk (`payments-operations`)
- **Status Agent** — read-only against BaNCS payment status
- **Repair Specialist** — works BaNCS repair queue; proposes fixes, human approves, agent calls repair API
- **Cut-off Concierge** — proactive SLA/cut-off alerts (reuse Sentinel)

### 3. Investigations Office (`payments-investigations`)
- **Investigations Agent** — drafts camt.029, pacs.004, recall messages
- **Customer Liaison** — read-only progress narration to RM/customer (reuse Meera)

### 4. Reporting & Insight Office (`payments-reporting`)
- **Reconciler-Narrator** — reads camt.053 + GL, narrates breaks (flags only, never fixes)
- **Audit Q&A** — retrieval + narration over payment audit trail

## Existing-agent mapping
| Existing | New home |
|---|---|
| BaNCS RM | Origination / Intake Concierge |
| Form Builder | Origination / Form Builder |
| Account Operations | Operations Desk / Status + Repair |
| Sentinel | Operations Desk / Cut-off Concierge |
| Vikram, Priya, Arjun | Investigations (split by domain) |
| Meera | Investigations / Customer Liaison |
| Customer Service | Operations Desk / Status (read-only) |

Net new: **Reconciler-Narrator**, **Audit Q&A** (both pure read+narrate).

## MVP slice (one rail, one repair flow)
- [ ] Pick rail: **FedNow** (ISO 20022 native, smaller surface than SEPA)
- [ ] Mock backend up (see Mock API plan below)
- [ ] MCP tools registered for: `POST /payments`, `GET /payments/{id}`, `GET /payments/{id}/status`, `POST /payments/{id}/repair`, `GET /repair-queue`
- [ ] Origination Office: Intake Concierge agent + skill
- [ ] Operations Desk: Status Agent + Repair Specialist + skills
- [ ] One end-to-end repair flow with human approval
- [ ] Smoke: free-text intake → BaNCS submit → forced repair → fix → re-submit → settled

## Out of MVP scope
- Investigations Office (Phase 2)
- Reporting Office (Phase 2)
- Multi-rail (SEPA, SWIFT MT, RTGS) — Phase 2+
- FX, liquidity, sanctions UI — call BaNCS, never wrap

---

# Mock BaNCS Payments Backend (2026-04-28)

## Requirement
Stand up a lightweight mock that emulates the BaNCS Payments REST surface: ISO 20022-shaped JSON, deterministic state transitions, programmable failures (for repair flow), webhook/event emission for status changes. Must be runnable inside the AVD environment (no external cloud dependency, mindful of corporate firewall — Telegram lesson).

## Tooling evaluation

| Tool | Lang | Stateful | Scriptable transitions | Webhooks | OpenAPI | Fit |
|---|---|---|---|---|---|---|
| Prism (Stoplight) | Node | No (static) | No | No | Yes | Schema validation only — too static for state machine |
| WireMock | JVM | Yes (scenarios) | Yes (state) | Yes | Import | Solid; JVM weight; XML-y config |
| MockServer | JVM | Yes | Yes (expectations) | Yes | Import | Similar to WireMock, JVM |
| json-server | Node | Yes (file-backed) | Limited | No | No | Too simple for ISO 20022 state machine |
| Mockoon | Node/desktop | Limited | Rules | No | Import | Good UI, weak for stateful transitions |
| **Hand-rolled FastAPI** | Python | Yes | Native | Native (httpx) | Auto | **Best fit** — same stack, same DB driver, programmable |
| Microcks | JVM/Docker | Yes | Yes | Yes | Yes | Heavy (Kafka/Mongo); overkill |

## Recommendation: FastAPI mock service

Reasons:
1. **Same stack as ii-agent** — no new runtime, debugger, or deployment story.
2. **Native state machine** — Pydantic models + a small SQLite store express ISO 20022 message states cleanly.
3. **Programmable failures** — an `/admin/inject` endpoint forces repair / screening hit / ack failure for testing each office flow.
4. **Webhook emission** — async httpx POST to a registered URL on state change; matches how real BaNCS event hooks work.
5. **Auto OpenAPI** at `/docs` — agents and humans both get a schema reference free.
6. **Firewall-safe** — runs on localhost, no external dependency.
7. **Disposable** — drop SQLite file = fresh state.

WireMock is the runner-up if a non-Python team owns the mock long-term. For our context (Python everywhere, MCP wrapper in Python, ws_server.py in Python), FastAPI wins on simplicity-first per CLAUDE.md.

## Mock service plan

### Service: `bancs-payments-mock`
- Location: `ii-agent/mocks/bancs_payments/`
- Port: `9100` (avoid 9000/9001 collision noted in lessons)
- Storage: SQLite file at `mocks/bancs_payments/state.db` (gitignored)
- Run: `uvicorn mocks.bancs_payments.app:app --port 9100 --reload`

### Endpoints (FedNow-flavoured ISO 20022 subset)
- `POST   /payments` — accept pain.001-shaped JSON, return `{paymentId, status: "RECEIVED"}`
- `GET    /payments/{id}` — full record
- `GET    /payments/{id}/status` — current state + history
- `POST   /payments/{id}/repair` — submit fix for a repair-queue item
- `GET    /repair-queue` — list items in REPAIR state
- `POST   /admin/inject/{id}/{condition}` — force `repair|screening_hit|ack_fail|cutoff_miss`
- `POST   /admin/webhooks` — register a callback URL
- `GET    /admin/reset` — wipe DB (test fixture)

### State machine (mirrors BaNCS canonical)
```
RECEIVED -> VALIDATED -> SCREENED -> AUTHORIZED -> DISPATCHED -> SETTLED
                |             |            |
             REPAIR          HELD     CUTOFF_MISSED
                |
            (after fix) -> re-enter VALIDATED
```
Auto-progression via background task with configurable per-state delay (default 200ms, override per-payment for demo timing).

### Deliverables
- [ ] `mocks/bancs_payments/app.py` — FastAPI app
- [ ] `mocks/bancs_payments/models.py` — Pydantic ISO 20022 subset
- [ ] `mocks/bancs_payments/state.py` — SQLite + state machine
- [ ] `mocks/bancs_payments/webhooks.py` — async dispatcher
- [ ] `mocks/bancs_payments/admin.py` — inject/reset endpoints
- [ ] `mocks/bancs_payments/README.md` — run instructions, sample curls
- [ ] `mocks/bancs_payments/tests/` — pytest fixtures for happy-path + each injected failure
- [ ] MCP server config update: point BaNCS Payments tools at `http://localhost:9100`
- [ ] Toggle env var: `BANCS_PAYMENTS_BASE_URL` (real vs mock)

### Smoke acceptance
- `POST /payments` → ID returned, webhook fires `RECEIVED` → `VALIDATED` → `SETTLED` within 1s
- `POST /admin/inject/{id}/repair` → next transition lands in REPAIR; webhook fires
- `POST /payments/{id}/repair` → re-enters VALIDATED, completes to SETTLED
- All responses validate against auto-generated OpenAPI schema

## Out of mock scope (intentional)
- Real ISO 20022 XML — JSON-shaped equivalents are enough for agent-side work
- Real sanctions/AML — `screening_hit` is just an injectable state
- Real GL postings — a `ledger_event` log table is enough for narration agents
- Multi-rail — FedNow only; SEPA/SWIFT/RTGS later if/when MVP holds

---

# Payment Center Scaffold — Status Log (2026-04-28)

## Done in this session
- [x] `mocks/bancs_payments/` package: `__init__.py`, `models.py`, `state.py`, `webhooks.py`, `admin.py`, `app.py`, `README.md` (all parse, app boots, all 9 expected routes registered)
- [x] `scripts/setup_payments_offices.py` (4 offices, MVP souls for Origination + Operations, Phase 2 stubs for Investigations + Reporting, `--phase` flag)
- [x] Smoke test: happy path RECEIVED → SETTLED in ~1.2s; repair injection → REPAIR → fix submit → VALIDATED → SETTLED
- [x] `BANCS_PAYMENTS_BASE_URL=http://localhost:9100` added to `ii-agent/.env` and `awsbancs-mcp-server/.env`
- [x] `mocks/bancs_payments/state.db*` added to `ii-agent/.gitignore`

## MCP server wiring — DONE 2026-04-28 (Option A)

Implemented as a focused, dedicated loader (NOT a retrofit of
`SimplifiedDynamicAPIHandler`, whose OpenAPI branch is half-built).

### Files
- `banking_query_system/mcp_server/config/bancs_payments_openapi.json` — static spec captured from the running mock (`curl http://localhost:9100/openapi.json`)
- `banking_query_system/mcp_server/tools/bancs_payments_tools.py` — focused loader; reads the spec, registers FastMCP tools with `payments_` prefix, binds to `BANCS_PAYMENTS_BASE_URL`
- `banking_query_system/mcp_server/server.py` — calls `register_payments_tools(self.mcp)` after `register_bancs_tools`. Failure is non-fatal (warns, continues).

### Tool names registered (from FastAPI `summary` field)
- `payments_health()`
- `payments_submit_payment(body)`
- `payments_get_payment(payment_id)`
- `payments_get_status(payment_id)`
- `payments_submit_repair(payment_id, body)`
- `payments_repair_queue()`
- (admin-only, off by default: `payments_inject`, `payments_list_webhooks`, `payments_register_webhook`, `payments_reset`)

### Error contract
On HTTP >= 400 the loader annotates the response dict with
`__mcp_error__: True` + `__mcp_error_text__: "HTTP <code>: <preview>"`.
The hoisted `is_mcp_error` in `ii-agent/wrappers/mcp_client_wrapper.py`
already detects this flag, so misbehaving payment calls are logged as
WARNINGs instead of misleading "Tool Execution Complete".

### Live verification (2026-04-28)
- `payments_health()` → `{"status":"ok",...}`
- `payments_submit_payment(body=...)` → `PMT-01888280FE7945, RECEIVED`
- `payments_get_status(payment_id=...)` → `VALIDATED`, 2 transitions in history
- `payments_get_payment(payment_id="PMT-NOPE")` → `__mcp_error__: True`,
  `HTTP 404: {"detail": {"error": true, "code": "NOT_FOUND", ...}}`

### Run order
```bash
# 1. Mock backend  (port 9100)
uvicorn mocks.bancs_payments.app:app --port 9100

# 2. MCP server  (port 8082; auto-registers payments_* tools at boot)
cd ../banking_query_system && python -m mcp_server.server

# 3. ws_server  (port 9001) -- already running

# 4. Office + agents
python scripts/setup_payments_offices.py --phase mvp

# 5. Open http://localhost:3000/office/payments-origination
```

### Out of scope (deliberate)
- Did NOT retrofit `SimplifiedDynamicAPIHandler` -- its OpenAPI branch is
  half-built and would have widened the blast radius. The new loader is
  150 lines, testable in isolation, and replaceable.
- Did NOT register `/admin/*` tools by default. Test fixtures stay test
  fixtures; agents shouldn't be able to reset the DB.
- Did NOT regenerate the spec automatically -- it's a static checked-in
  artefact, regenerated manually when the mock surface changes.

## (Historical) MCP server wiring — Options not chosen
The MCP server (`banking_query_system/mcp_server/tools/tcs_bancs_real_tools.py`) drives `invoke_api_endpoint` from a single-base-URL OpenAPI catalogue (`API_BASE_URL`, default TCS BaNCS Core). To call the payments mock through the same MCP tool, one of:

### Option A (recommended): register payments OpenAPI as a second catalogue
- FastAPI mock auto-publishes `/openapi.json` at runtime
- Generate static spec: `curl http://localhost:9100/openapi.json > config/bancs_payments_openapi.json`
- Extend the MCP server loader to register a second tool family (`invoke_payments_endpoint` or namespace prefix `payments.*`) bound to `BANCS_PAYMENTS_BASE_URL`
- Touches: the OpenAPI loader in `banking_query_system/mcp_server/dynamic_openapi_handler.py` and the MCP server bootstrap

### Option B (faster, less clean): add `base_url_override` param to `invoke_api_endpoint`
- One-line addition to `tcs_bancs_real_tools.py` `invoke_api_endpoint` signature
- Agent prompts already pass `BANCS_PAYMENTS_BASE_URL` — they'd shift to `base_url_override`
- Risk: special-cases what was a clean abstraction; harder to extend to multi-rail

### Option C (minimal): a thin Python tool inside ii-agent
- Skip the MCP server entirely for payments; add `payments_call.py` under `src/ii_agent/tools/` that hits the mock directly via httpx
- Pros: no MCP server change; agents get a dedicated tool; behaviour is local + auditable
- Cons: bypasses the MCP error/wrapper telemetry path (though we can call `_detect_api_error` from the wrapper module directly)

**Decision pending.** Recommendation: **Option A** for production-shaped work; **Option C** if MVP-first and we accept tightening later.

## To run the smoke end-to-end
```bash
# 1. Mock backend
uvicorn mocks.bancs_payments.app:app --port 9100

# 2. ws_server (already running on :9001 in dev)
# (no change needed)

# 3. After MCP wiring (Option A/B/C above):
python scripts/setup_payments_offices.py --phase mvp

# 4. Open http://localhost:3000/office/payments-origination
#    and try: "I want to send $1,500 to Beta LLC account US98765432101234 today via FedNow"
```

## Remaining MVP gates
- [x] Pick MCP wiring option — Option A
- [x] Implement chosen option
- [x] Restart MCP server so registered tools are picked up
- [x] Clean up duplicates from first setup run, re-run with reuse flags
- [x] Update Intake/Status/Repair agent skills to use `payments_*` tool names
- [x] Refresh souls (`scripts/refresh_payments_souls.py`) — drops wait-for-confirm step, adds [OK]/[ERR] output schema, adds response-recognition section
- [x] **Wire backend-aware dispatcher** — see "Backend-aware dispatcher (DONE 2026-04-30)" section below
- [x] **Single-prompt happy path landed end-to-end** — `PMT-F90AE687D06843` confirmed in mock SQLite
- [x] Auto-routing Intake → @StatusAgent works (chain triggered, payments_get_status returned state)
- [ ] **Smoke: forced repair flow** — inject repair, verify Repair Specialist proposes patch, human approves, payments_submit_repair restores VALIDATED → SETTLED
- [ ] **Multi-rail expansion** — currently FedNow-only; add SEPA / SWIFT / RTP test vectors

---

# Backend-aware dispatcher (DONE 2026-04-30)

## What we built

A two-backend architecture (BaNCS Core + BaNCS Payments mock) routed by
explicit per-tool metadata, not by name heuristics or registry-hit
inference. Adding a third backend is a metadata change, not a code change.

## Architecture

```
agent → invoke_banking_api(apiName=X, parameters={"body":{...}})
  → bridge → InvokeBankingAPI (banking_core_tools.py)
    → wrapper.execute_tool('invoke_api_endpoint', {endpoint_name, params: {request_body: {...}}})
      → BACKEND-AWARE DISPATCHER (mcp_client_wrapper.execute_tool intercept):
          • look up X in mcp_tool_registry → meta.backend
          • if backend == "bancs-core" → catalog dispatch (legacy)
          • else → unwrap params/request_body wrapper, recurse into
                   execute_tool(X, {"body":{...}}) → MCP tools/call
        → MCP server's FastMCP-registered payments_* tool
          → httpx → real backend (mock at localhost:9100)
```

## Files touched

| File | Change |
|---|---|
| `src/ii_agent/tools/banking_tool_registry.py` | Added `backend: str = "bancs-core"` and `base_url: Optional[str]` to `ToolMetadata` |
| `banking_query_system/mcp_server/tools/bancs_payments_tools.py` | New module: registers payments mock OpenAPI as FastMCP tools, prefixes descriptions with `[BACKEND:bancs-payments]` marker |
| `banking_query_system/mcp_server/server.py` | Calls `register_payments_tools(self.mcp)` in `initialize()` |
| `wrappers/mcp_client_wrapper.py` | Module-level `_parse_backend_marker()`; discovery loop reads marker → `ToolMetadata.backend`; `execute_tool` intercept: backend-aware unwrap + recursive direct dispatch |
| `mocks/bancs_payments/app.py` | FastAPI mock with `/payments`, `/repair`, `/admin/inject`, etc.; debug 422 logger to surface body shape |
| `scripts/setup_payments_offices.py` | Idempotent (lookup-by-name); auto-detect device_id; `--phase mvp/all`, `--reuse-sentinel`, `--reuse-meera`, `--pi-native` |
| `scripts/teardown_payments_offices.py` | Detects misconfigured agents via missing `pi_coding` or missing `enabled_tools` |
| `scripts/refresh_payments_souls.py` | Idempotent soul + skill upserter (the script that landed the OpenClaw-style soul + MindStudio output schema) |
| `scripts/diagnose_mcp_discovery.py` | One-shot diagnostic: queries MCP server's tools/list, shows what each tool's backend resolves to |

## Why three rename layers existed (the bug)

The dispatcher had to bridge:

| Layer | Field name | Why |
|---|---|---|
| Pi-runner / agent | `parameters` | LLM-friendly |
| `InvokeBankingAPI.run_impl_async` | `params` | BaNCS Core dispatcher convention |
| BaNCS Core `invoke_api_endpoint` | `request_body` | nested wrap for catalog routing |

The first wrapper dispatcher only looked for `parameters` and forwarded
`{}` when it found `params` instead. Body silently lost. Mock returned
422. Agent retried with reshapes, never succeeded.

Fix: the wrapper's intercept now accepts `parameters` OR `params`, AND
peels the `{"request_body": ...}` shim that's only meaningful to the
BaNCS Core path.

## Diagnostic deltas worth keeping

These are the only "loud" log lines that survived after stripping prints:

```
INFO:MCPToolInteractions:invoke_banking_api: backend=<name> (direct dispatch) for <tool> params_keys=[...]
INFO:MCPToolInteractions:Executing Tool: <tool> ... Parameters: {...}
INFO:MCPToolInteractions:Tool Execution Complete: <tool>, Execution Time: ...
```

That trio tells you in one glance whether dispatch is correct.

## Lessons (added to `tasks/lessons.md` separately)

1. Pi-runner spawns a fresh process per turn. Episodic memory is stored but not auto-replayed in the next prompt → "wait for yes" steps are unusable. Skills must complete on a single turn or use explicit re-prompting with full context.
2. Verify the actual tool implementation behind a name (`grep -rn "name = .invoke_banking_api."`) before refactoring its dispatch — tool names map to multiple competing classes (MCPToolAdapter vs InvokeBankingAPI in this codebase).
3. When a "successful" MCP tool call yields nothing in the backend SQLite, the body is being lost in transit — add a 422 logger that prints `body_preview=...` on the receiving side; one diagnostic round narrows it.

---

# Phase 2 follow-ups (not blocking MVP)

- **Conversation rewinding bug**: each office-chat turn spawns a fresh pi-runner process; episodic memory isn't replayed automatically. Multi-turn flows like "build payload → confirm → submit" don't survive across turns. Workarounds: (a) frontend includes last N turns in prompt, (b) ws_server passes prior tool calls as cached context, (c) pi-runner reads agent's episodic memory at session start.
- **Skill descriptions auditing**: now that the spec is concrete, audit other skills (`scripts/setup_gl_office.py`, etc.) to ensure they meet the OpenClaw "specific + when-to-use" guidance.
- **Strip BaNCS Core fallback**: once payments MVP is stable, mark BaNCS Core as deprecated for payment-related tags so agents don't auto-suggest `amebt*` for payment queries.

---

# Phase 1 close-out (2026-05-01)

Three open gates surfaced during the repair-flow smoke. All Phase 1 scope —
they are the last mile to "one end-to-end repair flow with human approval".

## What's done since the last review
- [x] Mock atomic seed: `POST /admin/seed-repair` mints a payment directly into REPAIR (race-free fixture). `BANCS_TICK_DELAY` env var slows ticker for observable states.
- [x] JARVIS files sidebar: collapsible Charter / Decisions / Handoffs sections, default-open if non-empty.
- [x] Memory Timeline: backend returns structured entries (header + body + marker); frontend renders OK/ERR/PROPOSE pills, payments-roster colors/emojis.
- [x] Form Builder dropped from `payments-origination` (dead weight per usage trace). Cross-membership for Status + Repair confirmed by trace `office_agents=3`.
- [x] `office.json` patched directly; `--refresh-rosters` pass added to `refresh_payments_souls.py` for idempotent re-runs.
- [x] Identities for all payments agents (real name + emoji + vibe).
- [x] Repair Specialist proposed `[PROPOSE] field=instruction.creditor.account new=<NEED_VALID_ACCOUNT>` correctly and stopped — diagnose+propose half of the flow verified.

## Open Phase 1 gates

### Gate A — Sticky `pending_reply_target` (the routing root cause)
**Symptom seen in trace**: user reply "Use account US98765432101234. Yes, submit the repair" was routed to Intake Concierge (office's first agent) instead of Repair Specialist (the agent waiting for approval). Intake had no context, asked clarifying questions, auto-chained back to Repair Specialist with a confused message. Repair never received the approval. PMT-94C0CD13D7F04B still in REPAIR.

**Root cause**: `office_chat_stream` always routes the user's chat box message to whichever agent the office UI is pinned to (default = first agent in roster). There is no "agent X is awaiting reply from user Y" state.

**Fix design**:
- After each chain completes, check the LAST agent's reply:
  - Contains `[PROPOSE]` line, OR
  - Ends with a question mark (heuristic), OR
  - Contains explicit phrases like "approve?" / "yes/no?" / "shall I proceed?"
- If yes, set `_office_pending_reply[device_id:office_slug] = {agent_id, agent_name, expires_at}` (TTL ~10 min).
- On next user message into this office, before resolving `agent_name` from URL, check the pending map. If set and not expired, override `target_def` to that agent. Clear the entry once consumed.
- Also clear when user sends an explicit `@OtherAgent` (user override).

**Files**:
- `ws_server.py`: introduce `_office_pending_reply` dict at module scope; check at top of `office_chat_stream`; set after chain compilation if criteria met.

**Acceptance**: re-run repair smoke without `@RepairSpecialist` prefix. User's "yes" reply lands at Repair Specialist's session.

### Gate B — Soul hardening for inter-agent replies
**Symptom seen in trace**: Repair Specialist tried `bash` and `office_memory` (not in its toolbelt) when reached via inter-agent message with confusing context. Wasted ~6s. The same class of bug we already fixed for the compilation turn.

**Fix**: append explicit "Tool floor" section to Repair Specialist + Status Agent souls:
```
## Tool floor (do NOT exceed)
You have ONLY these tools: read_skill, list_banking_apis, get_api_structure,
invoke_banking_api, sessions_send, message_user. Do NOT call bash,
office_memory, simple_memory, daily_memory, memory_search, memory_get,
or pi_code_execution. They will fail with "Tool not found" and waste a
tool call.
```

**Files**:
- `scripts/refresh_payments_souls.py`: append Tool floor section to `REPAIR_SPECIALIST_SOUL` and `STATUS_AGENT_SOUL`.
- Apply via `python scripts/refresh_payments_souls.py --device-id <id>`.

**Acceptance**: trace shows zero `tool=bash` or `tool=office_memory` events from Repair / Status agents.

### Gate C — End-to-end repair smoke
With A + B in place:
1. Mock running with `BANCS_TICK_DELAY=5`.
2. Seed: `POST /admin/seed-repair` → note PMT.
3. JARVIS prompt to Repair Specialist: *"check repair queue and propose a fix for the latest stuck payment"*.
4. Repair Specialist emits `[PROPOSE]`.
5. User replies in chat box: *"Use account US98765432101234. Yes, submit."*
   (NO `@` prefix — testing the sticky routing.)
6. Sticky routing sends to Repair Specialist.
7. Repair Specialist calls `payments_submit_repair`.
8. Mock flips REPAIR → VALIDATED → ... → SETTLED over ~25s.
9. Verify: `GET /payments/{PMT}/status` shows SETTLED.

**Acceptance**: trace shows the full chain, mock SQLite shows the payment in SETTLED.

## After all three gates pass
- [ ] Update top-level "Remaining MVP gates" section: tick the repair-flow gate, tick the auto-routing-to-correct-agent gate.
- [ ] Mark Phase 1 MVP officially closed.
- [ ] Phase 2 trigger gate: "Activate Investigations when MVP holds and Operations Desk runs cleanly for >1 week" remains.


---

# OpenClaw architecture audit — alignment plan (2026-05-01)

Subagent comparison of `C:\Users\BHATTACHARYAMrSUBRAT\AVD5\openclaw` against
ii-agent + payments-office work. Verdict: **~85% aligned on core**. Gaps
are mostly intentional extensions for office-based banking workflows,
not drift. Cited file paths preserved from the audit so future
contributors can verify.

## Aligned (no action needed)

| Concept | Both systems |
|---|---|
| JSONL session format + `SessionManager.continueRecent` | Same format, same replay semantics |
| `read_skill` lazy loading | Same lazy pattern (DB+FS for us, FS only for OpenClaw) |
| Inter-agent `sessions_send` ping-pong + announce | Same pattern |
| Per-agent tool whitelist | Our `enabled_tools` ≈ OpenClaw's `tools.allow` |

## Real deviations (only 2 worth acting on)

### Deviation 1 — JSONL format compatibility (NOT validated)
We assume our pi-runner JSONL matches OpenClaw's session format.
**Never tested.** A pi-coding-agent version bump could silently break
`continueRecent` replay → multi-turn flows degrade with no obvious
error. **Fix:** small pytest that loads a fresh pi-runner transcript
and asserts schema (`role`, `content`, `tool_use_id`, …). Prevents
silent breakage.

### Deviation 2 — Routing model (URL pin vs config bindings)
We pin agent routing via `agent_name` query param (set by JARVIS UI).
OpenClaw uses declarative `bindings[]` matched by peer/channel/role
with most-specific wins. Our model is fine for **single-office MVP**
but breaks when we want multi-office in one session, channel-based
isolation, or role-based fallback. Sticky reply is a partial workaround;
doesn't generalize. **Fix:** defer to Phase 2 — port `bindings.ts` from
OpenClaw when multi-office becomes a real need.

## Intentional extensions (KEEP — these are ii-agent contributions)

| Extension | Why we keep it |
|---|---|
| **Sticky reply target** (`_office_pending_reply`) | Banking workflows need approval gates. OpenClaw doesn't address human-in-loop. |
| **Office workspace** (charter / board / decisions / log / drops / handoffs / memory) | Team-scoped shared state via filesystem is right for back-office banking. OpenClaw is more channel-bot oriented; no office concept. |
| **Compilation turn** (initiator final summary after chain) | Office-chat UX wants one wrap-up voice. OpenClaw's announce step works for bots, not banking workflows. |
| **Backend-aware dispatcher** (`payments_*` vs `amebt*`) | Demo-specific. Two real backends need routing; not an OpenClaw need. |
| **Mock + `BANCS_TICK_DELAY` + `/admin/seed-repair`** | Test infrastructure. Not in OpenClaw scope. |

## Alignment action items

### Now (Phase 1 closure scope)
- [ ] Add JSONL schema-drift test — pytest that loads a pi-runner JSONL transcript and asserts shape vs an OpenClaw fixture. **~30 lines, ~10 min effort.** Insurance against silent format drift.
- [x] Document the 3 intentional extensions (this section). Future contributors know they're deliberate, not drift.

### Phase 2 trigger (when multi-office is actually needed)
- [ ] Port config-driven bindings from `openclaw/packages/agent-core/src/config/bindings.ts`. Replaces URL-pin model. Activate when we add a second office in the same JARVIS session OR channel-based isolation.
- [ ] Optional: refine announce step — port `resolveAnnounceTarget()` for smarter peer discovery on `sessions_send` replies. Marginal improvement; defer until UX demands it.

### Never (would harm us)
- ❌ Don't drop the office concept. Banking workflows need shared team state.
- ❌ Don't drop sticky reply. It's the only path to reliable approval gates.
- ❌ Don't drop compilation turn. Office chat UX needs the wrap-up.


---

# ✅ Phase 1 MVP CLOSED (2026-05-01)

End-to-end repair smoke verified. PMT-76F4BC4A77DC46 went REPAIR → SETTLED
via payments_submit_repair, proving the full human-in-loop chain:

```
seed-repair → REPAIR
  → "@RepairSpecialist check the repair queue ..."
  → Repair Specialist queries queue, emits [PROPOSE], stops
  → Sticky target SET to Repair Specialist
  → User: "Use account ... Yes, submit the repair." (no @ prefix)
  → Sticky routing dispatches to Repair Specialist (NOT Intake)
  → payments_submit_repair called with patch
  → State flips REPAIR → VALIDATED → SCREENED → ... → SETTLED
```

## Gates closed

- [x] Backend-aware MCP dispatcher
- [x] `apiName` camelCase contract
- [x] Multi-turn `SessionManager.continueRecent`
- [x] Compilation turn no-bash / no-office_memory (toolbelt-aware)
- [x] Cross-office membership (Status + Repair appear in Origination roster)
- [x] Identities + charters populated
- [x] JARVIS UI: Charter / Decisions / Handoffs / Memory Timeline panels
- [x] Mock atomic seed-repair fixture (race-free)
- [x] Repair Specialist diagnoses + proposes [PROPOSE]
- [x] **Sticky reply target — human approval reaches the right agent**
- [x] **Tool floor — Repair/Status don't reach for tools they don't have**
- [x] **End-to-end repair flow REPAIR → SETTLED via payments_submit_repair**

## Phase 2 trigger

> Activate Investigations Office when MVP holds and Operations Desk runs
> cleanly for >1 week. Activate Reporting Office after Investigations is stable.

## Outstanding (not blocking — future work)

- [ ] JSONL schema-drift test vs OpenClaw fixture (insurance, ~30 lines)
- [ ] Forced repair smoke for the OTHER injection types (HELD via screening_hit, REJECTED via ack_fail, CUTOFF_MISSED) — current smoke only covers REPAIR
- [ ] Phase 2 — Investigations + Reporting offices (deferred per trigger above)
- [ ] Phase 2 — multi-rail expansion (SEPA / SWIFT / RTP test vectors)
- [ ] Phase 2 — port OpenClaw config-driven bindings when multi-office routing needed


---

# LHS sidebar menu refactor (2026-05-01)

## Current state
- `SidebarButton` (slide-in drawer) holds 3 expandable accordion sections:
  - Recent Sessions
  - Agent Library (full agent list inline with chat/edit/delete)
  - Offices (full office list inline)
- Main content area: only chat / landing / loading. **No grid/list view exists for agents or offices.**
- Office grid was previously surfaced via `<OfficePanel>` (a SECOND right-side slide-in panel), accessible via 🏢 icon.

## User-requested change
- "Agent Library" and "Offices" become **menu items** in the LHS sidebar (buttons, not accordions).
- Clicking each opens the corresponding grid/list **in the main content area** (right-side, full-width), not as a slide-in panel.
- Chat / landing remains the default view.

## Plan (minimal, per CLAUDE.md Simplicity First + Minimal Impact)
- [ ] Add `mainView: "chat" | "agents" | "offices"` state in `home-content.tsx` (default `"chat"`).
- [ ] Add `onSelectMainView(view)` callback prop to `SidebarButton`.
- [ ] In `SidebarButton`, replace Agent Library + Offices accordion sections with single menu buttons that:
  - Show the section icon + label + count badge
  - On click: `onSelectMainView(...)`, close the sidebar.
- [ ] Keep "Recent Sessions" as accordion (it's quick-access; no separate main view needed).
- [ ] Create `<AgentLibraryView>` component — full-width grid in main area, click an agent → chat or edit.
- [ ] Create `<OfficeListView>` component — full-width grid in main area, click an office → opens `/office/{slug}` chat. Keep + New Office button.
- [ ] Wire conditional render in `<main>` block of `home-content.tsx`:
  - `mainView === "agents"` → `<AgentLibraryView />`
  - `mainView === "offices"` → `<OfficeListView />`
  - else → existing chat/landing.
- [ ] Hide the old `<OfficePanel>` slide-in (or remove the trigger). The new main view replaces it.

## Acceptance
- Sidebar now shows Sessions accordion + 2 menu buttons (Agent Library, Offices)
- Click Agent Library → main shows agent grid
- Click Offices → main shows office list
- Click an office → navigates to office chat (existing behavior)
- Click an agent's Chat button → starts chat (existing behavior)
- Click an agent's Edit → opens AgentForm modal (existing behavior)

