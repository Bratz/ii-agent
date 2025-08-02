# mcp/integration_manager.py
"""
MCP Integration Manager
Bridges MCP clients with the agent framework
"""

import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)

class MCPIntegrationManager:
    """
    Integration layer between MCP clients and agents.
    Provides a simplified interface for tool management.
    """
    
    def __init__(self, mcp_client=None):
        """
        Initialize with optional MCP client.
        The client should be passed in from outside rather than imported.
        """
        self.mcp_client = mcp_client
        self.available_tools = {}
        self.initialized = False
        
    async def initialize(self):
        """Initialize using existing MCP client"""
        if not self.mcp_client:
            logger.warning("No MCP client provided to integration manager")
            self.initialized = False
            return
            
        # Discover available tools
        try:
            tools = await self.mcp_client.list_tools()
            for tool in tools:
                self.available_tools[tool['name']] = tool
            logger.info(f"Discovered {len(self.available_tools)} MCP tools")
            self.initialized = True
        except Exception as e:
            logger.error(f"Failed to discover MCP tools: {e}")
            self.initialized = False
    
    def get_tool(self, tool_name: str) -> Optional[Dict[str, Any]]:
        """Get tool definition by name"""
        return self.available_tools.get(tool_name)
    
    async def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Call a tool through MCP client"""
        if not self.mcp_client:
            raise RuntimeError("MCP client not initialized")
            
        return await self.mcp_client.call_tool(tool_name, arguments)
    
    def list_tools(self) -> List[str]:
        """List available tool names"""
        return list(self.available_tools.keys())
    
    def is_initialized(self) -> bool:
        """Check if manager is initialized"""
        return self.initialized