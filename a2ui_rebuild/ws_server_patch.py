"""
PATCH INSTRUCTIONS FOR ws_server.py
====================================

Apply all four changes below to ws_server.py. Search for each
FIND block and replace it with the corresponding REPLACE block.

──────────────────────────────────────────────────────────────────────
CHANGE 1 — Import ReturnA2UIToUserTool and A2UI_SURFACE event
──────────────────────────────────────────────────────────────────────
FIND (near top-level imports, after complete_tool import):
    from src.ii_agent.tools.complete_tool import (
        CompleteTool,
        ReturnControlToUserTool,
    )

REPLACE WITH:
    from src.ii_agent.tools.complete_tool import (
        CompleteTool,
        ReturnControlToUserTool,
        ReturnA2UIToUserTool,
    )
    from src.ii_agent.prompts.a2ui_instructions import A2UI_PROMPT_INSTRUCTIONS

NOTE: If the import block is a single line like
    from src.ii_agent.tools.complete_tool import CompleteTool, ReturnControlToUserTool
just add ReturnA2UIToUserTool to it and add the a2ui_instructions import separately.

──────────────────────────────────────────────────────────────────────
CHANGE 2 — Register ReturnA2UIToUserTool in the tools list
──────────────────────────────────────────────────────────────────────
Find the location where ReturnControlToUserTool() is instantiated and
added to the tools list (typically inside handle_init_agent or similar).

FIND (approximate):
    return_control_tool = ReturnControlToUserTool()
    tools = [
        ...
        return_control_tool,
        ...
    ]

REPLACE WITH:
    return_control_tool = ReturnControlToUserTool()
    return_a2ui_tool = ReturnA2UIToUserTool()
    tools = [
        ...
        return_control_tool,
        return_a2ui_tool,
        ...
    ]

──────────────────────────────────────────────────────────────────────
CHANGE 3 — Append A2UI instructions to the banking system prompt
──────────────────────────────────────────────────────────────────────
Find where the system prompt is assembled for banking mode, usually:

FIND (inside handle_init_agent or where banking system prompt is set):
    system_prompt = get_banking_prompt(...)
    # or
    system_prompt = SYSTEM_PROMPT_WITH_SEQ_THINKING + ...

REPLACE WITH:
    system_prompt = get_banking_prompt(...)
    if tool_args.get("banking_mode"):
        system_prompt += "\\n" + A2UI_PROMPT_INSTRUCTIONS

──────────────────────────────────────────────────────────────────────
CHANGE 4 — Detect ReturnA2UIToUserTool stop and emit A2UI_SURFACE event
──────────────────────────────────────────────────────────────────────
Find the section in the query handler / agent runner that checks whether
the agent should stop (typically checks `return_control_tool.should_stop`).
It typically looks like:

FIND:
    if return_control_tool.should_stop:
        answer = return_control_tool.answer
        await send_event(websocket, RealtimeEvent(
            type=EventType.AGENT_RESPONSE,
            content={"text": answer}
        ))
        return_control_tool.reset()

REPLACE WITH:
    if return_a2ui_tool.should_stop:
        payload = return_a2ui_tool.get_a2ui_payload()
        # 1. Emit A2UI_SURFACE so the frontend switches to FORM tab
        await send_event(websocket, RealtimeEvent(
            type=EventType.A2UI_SURFACE,
            content=payload,
        ))
        # 2. If there is a plain-text summary, also emit it as an AGENT_RESPONSE
        #    so the chat panel shows a human-readable message
        if payload.get("summary"):
            await send_event(websocket, RealtimeEvent(
                type=EventType.AGENT_RESPONSE,
                content={"text": payload["summary"]},
            ))
        return_a2ui_tool.reset()

    if return_control_tool.should_stop:
        answer = return_control_tool.answer
        await send_event(websocket, RealtimeEvent(
            type=EventType.AGENT_RESPONSE,
            content={"text": answer}
        ))
        return_control_tool.reset()

──────────────────────────────────────────────────────────────────────
CHANGE 5 — Handle a2ui_action messages from the frontend
──────────────────────────────────────────────────────────────────────
In the WebSocket message handler (the `async for data in websocket...`
loop), add a new case for a2ui_action:

FIND (inside the websocket message loop, after handling "query"):
    elif msg_type == "cancel":
        ...

ADD BEFORE (or after) that block:
    elif msg_type == "a2ui_action":
        # User interacted with an A2UI form (e.g., clicked Submit)
        # Surface context is in content["context"] — forward it as a new query
        action_name = content.get("action_name", "submit")
        surface_id  = content.get("surface_id", "")
        ctx         = content.get("context", {})
        # Convert the form data context into a natural-language query for the agent
        form_values_str = ", ".join(f"{k}={v}" for k, v in ctx.items())
        synthetic_query = (
            f"[A2UI Action '{action_name}' on surface '{surface_id}'] "
            f"User submitted form with values: {form_values_str}. "
            "Please process this input."
        )
        # Re-use the existing query handler by putting the synthetic query on the queue
        await message_queue.put({
            "type": "query",
            "content": {"text": synthetic_query, "resume": True},
        })
"""
