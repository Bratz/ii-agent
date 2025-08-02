# # Quick test to verify Ollama version supports tools
# from http import client
# import json

# from openai import base_url


# async def test_ollama_tools():
#     payload = {
#         "model": "llama3.1:8b",
#         "messages": [{"role": "user", "content": "List banking APIs"}],
#         "tools": [{
#             "type": "function",
#             "function": {
#                 "name": "list_banking_apis",
#                 "description": "List available banking APIs",
#                 "parameters": {"type": "object", "properties": {}}
#             }
#         }],
#         "stream": False
#     }
    
#     response = await client.post(f"{base_url}/api/chat", json=payload)
#     print(json.dumps(response.json(), indent=2))

#     # debug_tools.py
import asyncio
import logging
from src.ii_agent.tools.banking_tool_registry import mcp_tool_registry
from wrappers.mcp_client_wrapper import MCPClientWrapper
from src.ii_agent.tools.mcp_tool_adapter import create_mcp_tool_adapters
from src.ii_agent.tools.message_tool import MessageTool
from src.ii_agent.tools.complete_tool import ReturnControlToUserTool

logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

async def debug_tool_flow():
    print("\n=== Banking Tool Debug ===\n")
    
    # 1. Check initial registry
    print("1. Initial registry state:")
    print(f"   Tools in registry: {len(mcp_tool_registry._tools)}")
    print(f"   Tool names: {list(mcp_tool_registry._tools.keys())}\n")
    
    # 2. Initialize MCP wrapper
    print("2. Initializing MCP wrapper...")
    mcp_wrapper = MCPClientWrapper(
        base_url="http://localhost:8082",
        sse_endpoint="http://localhost:8084/mcp",
        api_key="test-api-key-123"
    )
    
    try:
        await mcp_wrapper.initialize()
        print("   ✓ MCP wrapper initialized")
    except Exception as e:
        print(f"   ✗ Failed: {e}")
        return
    
    # 3. Check registry after MCP init
    print(f"\n3. Registry after MCP init:")
    print(f"   Tools in registry: {len(mcp_tool_registry._tools)}")
    print(f"   Tool names: {list(mcp_tool_registry._tools.keys())}\n")
    
    # 4. Create banking tool adapters
    print("4. Creating banking tool adapters...")
    try:
        mcp_adapters = create_mcp_tool_adapters(
            mcp_wrapper=mcp_wrapper,
            banking_mode=True
        )
        print(f"   Created {len(mcp_adapters)} adapters")
        for adapter in mcp_adapters:
            print(f"   - {adapter.name} (type: {type(adapter).__name__})")
    except Exception as e:
        print(f"   ✗ Failed to create adapters: {e}")
        import traceback
        traceback.print_exc()
        return
    
    # 5. Simulate agent tool setup
    print("\n5. Simulating agent tool setup...")
    tools = [
        MessageTool(),
        ReturnControlToUserTool()
    ]
    tools.extend(mcp_adapters)
    
    print(f"   Total tools: {len(tools)}")
    for tool in tools:
        print(f"   - {tool.name}")
    
    # 6. Test tool lookup
    print("\n6. Testing tool lookup...")
    tool_names_to_test = ['list_banking_apis', 'get_api_structure', 'invoke_banking_api']
    
    for tool_name in tool_names_to_test:
        found = False
        for tool in tools:
            if tool.name == tool_name:
                print(f"   ✓ {tool_name}: Found (type: {type(tool).__name__})")
                found = True
                break
        if not found:
            print(f"   ✗ {tool_name}: NOT FOUND")

if __name__ == "__main__":
    asyncio.run(debug_tool_flow())