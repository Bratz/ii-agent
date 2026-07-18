"""
Core Banking Tools for TCS BaNCS Platform
Provides wrapper tools that understand the two-tier MCP structure
"""

from datetime import datetime
import json
import logging
from typing import Dict, Any, List, Optional
from src.ii_agent.tools.base import LLMTool, ToolImplOutput
from src.ii_agent.llm.message_history import MessageHistory

import asyncio
import nest_asyncio
nest_asyncio.apply()

# Centralized MCP error detection — implemented once in the wrapper, used
# by every MCP tool integration. See wrappers/mcp_client_wrapper.py for
# the full layered-detection logic (isError flag → envelope peel →
# structural keys → anchored regex).
from wrappers.mcp_client_wrapper import is_mcp_error as _detect_api_error  # noqa: F401


def _legacy_detect_api_error(result) -> bool:
    """Deprecated — kept only for ad-hoc debugging. Production code should
    use the centralized ``_detect_api_error`` (alias of
    ``wrappers.mcp_client_wrapper.is_mcp_error``) which the entire MCP
    pipeline shares.

    See wrappers/mcp_client_wrapper.py for canonical implementation.
    """
    return False


def _run_async_safe(coro, mcp_wrapper=None):
    """Run an async coroutine safely from sync context.

    Handles the headless daemon-thread scenario where run_headless_turn()
    creates a fresh event loop via asyncio.new_event_loop(). The MCP
    transport's httpx.AsyncClient is bound to that loop, so we MUST use
    the same loop for tool execution.

    Priority:
    1. Use mcp_wrapper._mcp_loop if available and open (headless agents)
    2. Reuse current thread's event loop if open (nest_asyncio)
    3. Fall back to asyncio.run() (creates new loop)
    """
    # Try the MCP wrapper's dedicated loop first (set by headless_factory)
    if mcp_wrapper:
        _mcp_loop = getattr(mcp_wrapper, '_mcp_loop', None)
        if _mcp_loop and not _mcp_loop.is_closed():
            return _mcp_loop.run_until_complete(coro)

    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError("closed")
        # Loop exists and is open — run_until_complete reuses it
        # (nest_asyncio allows nesting)
        return loop.run_until_complete(coro)
    except RuntimeError:
        # No event loop at all — safe to use asyncio.run()
        return asyncio.run(coro)


class ListBankingAPIs(LLMTool):
    """Tool for discovering available banking API endpoints"""
    
    name = "list_banking_apis"
    description = """Discover available banking API endpoints using the MCP server.

    IMPORTANT: `tag` MUST be one of the 27 valid categories in the schema enum — do not guess.
    Most-used tags: customermanagement, accountmanagement, payments, loans, deposits,
    riskmanagement, reports, retailservices.

    Filters:
    - search_query: SINGLE WORDS only (e.g., "balance", "transfer")
    - tag: One of the enum values (lowercase). Empty string = no filter.
    - method: HTTP method (GET, POST, etc.)

    Example workflow:
    1. list_banking_apis(tag="customermanagement") -> see customer APIs
    2. list_banking_apis(tag="accountmanagement", search_query="balance")"""

    input_schema = {
        "type": "object",
        "properties": {
            "search_query": {
                "type": "string",
                "description": "Search term - use SINGLE WORDS (e.g., 'balance' not 'account balance')"
            },
            "tag": {
                "type": "string",
                "enum": [
                    "", "accountmanagement", "assetinformation", "bankstructure",
                    "collateral auth", "collateralmanagement", "crypto",
                    "customermanagement", "deposits", "digitalsecurity",
                    "financialaccounting", "interfaceservices", "loc",
                    "liquiditymanagement", "loans", "marketinformation",
                    "payablereceivable", "payments", "pricingservices",
                    "productsetup", "referencedata", "reports", "retailservices",
                    "riskmanagement", "sharemanagement", "syndication",
                    "tradefinance", "virtualaccountmanagement"
                ],
                "description": "Filter by category - MUST be one of the enum values (lowercase). Empty string = no filter."
            },
            "method": {
                "type": "string",
                "enum": ["GET", "POST", "PUT", "DELETE", "PATCH", ""],
                "description": "Filter by HTTP method"
            },
            "include_deprecated": {
                "type": "boolean",
                "description": "Include deprecated APIs",
                "default": False
            }
        },
        "required": []
    }

    def __init__(self, mcp_wrapper):
        self.mcp_wrapper = mcp_wrapper
        self.logger = logging.getLogger("BankingTools.ListAPIs")
    
        
    async def run_impl_async(self, tool_input: Dict[str, Any], message_history: MessageHistory) -> ToolImplOutput:
        """Execute API discovery through MCP's list_api_endpoints"""
        try:
            # Reject `category` — it is NOT in the schema. LLMs sometimes send
            # it from training priors; return a hard error so they retry with
            # the enum-constrained `tag` field instead.
            if 'category' in tool_input and 'tag' not in tool_input:
                valid_tags = [
                    "accountmanagement", "customermanagement", "payments",
                    "loans", "deposits", "riskmanagement", "reports",
                    "retailservices", "assetinformation", "bankstructure",
                    "collateralmanagement", "crypto", "digitalsecurity",
                    "financialaccounting", "interfaceservices", "loc",
                    "liquiditymanagement", "marketinformation", "payablereceivable",
                    "pricingservices", "productsetup", "referencedata",
                    "sharemanagement", "syndication", "tradefinance",
                    "virtualaccountmanagement", "collateral auth",
                ]
                return ToolImplOutput(
                    tool_output=(
                        f"Error: use parameter 'tag' (not 'category'). "
                        f"Valid tags: {', '.join(valid_tags)}."
                    ),
                    tool_result_message="Invalid parameter name",
                )
            # Map our input to MCP tool parameters
            mcp_params = {
                "search_query": tool_input.get('search_query', ''),
                "tag": tool_input.get('tag', ''),
                "method": tool_input.get('method', ''),
                "include_deprecated": tool_input.get('include_deprecated', False)
            }
            
            # Call the actual MCP tool
            result = await self.mcp_wrapper.execute_tool('list_api_endpoints', mcp_params)
            
                    # Format the response concisely
            if isinstance(result, dict) and 'apis' in result:
                apis = result.get('apis', [])
                
                # Group by tags/categories
                by_category = {}
                for api in apis:
                    # Handle both dict and string formats
                    if isinstance(api, dict):
                        name = api.get('name', 'Unknown')
                        tags = api.get('tags', ['Other'])
                        category = tags[0] if tags else 'Other'
                    else:
                        name = str(api)
                        category = 'Other'
                    
                    if category not in by_category:
                        by_category[category] = []
                    by_category[category].append(name)
                
                # Build concise output
                output_lines = [f"Found {len(apis)} APIs:\n"]
                
                for category, names in sorted(by_category.items()):
                    output_lines.append(f"\n{category} ({len(names)} APIs):")
                    # Just list the names, max 10 per category
                    for name in names[:10]:
                        output_lines.append(f"  - {name}")
                    if len(names) > 10:
                        output_lines.append(f"  ... and {len(names) - 10} more")
                
                output = "\n".join(output_lines)

            # The result should contain the discovered APIs
            if isinstance(result, dict) and 'error' in result:
                return ToolImplOutput(
                    tool_output=f"Error discovering APIs: {result.get('error', 'Unknown error')}",
                    tool_result_message="API discovery failed"
                )
            
            # Format the response for the agent
            return ToolImplOutput(
                tool_output=result if isinstance(result, str) else json.dumps(result, indent=2),
                tool_result_message="Successfully discovered banking APIs"
            )
            
        except Exception as e:
            self.logger.error(f"Error listing APIs: {e}")
            return ToolImplOutput(
                tool_output=f"Error listing APIs: {str(e)}",
                tool_result_message="Failed to list APIs"
            )
    
    def run_impl(self, tool_input: Dict[str, Any], message_history: MessageHistory) -> ToolImplOutput:
        """Sync wrapper for async implementation"""
        return _run_async_safe(self.run_impl_async(tool_input, message_history), self.mcp_wrapper)


class GetAPIStructure(LLMTool):
    """Tool for getting detailed API endpoint structure"""
    
    name = "get_api_structure"
    description = """Get detailed schema for a specific banking API endpoint.
    Use this after discovering APIs with list_banking_apis.
    
    Provide either:
    - endpoint_name: The API name exactly as returned by list_banking_apis
    - operation_id: The OpenAPI operation ID
    
    Example:
    get_api_structure(endpoint_name="cbpet0108_fetch_bpdetails_postusing_get")"""
    
    input_schema = {
        "type": "object",
        "properties": {
            "endpoint_name": {
                "type": "string",
                "description": "Name of the API endpoint"
            },
            "operation_id": {
                "type": "string",
                "description": "OpenAPI operation ID (alternative to endpoint_name)"
            }
        },
        "required": []
    }
    
    def __init__(self, mcp_wrapper):
        self.mcp_wrapper = mcp_wrapper
        self.logger = logging.getLogger("BankingTools.GetStructure")
        
    async def run_impl_async(self, tool_input: Dict[str, Any], message_history: MessageHistory) -> ToolImplOutput:
        """Get API structure through MCP's get_api_endpoint_schema"""
        try:
            # Map parameter names: LLM may send apiName/api_name, MCP expects endpoint_name
            ep_name = (tool_input.get('endpoint_name') or tool_input.get('api_name')
                      or tool_input.get('apiName') or tool_input.get('operation_id', ''))
            mcp_params = {"endpoint_name": ep_name}
            result = await self.mcp_wrapper.execute_tool('get_api_endpoint_schema', mcp_params)
            
            if isinstance(result, dict) and 'error' in result:
                return ToolImplOutput(
                    tool_output=f"Error getting API structure: {result.get('error', 'Unknown error')}",
                    tool_result_message="Failed to get API structure"
                )
            
            return ToolImplOutput(
                tool_output=result if isinstance(result, str) else json.dumps(result, indent=2),
                tool_result_message="Successfully retrieved API structure"
            )
            
        except Exception as e:
            self.logger.error(f"Error getting API structure: {e}")
            return ToolImplOutput(
                tool_output=f"Error getting API structure: {str(e)}",
                tool_result_message="Failed to get API structure"
            )
    
    def run_impl(self, tool_input: Dict[str, Any], message_history: MessageHistory) -> ToolImplOutput:
        """Sync wrapper for async implementation"""
        return _run_async_safe(self.run_impl_async(tool_input, message_history), self.mcp_wrapper)

class InvokeBankingAPI(LLMTool):
    """Tool for executing banking API endpoints"""
    
    name = "invoke_banking_api"
    description = """Execute a banking API endpoint discovered through list_banking_apis.
    
    Required:
    - endpoint_name OR operation_id: The API to execute
    - params: ALL parameters in a single object (headers, query, body all go here)
    
    Example:
    invoke_banking_api(
        endpoint_name="cbpet0108_fetch_bpdetails_postusing_get",
        params={"CustomerID": 100205}
    )"""
    
    input_schema = {
        "type": "object",
        "properties": {
            "endpoint_name": {
                "type": "string",
                "description": "Name of the API endpoint to invoke"
            },
            "operation_id": {
                "type": "string",
                "description": "OpenAPI operation ID (alternative to endpoint_name)"
            },
            "params": {
                "description": "Parameters as JSON object or JSON string",
                "additionalProperties": True
            }
        },
        "required": ["params"]
    }
    
    def __init__(self, mcp_wrapper):
        self.mcp_wrapper = mcp_wrapper
        self.logger = logging.getLogger("BankingTools.InvokeAPI")
        self._execution_history = []
        
    async def run_impl_async(self, tool_input: Dict[str, Any], message_history: MessageHistory) -> ToolImplOutput:
        """Execute API through MCP's invoke_api_endpoint"""
        try:
            # Map parameter names: LLM may send apiName/api_name, MCP expects endpoint_name + params
            ep_name = (tool_input.get('endpoint_name') or tool_input.get('api_name')
                      or tool_input.get('apiName') or tool_input.get('operation_id', ''))
            params = tool_input.get('params') or tool_input.get('parameters', {})
            if isinstance(params, str):
                try:
                    params = json.loads(params)
                except (json.JSONDecodeError, TypeError):
                    pass
            # MCP schema expects params as object (dict), not string
            if isinstance(params, str):
                try:
                    params = json.loads(params)
                except (json.JSONDecodeError, TypeError):
                    params = {}
            if not isinstance(params, dict):
                params = {}
            # The MCP tool routes body params by parameter name ("request_body").
            # It iterates endpoint["parameters"] and puts matching keys into body_params.
            # So params MUST have "request_body" key for POST endpoints.
            #
            # If params already has "request_body": pass as-is (MCP routes it to body)
            # If params has bare payload fields: wrap in "request_body" for MCP routing
            if isinstance(params, dict) and "request_body" not in params and params:
                # Bare payload — wrap it so MCP can route to body
                params = {"request_body": params}
            mcp_params = {"endpoint_name": ep_name, "params": params}
            result = await self.mcp_wrapper.execute_tool('invoke_api_endpoint', mcp_params)
            
            # Track execution
            self._execution_history.append({
                'endpoint': tool_input.get('endpoint_name', tool_input.get('operation_id')),
                'params': tool_input.get('params', {}),
                'timestamp': datetime.now().isoformat(),
                'success': not (isinstance(result, dict) and 'error' in result)
            })
            
            if isinstance(result, dict) and 'error' in result:
                return ToolImplOutput(
                    tool_output=f"API execution failed: {result.get('error', 'Unknown error')}",
                    tool_result_message="API execution failed"
                )

            # Check for error in result content. Use structural detection (JSON
            # field names) rather than substring scanning — fields like
            # accountReference '401123400102180' or customerReference 100205
            # contain digit sequences that previously false-flagged success
            # responses as failures and confused downstream agent reasoning.
            result_str = result if isinstance(result, str) else json.dumps(result, indent=2)
            _is_error = _detect_api_error(result)

            if _is_error:
                response = "API execution FAILED.\n\n"
                response += "Error response:\n"
                response += result_str
            else:
                response = "API executed successfully!\n\n"
                response += "Result:\n"
                response += result_str
            
            return ToolImplOutput(
                tool_output=response,
                tool_result_message="Successfully executed API"
            )
            
        except Exception as e:
            self.logger.error(f"Error executing API: {e}")
            
            # Track failed execution
            self._execution_history.append({
                'endpoint': tool_input.get('endpoint_name', tool_input.get('operation_id')),
                'params': tool_input.get('params', {}),
                'timestamp': datetime.now().isoformat(),
                'success': False,
                'error': str(e)
            })
            
            return ToolImplOutput(
                tool_output=f"Error executing API: {str(e)}",
                tool_result_message="Failed to execute API"
            )
    
    def run_impl(self, tool_input: Dict[str, Any], message_history: MessageHistory) -> ToolImplOutput:
        """Sync wrapper for async implementation"""
        return _run_async_safe(self.run_impl_async(tool_input, message_history), self.mcp_wrapper)

def get_banking_core_tools(mcp_wrapper) -> List[LLMTool]:
    """Get the three core banking tools that wrap MCP's two-tier structure"""
    return [
        ListBankingAPIs(mcp_wrapper),
        GetAPIStructure(mcp_wrapper),
        InvokeBankingAPI(mcp_wrapper)
    ]