# Plan: Async Ping-Pong (OpenClaw Parity)

## Current State (ii-agent)

```
RM calls sessions_send(CSA)
  → CSA processes (10-15s)
  → CSA replies (FORM_NEEDED)
  → Ping-pong runs SYNCHRONOUSLY (5 turns, 60-90s) ← BLOCKS
  → Returns initial reply + summary to RM
  → RM routes (sessions_send to FormBuilder/CPC)
Total: ~120s before RM can route
```

## Target State (OpenClaw pattern)

```
RM calls sessions_send(CSA)
  → CSA processes (10-15s)
  → CSA replies (FORM_NEEDED)
  → Returns initial reply IMMEDIATELY to RM ← NO BLOCKING
  → RM routes instantly (sessions_send to FormBuilder/CPC)
  → Ping-pong runs in BACKGROUND (fire-and-forget)
  → Announce step sends result to user channel
Total: ~20s before RM routes
```

## OpenClaw Architecture (verified from source)

### Key design:
1. `sessions_send` returns CSA's FIRST reply immediately
2. `void runSessionsSendA2AFlow(...)` — fire-and-forget, no await
3. Ping-pong loop runs in background, requester NEVER sees results
4. Only the "announce" step sends result to the original user channel
5. No back-injection to requester session

### Flow:
```
Tool call → wait for first reply → return {status:"ok", reply} → DONE
                                          ↓ (async, fire-and-forget)
                                   runSessionsSendA2AFlow()
                                          ↓
                                   for turn in 1..5:
                                     runAgentStep(current, message, extraSys)
                                     swap(current, next)
                                          ↓
                                   announce step → send to user channel
```

## Implementation Plan

### Phase 1: Make ping-pong async (core change)

**File: `src/ii_agent/tools/sessions_send_tool.py`**

Change the ping-pong section (lines 1344-1505) from synchronous to async:

```python
# BEFORE (synchronous — blocks tool result):
if reply_text and not ended_early and ...:
    for _turn in range(1, _max_ping_pong + 1):
        # ... 5 turns of blocking execution ...
    reply_text = _initial_reply  # restore first reply

# AFTER (async — returns immediately):
if reply_text and not ended_early and ...:
    _initial_reply = reply_text

    # Fire-and-forget: run ping-pong in background
    import asyncio
    asyncio.ensure_future(_run_ping_pong_async(
        sender_agent=_sender_agent,
        target_agent=target_agent,
        sender_label=self._sender_name,
        target_label=target_display,
        initial_reply=reply_text,
        message=message,
        max_turns=_max_ping_pong,
        sender_sid=_sender_sid,
        target_sid=target_id,
        websocket=self._websocket,  # for announce step
    ))

    reply_text = _initial_reply  # return first reply immediately
```

### Phase 2: Extract ping-pong into async function

Create `_run_ping_pong_async()` as a standalone async function:

```python
async def _run_ping_pong_async(
    sender_agent,
    target_agent,
    sender_label: str,
    target_label: str,
    initial_reply: str,
    message: str,
    max_turns: int,
    sender_sid: str,
    target_sid: str,
    websocket=None,
):
    """OpenClaw-style async ping-pong. Fire-and-forget."""
    try:
        with _active_ping_pong_lock:
            _active_ping_pong_sessions.add(sender_sid)

        _current_agent = sender_agent
        _next_agent = target_agent
        _incoming = initial_reply
        _current_is_target = False

        for _turn in range(1, max_turns + 1):
            # ... same turn logic as current synchronous version ...
            # But wrapped in try/except to never crash the background task
            pass

        # Announce step: send summary to user via websocket
        if websocket:
            await _send_announce(websocket, sender_label, target_label, initial_reply)

    except Exception as e:
        logger.error("Async ping-pong error: %s", e)
    finally:
        with _active_ping_pong_lock:
            _active_ping_pong_sessions.discard(sender_sid)
```

### Phase 3: Announce step (OpenClaw parity)

After ping-pong completes in background, send a summary to the user's websocket:

```python
async def _send_announce(websocket, sender_label, target_label, initial_reply):
    """Send ping-pong completion notice to user channel."""
    summary = f"Inter-agent coordination complete between {sender_label} and {target_label}."
    if websocket:
        await websocket.send_json({
            "type": "agent_event",
            "content": {
                "event": "inter_agent_complete",
                "sender": sender_label,
                "target": target_label,
                "summary": summary,
            }
        })
```

### Phase 4: Handle the threading challenge

**Critical issue**: `run_step()` and `create_step_session()` are SYNCHRONOUS (blocking). They can't be called from an async context directly.

**Solution**: Use `asyncio.get_event_loop().run_in_executor()`:

```python
async def _run_ping_pong_async(...):
    loop = asyncio.get_event_loop()

    for _turn in range(1, max_turns + 1):
        # Run synchronous step in thread pool
        _step_reply = await loop.run_in_executor(
            None,  # default ThreadPoolExecutor
            lambda: _current_agent.run_step(message=_step_msg, extra_system_prompt=_reply_context)
        )
```

### Phase 5: Frontend announce event handler

**File: `frontend/hooks/use-app-events.tsx`**

Add handler for the `inter_agent_complete` event:

```tsx
case "agent_event":
  if (content.event === "inter_agent_complete") {
    // Show a subtle notification or update the agent activity bar
    dispatch({ type: "ADD_SYSTEM_MESSAGE", content: content.summary });
  }
  break;
```

## Risk Assessment

| Risk | Mitigation |
|------|-----------|
| Background task crashes silently | Wrap in try/except, log errors |
| Session cleanup races | Keep `_active_ping_pong_sessions` guard |
| WebSocket disconnects during bg task | Check ws.closed before sending |
| Step session subprocess leaks | Always cleanup in finally block |
| Multiple ping-pongs running simultaneously | Existing `_sender_in_pp` guard prevents this |
| `run_step` blocks the event loop | Use `run_in_executor` to offload to thread pool |

## Performance Impact

| Metric | Current (sync) | After (async) |
|--------|---------------|---------------|
| Time before RM can route | ~120s (waits for 5 turns) | **~15s** (first reply only) |
| Total flow time | ~3-4 min | **~30s** for routing + bg ping-pong |
| User sees response | After full ping-pong | **After first routing decision** |
| Token cost | Same | Same (ping-pong still runs, just in bg) |

## Testing Strategy

1. Unit test: `_run_ping_pong_async` with mock agents
2. Integration test: verify tool result contains initial reply
3. Integration test: verify ping-pong runs in background
4. Integration test: verify announce step fires
5. Regression: verify REPLY_SKIP still works
6. Regression: verify session cleanup on disconnect
7. Load test: multiple concurrent ping-pongs

## Implementation Order

1. Extract ping-pong loop into standalone function (refactor, no behavior change)
2. Add `_initial_reply` save + restore (already done ✅)
3. Convert to async with `asyncio.ensure_future` + `run_in_executor`
4. Add announce step
5. Add frontend event handler
6. Test end-to-end
