---
summary: "Session tools for listing sessions, sending inter-agent messages, and ping-pong reply-back"
read_when:
  - Adding or modifying session tools
  - Implementing inter-agent communication
  - Debugging multi-agent message routing
title: "Session Tools"
---

# Session Tools

Goal: small, hard-to-misuse tool set so agents can list sessions and send messages to other agents.

## Tool: sessions_send

Send a message to another agent session.

Parameters:

- `action`: `"list"` or `"send"`
- `agent_name`: target agent display name (resolved from DB, auto-wakes if not running)
- `message`: text content to send
- `timeout_seconds`: wait duration for reply (default 300; 0 = fire-and-forget)
- `sender_label`: display name of the sending agent (auto-resolved)

Behavior:

- `timeout_seconds = 0`: inject message into target's queue, return `{status: "accepted"}`.
- `timeout_seconds > 0`: inject, block on reply queue, return reply as plain text.
- If wait times out: return timeout status. Target may still be processing.
- Auto-wake: if target agent is not running, the system creates a headless instance from the DB definition and registers it in the session registry.
- Anti-impatience: duplicate sends to the same target are blocked while one is pending.
- Minimum timeout: 600s for auto-woken targets (raised automatically).
- Reply format: plain text, not JSON. The bridge adds one JSON wrapper; pi-runner does one `JSON.stringify`. Total: one level of escaping.
- Inter-agent messages are tagged with `inter_agent_message: true` so processors can distinguish them from user input.

## Reply-Back Loop

After the target agent replies, the system runs a **reply-back loop** (OpenClaw A2A parity):

- Round 1: target replies to sender's `sessions_send` call (synchronous, returned as tool result).
- Round 2+: the reply is injected back into the **sender's** pending injections queue. The sender gets a fresh conversation turn to act on the reply.
  - For browser agents: `poll_inter_agent_injections` detects the injection and triggers `run_agent_async`.
  - For headless agents: `run_headless_loop` drains it as a new turn.
- Reply exactly `REPLY_SKIP` to stop the ping-pong.
- Max turns: `maxPingPongTurns` (0-5, default 5).

Once the loop ends, the conversation is complete. The sender can use the reply to route to other agents, respond to the user, or take further action.

## Tokens

- `REPLY_SKIP`: agent replies exactly this to exit the reply-back loop early. Must be the entire reply (trimmed).
- `ANNOUNCE_SKIP`: agent replies this to suppress channel announcement after the loop.

## Auto-Wake

When `sessions_send` targets an agent not in the live session registry:

1. `_resolve_target` looks up the agent by name in PostgreSQL (`spinedb.agent` table).
2. `headless_factory.create_headless_agent` creates a headless instance:
   - Loads soul text, skills, tool config, identity from DB.
   - Assembles tools via `assemble_tools_from_config`.
   - Filters tools by `tool_config.enabled_tools` if set.
   - Creates PiNativeAgent or AnthropicFC runtime.
3. Agent is registered in `session_to_agent` registry.
4. `sessions_send` from the auto-woken agent is removed (bridge guard) to prevent circular routing.
5. Skills are available via `read_skill` (lazy-load pattern -- only name+description in system prompt).

## Tool Isolation

Each agent can define `tool_config.enabled_tools` -- an explicit allow-list of tool names for headless (auto-woken) agents. This matches OpenClaw's `tools.allow` pattern.

When set:
- Only the listed tools are registered with Pi (via `enabledTools` config).
- `read_skill` and `message_user` are always included as baseline.
- Tools not in the list are assembled but not visible to the LLM.

When not set:
- Role-based defaults apply (banking agents get `invoke_banking_api`, form agents get `canvas`, etc.).

Config stored in `tool_config` JSONB column alongside category toggles:

```json
{
  "banking": true,
  "pi_coding": true,
  "enabled_tools": ["invoke_banking_api", "read_skill", "message_user"]
}
```

## Skill Loading (OpenClaw Lazy-Load Pattern)

- System prompt contains only skill **names + descriptions** in `<available_skills>` XML.
- Agent calls `read_skill(name=...)` at runtime to fetch full skill text on demand.
- Skills are NOT pre-loaded into the system prompt (prevents cross-contamination).
- This keeps prompts compact and supports many skills per agent.

## Implementation Files

| File | Role |
|------|------|
| `src/ii_agent/tools/sessions_send_tool.py` | Tool: _action_send, _action_list, reply-back, ping-pong injection |
| `src/ii_agent/agents/headless_factory.py` | Auto-wake: create_headless_agent, run_headless_loop, enabled_tools filtering |
| `ws_server.py` (poll_inter_agent_injections) | Browser agent injection poller -- triggers new turns from pending messages |
| `ws_server.py` (_execute_bridge_tool) | Bridge routing for sessions_send, thread pool execution |
| `src/ii_agent/agents/pi_native_agent.py` | _flush_reply_queues: target agent sends reply back to sender |
| `src/ii_agent/agents/agent_builder.py` | build_system_prompt: skill catalog assembly, lazy-load instructions |

## Security

- Agents can only send to agents in the same owner scope.
- `_routing_depth` prevents circular A->B->A loops (max depth checked before injection).
- `sessions_send` is removed from auto-woken agents (bridge guard) to prevent unauthorized cross-talk.
- Tool isolation ensures agents can only use explicitly allowed tools.
